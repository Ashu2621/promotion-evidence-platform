import hashlib
import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from promotion_gateway.auth import AuthContext, require_scopes
from promotion_gateway.config import Settings, get_settings
from promotion_gateway.database import get_session
from promotion_gateway.errors import ApiError
from promotion_gateway.idempotency import IdempotencyRepository, request_digest
from promotion_gateway.ids import new_public_id
from promotion_gateway.superdocs_provider import create_provider_client
from superdocs_client import (
    ApprovalDecision,
    AsyncEditRequest,
    ModelTier,
    SuperDocsClient,
    SuperDocsError,
    SuperDocsMcpClient,
    ThinkingDepth,
)

router = APIRouter(prefix="/packets/{packet_id}", tags=["SuperDocs editing"])

_ACTIVE = {
    "STARTING",
    "PENDING",
    "IN_PROGRESS",
    "AWAITING_APPROVAL",
    "SUBMITTING_DECISION",
    "SUBMITTING_CONTINUATION",
    "CANCELLING",
}
_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "EXPIRED"}
_PROVIDER_STATUS = {
    "pending": "PENDING",
    "in_progress": "IN_PROGRESS",
    "awaiting_approval": "AWAITING_APPROVAL",
    "completed": "COMPLETED",
    "failed": "FAILED",
    "cancelled": "CANCELLED",
}
_ALLOWED_OPERATIONS = {"edit", "create", "delete"}
_SESSION_SAFE = re.compile(r"[^A-Za-z0-9._-]")


class SuperDocsChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_id: str
    operation: Literal["edit", "create", "delete"]
    chunk_id: str | None = None
    insert_after_chunk_id: str | None = None
    old_html: str | None = None
    new_html: str | None = None
    explanation: str


class SuperDocsJobResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    document_id: str
    instruction: str
    status: str
    version: int
    approval_round: int
    progress: int
    progress_message: str | None
    changes: list[SuperDocsChange]
    continuation_prompt: dict[str, Any] | None
    model_tier: str
    thinking_depth: str
    retryable: bool
    error_code: str | None
    error_message: str | None
    expires_at: datetime
    started_at: datetime
    updated_at: datetime


class SuperDocsJobPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    items: list[SuperDocsJobResponse]


class StartSuperDocsEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(pattern=r"^doc_[A-Za-z0-9_-]{6,64}$")
    instruction: str = Field(min_length=10, max_length=2_000)
    model_tier: Literal["core", "turbo", "pro", "max"] = "pro"
    thinking_depth: Literal["fast", "balanced", "deep"] = "balanced"


class ChangeDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_id: str = Field(min_length=1, max_length=200)
    decision: Literal["APPROVE", "REJECT"]
    reason: str | None = Field(default=None, max_length=1_000)

    @model_validator(mode="after")
    def require_rejection_reason(self) -> "ChangeDecision":
        if self.decision == "REJECT" and (self.reason is None or len(self.reason.strip()) < 3):
            raise ValueError("a rejection reason of at least three characters is required")
        return self


class DecideSuperDocsJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    changes: list[ChangeDecision] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def require_unique_changes(self) -> "DecideSuperDocsJobRequest":
        ids = [item.change_id for item in self.changes]
        if len(ids) != len(set(ids)):
            raise ValueError("each change must be decided exactly once")
        return self


class ContinueSuperDocsJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    should_continue: bool
    feedback: str | None = Field(default=None, min_length=3, max_length=1_000)


def _version(value: str) -> int:
    try:
        result = int(value.strip().removeprefix("W/").strip().strip('"'))
    except ValueError as exc:
        raise ApiError(
            status_code=400,
            code="INVALID_IF_MATCH",
            message="If-Match must contain the current job version.",
        ) from exc
    if result < 1:
        raise ApiError(
            status_code=400,
            code="INVALID_IF_MATCH",
            message="If-Match must contain the current job version.",
        )
    return result


def _provider_client(settings: Settings) -> SuperDocsClient | SuperDocsMcpClient:
    key = settings.superdocs_api_key.get_secret_value().strip()
    if not key:
        raise ApiError(
            status_code=503,
            code="SUPERDOCS_NOT_CONFIGURED",
            message="SuperDocs is not configured for this environment.",
        )
    return create_provider_client(settings)


def _provider_error(error: SuperDocsError) -> ApiError:
    return ApiError(
        status_code=503 if error.retryable else 502,
        code=error.code,
        message=error.message,
        retryable=error.retryable,
        suggested_action=(
            "retry_provider_operation" if error.retryable else "check_provider_request"
        ),
    )


def _safe_session_id(packet_id: str, document_id: str) -> str:
    raw = f"promotion.{packet_id}.{document_id}"
    return _SESSION_SAFE.sub("-", raw)[:128]


def _progress_message(metadata: dict[str, Any]) -> str | None:
    responses = metadata.get("intermediate_responses")
    if not isinstance(responses, list):
        return None
    for item in reversed(responses):
        if isinstance(item, dict) and isinstance(item.get("content"), str):
            content = str(item["content"]).strip()
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                return content[:500]
            if isinstance(parsed, dict):
                message = parsed.get("message")
                if isinstance(message, str) and message.strip():
                    return message.strip()[:500]
                changes = parsed.get("changes")
                if isinstance(changes, list):
                    return f"SuperDocs prepared {len(changes)} change(s) for review."
            return "SuperDocs is processing the controlled document."
    return None


def _change_payload(item: object) -> dict[str, str | None]:
    if not isinstance(item, dict):
        raise ApiError(
            status_code=502,
            code="SUPERDOCS_INVALID_CHANGE",
            message="SuperDocs returned an invalid proposed change.",
        )
    change_id = item.get("change_id")
    operation = item.get("operation")
    if not isinstance(change_id, str) or not change_id or operation not in _ALLOWED_OPERATIONS:
        raise ApiError(
            status_code=502,
            code="SUPERDOCS_INVALID_CHANGE",
            message="SuperDocs returned an invalid proposed change.",
        )
    return {
        "change_id": change_id[:200],
        "operation": str(operation),
        "chunk_id": str(item["chunk_id"]) if item.get("chunk_id") is not None else None,
        "insert_after_chunk_id": (
            str(item["insert_after_chunk_id"])
            if item.get("insert_after_chunk_id") is not None
            else None
        ),
        "old_html": str(item["old_html"]) if item.get("old_html") is not None else None,
        "new_html": str(item["new_html"]) if item.get("new_html") is not None else None,
        "explanation": str(
            item.get("ai_explanation")
            or item.get("explanation")
            or "SuperDocs proposed this change."
        )[:500],
    }


def _pending_changes(
    metadata: dict[str, Any], fallback: list[dict[str, Any]]
) -> list[dict[str, str | None]]:
    value = metadata.get("pending_changes")
    raw = value if isinstance(value, list) else fallback
    changes = [_change_payload(item) for item in raw]
    return [change for change in changes if not _is_noop_change(change)]


def _is_noop_change(change: dict[str, str | None]) -> bool:
    if change["operation"] != "edit":
        return False

    def normalize(value: str | None) -> str:
        return re.sub(r"\s+", " ", value or "").strip()

    return normalize(change["old_html"]) == normalize(change["new_html"])


def _job_response(row: Any) -> SuperDocsJobResponse:
    raw_changes = row["pending_changes"] or []
    changes = [
        SuperDocsChange.model_validate(change)
        for item in raw_changes
        if not _is_noop_change(change := _change_payload(item))
    ]
    progress_message = row["progress_message"]
    if str(row["status"]) == "AWAITING_APPROVAL" and changes:
        progress_message = f"SuperDocs prepared {len(changes)} material change(s) for review."
    return SuperDocsJobResponse(
        id=str(row["public_id"]),
        document_id=str(row["document_public_id"]),
        instruction=str(row["instruction"]),
        status=str(row["status"]),
        version=int(row["version"]),
        approval_round=int(row["approval_round"]),
        progress=int(row["progress"]),
        progress_message=progress_message,
        changes=changes,
        continuation_prompt=(
            dict(row["continuation_prompt"]) if row["continuation_prompt"] else None
        ),
        model_tier=str(row["model_tier"]),
        thinking_depth=str(row["thinking_depth"]),
        retryable=bool(row["error_retryable"]),
        error_code=row["last_error_code"],
        error_message=row["last_error_message"],
        expires_at=row["expires_at"],
        started_at=row["started_at"],
        updated_at=row["updated_at"],
    )


async def _get_job_row(
    session: AsyncSession,
    context: AuthContext,
    packet_id: str,
    job_id: str,
    *,
    lock: bool = False,
) -> Any:
    suffix = " FOR UPDATE OF j" if lock else ""
    row = (
        (
            await session.execute(
                # Suffix is only an internal boolean-selected SQL keyword.
                text(
                    """SELECT j.*,d.public_id AS document_public_id
                    FROM document.superdocs_jobs j
                    JOIN packet.packets p ON p.id=j.packet_id
                    JOIN packet.document_versions d ON d.id=j.document_id
                    WHERE j.tenant_id=:tenant AND p.public_id=:packet
                      AND j.public_id=:job"""
                    + suffix  # nosec B608
                ),
                {"tenant": context.tenant_id, "packet": packet_id, "job": job_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ApiError(
            status_code=404,
            code="SUPERDOCS_JOB_NOT_FOUND",
            message="The SuperDocs job was not found.",
        )
    return row


def _updated_html(result: dict[str, Any] | None) -> str | None:
    if not isinstance(result, dict):
        return None
    document_changes = result.get("document_changes")
    if not isinstance(document_changes, dict):
        return None
    html = document_changes.get("updated_html")
    return html if isinstance(html, str) and html.strip() else None


def _result_changes(result: dict[str, Any] | None) -> list[dict[str, str | None]]:
    if not isinstance(result, dict):
        return []
    document_changes = result.get("document_changes")
    if not isinstance(document_changes, dict) or not isinstance(
        document_changes.get("changes"), list
    ):
        return []
    changes = [_change_payload(item) for item in document_changes["changes"]]
    return [change for change in changes if not _is_noop_change(change)]


def _apply_approved_changes(source_html: str, changes: list[dict[str, str | None]]) -> str:
    html = source_html
    for change in changes:
        operation = change["operation"]
        old_html = change["old_html"]
        new_html = change["new_html"]
        if operation == "edit" and old_html and new_html:
            if html.count(old_html) != 1:
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_CHANGE_TARGET_MISMATCH",
                    message="An approved provider change no longer has one exact source target.",
                )
            html = html.replace(old_html, new_html, 1)
        elif operation == "delete" and old_html:
            if html.count(old_html) != 1:
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_CHANGE_TARGET_MISMATCH",
                    message="An approved provider deletion no longer has one exact source target.",
                )
            html = html.replace(old_html, "", 1)
        elif operation == "create" and new_html:
            chunk_id = change["insert_after_chunk_id"]
            if not chunk_id:
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_CHANGE_TARGET_MISMATCH",
                    message="A provider insertion did not identify its source anchor.",
                )
            pattern = re.compile(
                rf'(<(?P<tag>h[1-6]|p|li|blockquote|pre|div)[^>]*data-chunk-id=["\']'
                rf'{re.escape(chunk_id)}["\'][^>]*>.*?</(?P=tag)>)',
                re.IGNORECASE | re.DOTALL,
            )
            matches = list(pattern.finditer(html))
            if len(matches) != 1:
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_CHANGE_TARGET_MISMATCH",
                    message="A provider insertion no longer has one exact source anchor.",
                )
            match = matches[0]
            html = html[: match.end()] + new_html + html[match.end() :]
        else:
            raise ApiError(
                status_code=502,
                code="SUPERDOCS_INVALID_CHANGE",
                message="SuperDocs returned an incomplete approved change.",
            )
    return html


def _verify_grounding(source_html: str, candidate_html: str, claims: Sequence[Any]) -> None:
    missing: list[str] = []
    for row in claims:
        for key in ("claim_snapshot", "citation_marker", "citation_quote_snapshot"):
            if escape(str(row[key])) not in candidate_html and str(row[key]) not in candidate_html:
                missing.append(str(row["citation_marker"]))
                break
    source_ids = set(re.findall(r'data-chunk-id=["\']([^"\']+)', source_html))
    candidate_ids = re.findall(r'data-chunk-id=["\']([^"\']+)', candidate_html)
    if missing or not source_ids.issubset(set(candidate_ids)) or len(candidate_ids) != len(
        set(candidate_ids)
    ):
        raise ApiError(
            status_code=409,
            code="SUPERDOCS_GROUNDING_FAILED",
            message=(
                "The provider result did not preserve every approved claim, citation and chunk."
            ),
            details={"missing_marker_count": len(set(missing))},
        )


async def _complete_job(
    session: AsyncSession,
    row: Any,
    result: dict[str, Any] | None,
) -> bytes:
    source = (
        (
            await session.execute(
                text("SELECT content_html FROM packet.document_versions WHERE id=:document"),
                {"document": row["document_id"]},
            )
        )
        .scalar_one()
    )
    decisions = (
        (
            await session.execute(
                text(
                    """SELECT change_snapshot FROM review.superdocs_decisions
                    WHERE job_id=:job AND decision='APPROVE'
                    ORDER BY approval_round,created_at"""
                ),
                {"job": row["id"]},
            )
        )
        .scalars()
        .all()
    )
    approved = [_change_payload(dict(value)) for value in decisions]
    provider_changes = _result_changes(result)
    approved_ids = {item["change_id"] for item in approved}
    for change in provider_changes:
        if change["change_id"] in approved_ids:
            approved = [
                change if item["change_id"] == change["change_id"] else item for item in approved
            ]
    candidate = _apply_approved_changes(str(source), approved)
    claim_rows = (
        (
            await session.execute(
                text(
                    """SELECT claim_snapshot,citation_marker,citation_quote_snapshot
                    FROM packet.document_claims WHERE document_id=:document ORDER BY ordinal"""
                ),
                {"document": row["document_id"]},
            )
        )
        .mappings()
        .all()
    )
    _verify_grounding(str(source), candidate, claim_rows)
    digest = hashlib.sha256(candidate.encode()).digest()
    touched_chunks = sorted(
        {
            str(change["chunk_id"] or change["insert_after_chunk_id"])
            for change in approved
            if change["chunk_id"] or change["insert_after_chunk_id"]
        }
    )
    await session.execute(
        text(
            """UPDATE packet.document_versions
            SET content_html=:html,content_sha256=:digest,provider_mode='SUPERDOCS',
                provider_session_id=:session_id,provider_job_id=:provider_job,
                edit_version=edit_version+1,touched_chunk_ids=CAST(:chunks AS jsonb),
                updated_at=clock_timestamp() WHERE id=:document AND status='IN_REVIEW'"""
        ),
        {
            "html": candidate,
            "digest": digest,
            "session_id": row["provider_session_id"],
            "provider_job": row["provider_job_id"],
            "document": row["document_id"],
            "chunks": json.dumps(touched_chunks),
        },
    )
    return digest


async def _mark_failed(
    session: AsyncSession,
    row: Any,
    *,
    code: str,
    message: str,
    retryable: bool,
) -> None:
    await session.execute(
        text(
            """UPDATE document.superdocs_jobs SET status='FAILED',version=version+1,
            last_error_code=:code,last_error_message=:message,error_retryable=:retryable,
            completed_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=:id"""
        ),
        {"id": row["id"], "code": code, "message": message[:500], "retryable": retryable},
    )


@router.get("/superdocs/jobs", response_model=SuperDocsJobPage)
async def list_superdocs_jobs(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:read")],
    document_id: Annotated[str | None, Query()] = None,
) -> SuperDocsJobPage:
    rows = (
        (
            await session.execute(
                text(
                    """SELECT j.*,d.public_id AS document_public_id
                    FROM document.superdocs_jobs j
                    JOIN packet.packets p ON p.id=j.packet_id
                    JOIN packet.document_versions d ON d.id=j.document_id
                    WHERE j.tenant_id=:tenant AND p.public_id=:packet
                      AND (CAST(:document AS text) IS NULL OR d.public_id=CAST(:document AS text))
                    ORDER BY j.started_at DESC LIMIT 20"""
                ),
                {"tenant": context.tenant_id, "packet": packet_id, "document": document_id},
            )
        )
        .mappings()
        .all()
    )
    return SuperDocsJobPage(packet_id=packet_id, items=[_job_response(row) for row in rows])


@router.post("/superdocs/jobs", response_model=SuperDocsJobResponse, status_code=202)
async def start_superdocs_job(
    packet_id: str,
    body: StartSuperDocsEditRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:write")],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=16, max_length=128)],
) -> SuperDocsJobResponse:
    repo = IdempotencyRepository()
    operation = f"start_superdocs_job:{packet_id}:{body.document_id}"
    reservation = await repo.reserve(
        session,
        tenant_id=context.tenant_id,
        actor_id=context.actor_id,
        operation=operation,
        key=idempotency_key,
        digest=request_digest(body.model_dump()),
    )
    if not reservation.acquired:
        return SuperDocsJobResponse.model_validate(reservation.response_body)

    public_id = new_public_id("sdj")
    internal_id = uuid4()
    provider_session_id = _safe_session_id(packet_id, body.document_id)
    document: Any = None
    try:
        async with session.begin():
            document = (
                (
                    await session.execute(
                        text(
                            """SELECT d.id,d.content_html,d.content_sha256,d.status,d.provider_mode,
                            p.id AS packet_uuid FROM packet.document_versions d
                            JOIN packet.packets p ON p.id=d.packet_id
                            WHERE d.tenant_id=:tenant AND p.public_id=:packet
                              AND d.public_id=:document AND p.current_document_id=d.id
                            FOR UPDATE OF d"""
                        ),
                        {
                            "tenant": context.tenant_id,
                            "packet": packet_id,
                            "document": body.document_id,
                        },
                    )
                )
                .mappings()
                .one_or_none()
            )
            if document is None:
                raise ApiError(
                    status_code=404,
                    code="DOCUMENT_NOT_FOUND",
                    message="The current controlled document was not found.",
                )
            if document["status"] != "IN_REVIEW":
                raise ApiError(
                    status_code=409,
                    code="DOCUMENT_NOT_EDITABLE",
                    message="Only an in-review controlled document can be edited.",
                )
            await session.execute(
                text(
                    """INSERT INTO document.superdocs_jobs
                    (id,public_id,tenant_id,packet_id,document_id,provider_session_id,status,instruction,
                     request_sha256,source_html_sha256,model_tier,thinking_depth,expires_at,created_by)
                    VALUES (:id,:public,:tenant,:packet,:document,:provider_session,'STARTING',
                     :instruction,:request_sha,:source_sha,:tier,:depth,:expires,:actor)"""
                ),
                {
                    "id": internal_id,
                    "public": public_id,
                    "tenant": context.tenant_id,
                    "packet": document["packet_uuid"],
                    "document": document["id"],
                    "provider_session": provider_session_id,
                    "instruction": body.instruction.strip(),
                    "request_sha": request_digest(body.model_dump()),
                    "source_sha": bytes(document["content_sha256"]),
                    "tier": body.model_tier,
                    "depth": body.thinking_depth,
                    "expires": datetime.now(UTC)
                    + timedelta(seconds=settings.superdocs_job_ttl_seconds),
                    "actor": context.actor_id,
                },
            )
        async with _provider_client(settings) as client:
            source_html = str(document["content_html"])
            document_html: str | None = source_html
            document_id: str | None = None
            if isinstance(client, SuperDocsMcpClient):
                await client.upload_document_bytes(
                    filename=f"{body.document_id}.html",
                    content=source_html.encode("utf-8"),
                    session_id=provider_session_id,
                )
                document_html = None
                document_id = "session-loaded"
            provider_job = await client.start_async_edit(
                AsyncEditRequest(
                    session_id=provider_session_id,
                    message=body.instruction,
                    document_id=document_id,
                    document_html=document_html,
                    model_tier=ModelTier(body.model_tier),
                    thinking_depth=ThinkingDepth(body.thinking_depth),
                )
            )
        async with session.begin():
            await session.execute(
                text(
                    """UPDATE document.superdocs_jobs SET provider_job_id=:provider_job,
                    status=:status,progress=0,version=version+1,updated_at=clock_timestamp()
                    WHERE id=:id"""
                ),
                {
                    "id": internal_id,
                    "provider_job": provider_job.job_id,
                    "status": _PROVIDER_STATUS.get(provider_job.status or "pending", "PENDING"),
                },
            )
            row = await _get_job_row(session, context, packet_id, public_id)
            response = _job_response(row)
            await repo.complete(
                session,
                tenant_id=context.tenant_id,
                actor_id=context.actor_id,
                operation=operation,
                key=idempotency_key,
                status_code=202,
                response_body=response.model_dump(mode="json"),
            )
        return response
    except SuperDocsError as error:
        async with session.begin():
            row = await _get_job_row(session, context, packet_id, public_id)
            await _mark_failed(
                session,
                row,
                code=error.code,
                message=error.message,
                retryable=error.retryable,
            )
        await repo.release(
            session,
            tenant_id=context.tenant_id,
            actor_id=context.actor_id,
            operation=operation,
            key=idempotency_key,
        )
        raise _provider_error(error) from error
    except Exception:
        await session.rollback()
        await repo.release(
            session,
            tenant_id=context.tenant_id,
            actor_id=context.actor_id,
            operation=operation,
            key=idempotency_key,
        )
        raise


@router.post("/superdocs/jobs/{job_id}/refresh", response_model=SuperDocsJobResponse)
async def refresh_superdocs_job(
    packet_id: str,
    job_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:read")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SuperDocsJobResponse:
    row = await _get_job_row(session, context, packet_id, job_id)
    if row["status"] in _TERMINAL:
        return _job_response(row)
    if row["expires_at"] <= datetime.now(UTC):
        await session.rollback()
        async with session.begin():
            row = await _get_job_row(session, context, packet_id, job_id, lock=True)
            await session.execute(
                text(
                    """UPDATE document.superdocs_jobs SET status='EXPIRED',version=version+1,
                    last_error_code='SUPERDOCS_JOB_EXPIRED',
                    last_error_message=
                      'The provider job expired before it reached a terminal state.',
                    completed_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=:id"""
                ),
                {"id": row["id"]},
            )
            return _job_response(await _get_job_row(session, context, packet_id, job_id))
    provider_job_id = str(row["provider_job_id"])
    await session.rollback()
    try:
        async with _provider_client(settings) as client:
            provider = await client.get_job(provider_job_id)
    except SuperDocsError as error:
        if error.code == "SUPERDOCS_NOT_FOUND":
            async with session.begin():
                locked = await _get_job_row(session, context, packet_id, job_id, lock=True)
                await session.execute(
                    text(
                        """UPDATE document.superdocs_jobs SET status='EXPIRED',version=version+1,
                        last_error_code='SUPERDOCS_JOB_EXPIRED',last_error_message=:message,
                        completed_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=:id"""
                    ),
                    {"id": locked["id"], "message": error.message[:500]},
                )
                return _job_response(await _get_job_row(session, context, packet_id, job_id))
        raise _provider_error(error) from error

    provider_status = _PROVIDER_STATUS.get(provider.status or "")
    if provider_status is None:
        raise ApiError(
            status_code=502,
            code="SUPERDOCS_INVALID_JOB",
            message="SuperDocs returned an unknown job status.",
        )
    metadata = dict(provider.metadata)
    changes = _pending_changes(metadata, provider.pending_changes)
    awaiting_kind = metadata.get("awaiting_kind")
    continuation = metadata.get("continue_prompt") if awaiting_kind == "continue_prompt" else None
    no_material_changes = (
        provider_status == "AWAITING_APPROVAL"
        and not changes
        and not isinstance(continuation, dict)
        and bool(metadata.get("pending_changes") or provider.pending_changes)
    )
    if no_material_changes:
        provider_status = "FAILED"
    if (
        provider_status == "AWAITING_APPROVAL"
        and not changes
        and not isinstance(continuation, dict)
    ):
        raise ApiError(
            status_code=502,
            code="SUPERDOCS_INVALID_JOB",
            message="SuperDocs paused without a review or continuation payload.",
        )
    progress = provider.model_extra.get("progress", 0) if provider.model_extra else 0
    progress = int(progress) if isinstance(progress, int | float) else 0
    error_code: str | None = None
    error_message: str | None = None
    provider_error = provider.model_extra.get("error") if provider.model_extra else None
    if provider_status == "FAILED":
        error_code = (
            "SUPERDOCS_NO_MATERIAL_CHANGES"
            if no_material_changes
            else "SUPERDOCS_JOB_FAILED"
        )
        error_message = (
            "SuperDocs returned only changes that leave the document unchanged."
            if no_material_changes
            else str(provider_error or "The provider job failed.")[:500]
        )

    async with session.begin():
        locked = await _get_job_row(session, context, packet_id, job_id, lock=True)
        result_digest: bytes | None = None
        try:
            if provider_status == "COMPLETED":
                result_digest = await _complete_job(session, locked, provider.result)
        except ApiError as error:
            await _mark_failed(
                session,
                locked,
                code=error.code,
                message=error.message,
                retryable=False,
            )
            return _job_response(await _get_job_row(session, context, packet_id, job_id))
        terminal_time = "clock_timestamp()" if provider_status in _TERMINAL else "NULL"
        await session.execute(
            # Timestamp expression is selected from a fixed provider-status allow-list.
            text(
                f"""UPDATE document.superdocs_jobs SET status=:status,version=version+1,
                progress=:progress,pending_changes=CAST(:changes AS jsonb),
                continuation_prompt=CAST(:continuation AS jsonb),
                progress_message=:message,last_error_code=:error_code,
                last_error_message=:error_message,result_html_sha256=:result_digest,
                last_polled_at=clock_timestamp(),completed_at={terminal_time},
                updated_at=clock_timestamp() WHERE id=:id"""  # nosec B608
            ),
            {
                "id": locked["id"],
                "status": provider_status,
                "progress": max(0, min(progress, 100)),
                "changes": json.dumps(changes),
                "continuation": json.dumps(continuation) if continuation else None,
                "message": _progress_message(metadata),
                "error_code": error_code,
                "error_message": error_message,
                "result_digest": result_digest,
            },
        )
        return _job_response(await _get_job_row(session, context, packet_id, job_id))


@router.post("/superdocs/jobs/{job_id}/decisions", response_model=SuperDocsJobResponse)
async def decide_superdocs_job(
    packet_id: str,
    job_id: str,
    body: DecideSuperDocsJobRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:decide")],
    settings: Annotated[Settings, Depends(get_settings)],
    if_match: Annotated[str, Header(alias="If-Match")],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=16, max_length=128)],
) -> SuperDocsJobResponse:
    expected = _version(if_match)
    repo = IdempotencyRepository()
    operation = f"decide_superdocs_job:{job_id}:{expected}"
    reservation = await repo.reserve(
        session,
        tenant_id=context.tenant_id,
        actor_id=context.actor_id,
        operation=operation,
        key=idempotency_key,
        digest=request_digest(body.model_dump()),
    )
    if not reservation.acquired:
        return SuperDocsJobResponse.model_validate(reservation.response_body)
    try:
        async with session.begin():
            row = await _get_job_row(session, context, packet_id, job_id, lock=True)
            if int(row["version"]) != expected:
                raise ApiError(
                    status_code=412,
                    code="SUPERDOCS_JOB_VERSION_CONFLICT",
                    message="The provider job changed before this decision.",
                    details={"current_version": int(row["version"])},
                )
            if row["status"] != "AWAITING_APPROVAL" or row["continuation_prompt"]:
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_JOB_NOT_AWAITING_REVIEW",
                    message="This job is not waiting for change decisions.",
                )
            pending = {str(item["change_id"]): item for item in row["pending_changes"]}
            decisions = {item.change_id: item for item in body.changes}
            if decisions.keys() != pending.keys():
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_DECISION_SET_MISMATCH",
                    message="Every pending provider change must be decided exactly once.",
                )
            round_number = int(row["approval_round"]) + 1
            if round_number > settings.superdocs_max_revision_rounds:
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_REVISION_LIMIT_REACHED",
                    message="The provider revision limit has been reached.",
                )
            for change_id, decision in decisions.items():
                await session.execute(
                    text(
                        """INSERT INTO review.superdocs_decisions
                        (id,public_id,tenant_id,packet_id,job_id,approval_round,change_id,
                         actor_id,decision,change_snapshot,reason)
                        VALUES (:id,:public,:tenant,:packet,:job,:round,:change,:actor,
                         :decision,CAST(:snapshot AS jsonb),:reason)"""
                    ),
                    {
                        "id": uuid4(),
                        "public": new_public_id("sdd"),
                        "tenant": context.tenant_id,
                        "packet": row["packet_id"],
                        "job": row["id"],
                        "round": round_number,
                        "change": change_id,
                        "actor": context.actor_id,
                        "decision": decision.decision,
                        "snapshot": json.dumps(pending[change_id]),
                        "reason": decision.reason,
                    },
                )
            await session.execute(
                text(
                    """INSERT INTO review.audit_log
                    (event_id,tenant_id,packet_id,actor_id,action,subject_type,subject_id,payload)
                    VALUES (:event,:tenant,:packet,:actor,'SUPERDOCS_CHANGES_DECIDED',
                    'SUPERDOCS_JOB',:subject,CAST(:payload AS jsonb))"""
                ),
                {
                    "event": uuid4(),
                    "tenant": context.tenant_id,
                    "packet": row["packet_id"],
                    "actor": context.actor_id,
                    "subject": job_id,
                    "payload": json.dumps(
                        {
                            "approval_round": round_number,
                            "approved": sum(
                                item.decision == "APPROVE" for item in decisions.values()
                            ),
                            "rejected": sum(
                                item.decision == "REJECT" for item in decisions.values()
                            ),
                        }
                    ),
                },
            )
            await session.execute(
                text(
                    """UPDATE document.superdocs_jobs SET status='SUBMITTING_DECISION',
                    approval_round=:round,version=version+1,updated_at=clock_timestamp()
                    WHERE id=:id"""
                ),
                {"round": round_number, "id": row["id"]},
            )
        try:
            async with _provider_client(settings) as client:
                await client.submit_decisions(
                    session_id=str(row["provider_session_id"]),
                    job_id=str(row["provider_job_id"]),
                    decisions=[
                        ApprovalDecision(
                            change_id=item.change_id,
                            approved=item.decision == "APPROVE",
                            feedback=item.reason,
                        )
                        for item in body.changes
                    ],
                )
        except SuperDocsError as error:
            async with session.begin():
                locked = await _get_job_row(session, context, packet_id, job_id, lock=True)
                await _mark_failed(
                    session,
                    locked,
                    code=error.code,
                    message=error.message,
                    retryable=error.retryable,
                )
            raise _provider_error(error) from error
        async with session.begin():
            locked = await _get_job_row(session, context, packet_id, job_id, lock=True)
            await session.execute(
                text(
                    """UPDATE document.superdocs_jobs SET status='IN_PROGRESS',
                    pending_changes='[]'::jsonb,progress_message='Decision submitted.',
                    version=version+1,updated_at=clock_timestamp() WHERE id=:id"""
                ),
                {"id": locked["id"]},
            )
            response = _job_response(await _get_job_row(session, context, packet_id, job_id))
            await repo.complete(
                session,
                tenant_id=context.tenant_id,
                actor_id=context.actor_id,
                operation=operation,
                key=idempotency_key,
                status_code=200,
                response_body=response.model_dump(mode="json"),
            )
            return response
    except Exception:
        await session.rollback()
        await repo.release(
            session,
            tenant_id=context.tenant_id,
            actor_id=context.actor_id,
            operation=operation,
            key=idempotency_key,
        )
        raise


@router.post("/superdocs/jobs/{job_id}/continue", response_model=SuperDocsJobResponse)
async def continue_superdocs_job(
    packet_id: str,
    job_id: str,
    body: ContinueSuperDocsJobRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:decide")],
    settings: Annotated[Settings, Depends(get_settings)],
    if_match: Annotated[str, Header(alias="If-Match")],
) -> SuperDocsJobResponse:
    expected = _version(if_match)
    async with session.begin():
        row = await _get_job_row(session, context, packet_id, job_id, lock=True)
        if int(row["version"]) != expected:
            raise ApiError(
                status_code=412,
                code="SUPERDOCS_JOB_VERSION_CONFLICT",
                message="The provider job changed before this continuation decision.",
                details={"current_version": int(row["version"])},
            )
        if row["status"] != "AWAITING_APPROVAL" or not row["continuation_prompt"]:
            raise ApiError(
                status_code=409,
                code="SUPERDOCS_JOB_NOT_AWAITING_CONTINUATION",
                message="This job is not waiting for a continuation decision.",
            )
        await session.execute(
            text(
                """INSERT INTO review.superdocs_continuations
                (id,public_id,tenant_id,packet_id,job_id,approval_round,actor_id,
                 should_continue,feedback) VALUES
                (:id,:public,:tenant,:packet,:job,:round,:actor,:should_continue,:feedback)"""
            ),
            {
                "id": uuid4(),
                "public": new_public_id("sdc"),
                "tenant": context.tenant_id,
                "packet": row["packet_id"],
                "job": row["id"],
                "round": row["approval_round"],
                "actor": context.actor_id,
                "should_continue": body.should_continue,
                "feedback": body.feedback,
            },
        )
        await session.execute(
            text(
                """INSERT INTO review.audit_log
                (event_id,tenant_id,packet_id,actor_id,action,subject_type,subject_id,payload)
                VALUES (:event,:tenant,:packet,:actor,'SUPERDOCS_CONTINUATION_DECIDED',
                'SUPERDOCS_JOB',:subject,CAST(:payload AS jsonb))"""
            ),
            {
                "event": uuid4(),
                "tenant": context.tenant_id,
                "packet": row["packet_id"],
                "actor": context.actor_id,
                "subject": job_id,
                "payload": json.dumps({"should_continue": body.should_continue}),
            },
        )
        await session.execute(
            text(
                """UPDATE document.superdocs_jobs SET status='SUBMITTING_CONTINUATION',
                version=version+1,updated_at=clock_timestamp() WHERE id=:id"""
            ),
            {"id": row["id"]},
        )
    try:
        async with _provider_client(settings) as client:
            await client.continue_job(
                session_id=str(row["provider_session_id"]),
                job_id=str(row["provider_job_id"]),
                should_continue=body.should_continue,
                feedback=body.feedback,
            )
    except SuperDocsError as error:
        async with session.begin():
            locked = await _get_job_row(session, context, packet_id, job_id, lock=True)
            await _mark_failed(
                session,
                locked,
                code=error.code,
                message=error.message,
                retryable=error.retryable,
            )
        raise _provider_error(error) from error
    async with session.begin():
        locked = await _get_job_row(session, context, packet_id, job_id, lock=True)
        await session.execute(
            text(
                """UPDATE document.superdocs_jobs SET status='IN_PROGRESS',
                continuation_prompt=NULL,progress_message='Continuation submitted.',
                version=version+1,updated_at=clock_timestamp() WHERE id=:id"""
            ),
            {"id": locked["id"]},
        )
        return _job_response(await _get_job_row(session, context, packet_id, job_id))


@router.post("/superdocs/jobs/{job_id}/cancel", response_model=SuperDocsJobResponse)
async def cancel_superdocs_job(
    packet_id: str,
    job_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:write")],
    settings: Annotated[Settings, Depends(get_settings)],
    if_match: Annotated[str, Header(alias="If-Match")],
) -> SuperDocsJobResponse:
    expected = _version(if_match)
    async with session.begin():
        row = await _get_job_row(session, context, packet_id, job_id, lock=True)
        if int(row["version"]) != expected:
            raise ApiError(
                status_code=412,
                code="SUPERDOCS_JOB_VERSION_CONFLICT",
                message="The provider job changed before cancellation.",
                details={"current_version": int(row["version"])},
            )
        if row["status"] not in {"PENDING", "IN_PROGRESS"}:
            raise ApiError(
                status_code=409,
                code="SUPERDOCS_JOB_NOT_CANCELLABLE",
                message="Only pending or in-progress provider jobs can be cancelled.",
            )
        await session.execute(
            text(
                """UPDATE document.superdocs_jobs SET status='CANCELLING',version=version+1,
                updated_at=clock_timestamp() WHERE id=:id"""
            ),
            {"id": row["id"]},
        )
    try:
        async with _provider_client(settings) as client:
            await client.cancel_job(str(row["provider_job_id"]))
    except SuperDocsError as error:
        async with session.begin():
            locked = await _get_job_row(session, context, packet_id, job_id, lock=True)
            await _mark_failed(
                session,
                locked,
                code=error.code,
                message=error.message,
                retryable=error.retryable,
            )
        raise _provider_error(error) from error
    async with session.begin():
        locked = await _get_job_row(session, context, packet_id, job_id, lock=True)
        await session.execute(
            text(
                """UPDATE document.superdocs_jobs SET status='CANCELLED',version=version+1,
                completed_at=clock_timestamp(),updated_at=clock_timestamp() WHERE id=:id"""
            ),
            {"id": locked["id"]},
        )
        return _job_response(await _get_job_row(session, context, packet_id, job_id))
