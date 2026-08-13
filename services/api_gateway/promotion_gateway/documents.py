import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, cast
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, Header
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from promotion_gateway.auth import AuthContext, require_scopes
from promotion_gateway.config import Settings, get_settings
from promotion_gateway.database import get_session
from promotion_gateway.document_html import DocumentHtmlError, validate_document_update
from promotion_gateway.document_rendering import (
    DocumentClaim,
    build_html,
    render_docx,
    render_pdf,
    verify_export,
)
from promotion_gateway.errors import ApiError
from promotion_gateway.idempotency import IdempotencyRepository, request_digest
from promotion_gateway.ids import new_public_id
from promotion_gateway.storage import get_object_storage
from promotion_gateway.superdocs_provider import create_provider_client
from superdocs_client import ExportFormat, SuperDocsError

router = APIRouter(prefix="/packets/{packet_id}", tags=["Controlled documents"])


class ProposalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    ordinal: int
    section_key: str
    proposed_text: str
    citation_marker: str
    status: str
    version: int


class ExportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    format: Literal["DOCX", "PDF"]
    status: str
    filename: str | None
    size_bytes: int | None
    verification: dict[str, Any]
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    download_url: str | None


class DocumentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    version: int
    status: str
    provider_mode: str
    provider_configured: bool
    claim_count: int
    proposals: list[ProposalResponse]
    exports: list[ExportResponse]
    created_at: datetime


class DocumentPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    packet_id: str
    items: list[DocumentResponse]


class ProposalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["APPROVE", "REJECT"]
    reason: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_reason(self) -> "ProposalDecisionRequest":
        if self.decision == "REJECT" and (self.reason is None or len(self.reason.strip()) < 3):
            raise ValueError("a rejection reason of at least three characters is required")
        return self


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["DOCX", "PDF"]


class ProposalDecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: str
    status: str
    version: int
    document_status: str


class EditorDocumentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    status: str
    edit_version: int
    content_html: str
    touched_chunk_ids: list[str]


class SaveEditorDocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_html: str = Field(min_length=20, max_length=2_000_000)
    touched_chunk_ids: list[str] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def require_unique_chunk_ids(self) -> "SaveEditorDocumentRequest":
        if len(self.touched_chunk_ids) != len(set(self.touched_chunk_ids)):
            raise ValueError("touched_chunk_ids must be unique")
        return self


def _version(value: str) -> int:
    try:
        result = int(value.strip().removeprefix("W/").strip().strip('"'))
    except ValueError as exc:
        raise ApiError(
            status_code=400,
            code="INVALID_IF_MATCH",
            message="If-Match must contain the current proposal version.",
        ) from exc
    if result < 1:
        raise ApiError(
            status_code=400,
            code="INVALID_IF_MATCH",
            message="If-Match must contain the current proposal version.",
        )
    return result


async def _list_rows(
    session: AsyncSession, context: AuthContext, packet_id: str, provider_configured: bool
) -> list[DocumentResponse]:
    docs = (
        (
            await session.execute(
                text("""
        SELECT d.id,d.public_id,d.title,d.version_number,d.status,d.provider_mode,d.created_at,
               count(dc.claim_id) AS claim_count
        FROM packet.document_versions d JOIN packet.packets p ON p.id=d.packet_id
        LEFT JOIN packet.document_claims dc ON dc.document_id=d.id
        WHERE d.tenant_id=:tenant AND p.public_id=:packet
        GROUP BY d.id ORDER BY d.version_number DESC
    """),
                {"tenant": context.tenant_id, "packet": packet_id},
            )
        )
        .mappings()
        .all()
    )
    result: list[DocumentResponse] = []
    for doc in docs:
        proposals = (
            (
                await session.execute(
                    text("""
            SELECT public_id,ordinal,section_key,proposed_text,citation_marker,status,version
            FROM review.document_proposals WHERE document_id=:doc ORDER BY ordinal
        """),
                    {"doc": doc["id"]},
                )
            )
            .mappings()
            .all()
        )
        exports = (
            (
                await session.execute(
                    text("""
            SELECT public_id,format,status,filename,size_bytes,verification_manifest
            FROM packet.document_exports WHERE document_id=:doc ORDER BY created_at DESC
        """),
                    {"doc": doc["id"]},
                )
            )
            .mappings()
            .all()
        )
        result.append(
            DocumentResponse(
                id=str(doc["public_id"]),
                title=str(doc["title"]),
                version=int(doc["version_number"]),
                status=str(doc["status"]),
                provider_mode=str(doc["provider_mode"]),
                provider_configured=provider_configured,
                claim_count=int(doc["claim_count"]),
                proposals=[
                    ProposalResponse(
                        id=str(p["public_id"]),
                        ordinal=int(p["ordinal"]),
                        section_key=str(p["section_key"]),
                        proposed_text=str(p["proposed_text"]),
                        citation_marker=str(p["citation_marker"]),
                        status=str(p["status"]),
                        version=int(p["version"]),
                    )
                    for p in proposals
                ],
                exports=[
                    ExportResponse(
                        id=str(e["public_id"]),
                        format=cast(Literal["DOCX", "PDF"], str(e["format"])),
                        status=str(e["status"]),
                        filename=e["filename"],
                        size_bytes=e["size_bytes"],
                        verification=dict(e["verification_manifest"] or {}),
                        warnings=list(
                            dict(e["verification_manifest"] or {}).get(
                                "provider_warnings", []
                            )
                        ),
                        download_url=(
                            f"/api/v1/packets/{packet_id}/exports/{e['public_id']}/download"
                            if e["status"] == "VERIFIED"
                            else None
                        ),
                    )
                    for e in exports
                ],
                created_at=doc["created_at"],
            )
        )
    return result


@router.get("/documents", response_model=DocumentPage)
async def list_documents(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:read")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DocumentPage:
    return DocumentPage(
        packet_id=packet_id,
        items=await _list_rows(session, context, packet_id, settings.superdocs_configured),
    )


@router.post("/documents/generate", response_model=DocumentResponse, status_code=201)
async def generate_document(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:write")],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=16, max_length=128)],
) -> DocumentResponse:
    repo = IdempotencyRepository()
    operation = f"generate_document:{packet_id}"
    reservation = await repo.reserve(
        session,
        tenant_id=context.tenant_id,
        actor_id=context.actor_id,
        operation=operation,
        key=idempotency_key,
        digest=request_digest({"packet_id": packet_id}),
    )
    if not reservation.acquired:
        return DocumentResponse.model_validate(reservation.response_body)
    try:
        async with session.begin():
            packet = (
                (
                    await session.execute(
                        text("""SELECT id,title,target_role,target_level,version
              FROM packet.packets WHERE tenant_id=:tenant AND public_id=:packet FOR UPDATE"""),
                        {"tenant": context.tenant_id, "packet": packet_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
            if packet is None:
                raise ApiError(
                    status_code=404, code="PACKET_NOT_FOUND", message="Packet was not found."
                )
            rows = (
                (
                    await session.execute(
                        text("""SELECT c.id,c.content,crit.criterion_key,
              crit.title AS criterion_title,cc.quote,cc.source_locator,av.filename
              FROM packet.claims c JOIN catalog.rubric_criteria crit ON crit.id=c.criterion_id
              JOIN packet.claim_citations cc ON cc.claim_id=c.id
              JOIN ingestion.evidence_chunks ec ON ec.id=cc.chunk_id
              JOIN ingestion.artifact_versions av ON av.id=ec.artifact_version_id
              WHERE c.tenant_id=:tenant AND c.packet_id=:packet AND c.status='APPROVED'
              ORDER BY crit.sort_order,c.created_at"""),
                        {"tenant": context.tenant_id, "packet": packet["id"]},
                    )
                )
                .mappings()
                .all()
            )
            if not rows:
                raise ApiError(
                    status_code=409,
                    code="APPROVED_CLAIMS_REQUIRED",
                    message="At least one approved citation-backed claim is required.",
                )
            snapshots = [
                DocumentClaim(
                    index,
                    str(row["criterion_title"]),
                    str(row["content"]),
                    f"[C{index}]",
                    str(row["quote"]),
                    str(row["filename"]),
                    dict(row["source_locator"]),
                )
                for index, row in enumerate(rows, 1)
            ]
            doc_id = uuid4()
            public_id = new_public_id("doc")
            next_version = int(
                (
                    await session.execute(
                        text("""SELECT coalesce(max(version_number),0)+1
                          FROM packet.document_versions WHERE packet_id=:packet"""),
                        {"packet": packet["id"]},
                    )
                ).scalar_one()
            )
            html = build_html(
                str(packet["title"]),
                str(packet["target_role"]),
                str(packet["target_level"]),
                snapshots,
            )
            await session.execute(
                text(
                    """UPDATE document.superdocs_jobs
                    SET status='EXPIRED',version=version+1,
                        last_error_code='SUPERDOCS_JOB_EXPIRED',
                        last_error_message='The provider review window expired.',
                        completed_at=clock_timestamp(),updated_at=clock_timestamp()
                    WHERE packet_id=:packet AND expires_at <= clock_timestamp()
                      AND status IN ('STARTING','PENDING','IN_PROGRESS','AWAITING_APPROVAL',
                       'SUBMITTING_DECISION','SUBMITTING_CONTINUATION','CANCELLING')"""
                ),
                {"packet": packet["id"]},
            )
            await session.execute(
                text("""UPDATE packet.document_versions
                  SET status='SUPERSEDED',updated_at=clock_timestamp()
                  WHERE packet_id=:packet AND status='IN_REVIEW'
                    AND NOT EXISTS (SELECT 1 FROM document.superdocs_jobs j
                      WHERE j.document_id=packet.document_versions.id AND j.status IN
                      ('STARTING','PENDING','IN_PROGRESS','AWAITING_APPROVAL',
                       'SUBMITTING_DECISION','SUBMITTING_CONTINUATION','CANCELLING'))"""),
                {"packet": packet["id"]},
            )
            active_jobs = int(
                (
                    await session.execute(
                        text("""SELECT count(*) FROM document.superdocs_jobs j
                          JOIN packet.document_versions d ON d.id=j.document_id
                          WHERE d.packet_id=:packet AND d.status='IN_REVIEW' AND j.status IN
                          ('STARTING','PENDING','IN_PROGRESS','AWAITING_APPROVAL',
                           'SUBMITTING_DECISION','SUBMITTING_CONTINUATION','CANCELLING')"""),
                        {"packet": packet["id"]},
                    )
                ).scalar_one()
            )
            if active_jobs:
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_JOB_ACTIVE",
                    message="Finish or cancel the active SuperDocs job before regenerating.",
                )
            await session.execute(
                text("""INSERT INTO packet.document_versions
              (id,public_id,tenant_id,packet_id,version_number,title,content_html,content_sha256,
               source_packet_version,created_by) VALUES
              (:id,:public,:tenant,:packet,:version,:title,:html,:sha,:source_version,:actor)"""),
                {
                    "id": doc_id,
                    "public": public_id,
                    "tenant": context.tenant_id,
                    "packet": packet["id"],
                    "version": next_version,
                    "title": f"{packet['title']} - Promotion Brief",
                    "html": html,
                    "sha": hashlib.sha256(html.encode()).digest(),
                    "source_version": packet["version"],
                    "actor": context.actor_id,
                },
            )
            for snapshot, row in zip(snapshots, rows, strict=True):
                await session.execute(
                    text("""INSERT INTO packet.document_claims
                  (document_id,tenant_id,packet_id,claim_id,ordinal,criterion_title,claim_snapshot,
                   claim_sha256,citation_marker,citation_quote_snapshot,citation_quote_sha256,
                   source_locator,artifact_filename) VALUES
                  (:doc,:tenant,:packet,:claim,:ordinal,:criterion,:content,:claim_sha,:marker,
                   :quote,:quote_sha,CAST(:locator AS jsonb),:filename)"""),
                    {
                        "doc": doc_id,
                        "tenant": context.tenant_id,
                        "packet": packet["id"],
                        "claim": row["id"],
                        "ordinal": snapshot.ordinal,
                        "criterion": snapshot.criterion_title,
                        "content": snapshot.content,
                        "claim_sha": hashlib.sha256(snapshot.content.encode()).digest(),
                        "marker": snapshot.marker,
                        "quote": snapshot.quote,
                        "quote_sha": hashlib.sha256(snapshot.quote.encode()).digest(),
                        "locator": json.dumps(snapshot.locator),
                        "filename": snapshot.filename,
                    },
                )
                await session.execute(
                    text("""INSERT INTO review.document_proposals
                  (id,public_id,tenant_id,packet_id,document_id,claim_id,ordinal,section_key,
                   proposed_text,citation_marker) VALUES
                  (:id,:public,:tenant,:packet,:doc,:claim,:ordinal,:section,:content,:marker)"""),
                    {
                        "id": uuid4(),
                        "public": new_public_id("dpr"),
                        "tenant": context.tenant_id,
                        "packet": packet["id"],
                        "doc": doc_id,
                        "claim": row["id"],
                        "ordinal": snapshot.ordinal,
                        "section": row["criterion_key"],
                        "content": snapshot.content,
                        "marker": snapshot.marker,
                    },
                )
            await session.execute(
                text("""UPDATE packet.packets
                  SET current_document_id=:doc,status='DOCUMENT_REVIEW',version=version+1,
                      updated_at=clock_timestamp() WHERE id=:packet"""),
                {"doc": doc_id, "packet": packet["id"]},
            )
            result = (await _list_rows(session, context, packet_id, settings.superdocs_configured))[
                0
            ]
            await repo.complete(
                session,
                tenant_id=context.tenant_id,
                actor_id=context.actor_id,
                operation=operation,
                key=idempotency_key,
                status_code=201,
                response_body=result.model_dump(mode="json"),
            )
        return result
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


@router.post("/document-proposals/{proposal_id}/decisions", response_model=ProposalDecisionResponse)
async def decide_document_proposal(
    packet_id: str,
    proposal_id: str,
    body: ProposalDecisionRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:decide")],
    if_match: Annotated[str, Header(alias="If-Match")],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=16, max_length=128)],
) -> ProposalDecisionResponse:
    expected = _version(if_match)
    repo = IdempotencyRepository()
    operation = f"decide_document_proposal:{proposal_id}"
    reservation = await repo.reserve(
        session,
        tenant_id=context.tenant_id,
        actor_id=context.actor_id,
        operation=operation,
        key=idempotency_key,
        digest=request_digest(
            {
                "packet": packet_id,
                "proposal": proposal_id,
                "expected": expected,
                **body.model_dump(),
            }
        ),
    )
    if not reservation.acquired:
        return ProposalDecisionResponse.model_validate(reservation.response_body)
    try:
        async with session.begin():
            row = (
                (
                    await session.execute(
                        text("""
                SELECT pr.id,pr.document_id,pr.packet_id,pr.status,pr.version
                FROM review.document_proposals pr JOIN packet.packets p ON p.id=pr.packet_id
                WHERE pr.tenant_id=:tenant AND p.public_id=:packet AND pr.public_id=:proposal
                FOR UPDATE OF pr
            """),
                        {"tenant": context.tenant_id, "packet": packet_id, "proposal": proposal_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ApiError(
                    status_code=404,
                    code="DOCUMENT_PROPOSAL_NOT_FOUND",
                    message="Document proposal was not found.",
                )
            if int(row["version"]) != expected:
                raise ApiError(
                    status_code=412,
                    code="PROPOSAL_VERSION_CONFLICT",
                    message="The proposal changed before this decision.",
                    details={"current_version": int(row["version"])},
                )
            if row["status"] != "PENDING":
                raise ApiError(
                    status_code=409,
                    code="PROPOSAL_ALREADY_DECIDED",
                    message="The proposal already has a terminal decision.",
                )
            provider_job_active = bool(
                (
                    await session.execute(
                        text("""SELECT EXISTS(SELECT 1 FROM document.superdocs_jobs
                          WHERE document_id=:document AND status IN
                          ('STARTING','PENDING','IN_PROGRESS','AWAITING_APPROVAL',
                           'SUBMITTING_DECISION','SUBMITTING_CONTINUATION','CANCELLING'))"""),
                        {"document": row["document_id"]},
                    )
                ).scalar_one()
            )
            if provider_job_active:
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_JOB_ACTIVE",
                    message="Finish the SuperDocs change review before approving this document.",
                )
            target = "APPROVED" if body.decision == "APPROVE" else "REJECTED"
            await session.execute(
                text("""INSERT INTO review.document_decisions
              (id,public_id,tenant_id,packet_id,proposal_id,actor_id,decision,
               proposal_version,reason) VALUES
              (:id,:public,:tenant,:packet,:proposal,:actor,:decision,:version,:reason)"""),
                {
                    "id": uuid4(),
                    "public": new_public_id("ddc"),
                    "tenant": context.tenant_id,
                    "packet": row["packet_id"],
                    "proposal": row["id"],
                    "actor": context.actor_id,
                    "decision": body.decision,
                    "version": expected,
                    "reason": body.reason,
                },
            )
            await session.execute(
                text("""UPDATE review.document_proposals
              SET status=:status,version=version+1,updated_at=clock_timestamp() WHERE id=:id"""),
                {"status": target, "id": row["id"]},
            )
            await session.execute(
                text("""INSERT INTO review.audit_log
                  (event_id,tenant_id,packet_id,actor_id,action,subject_type,subject_id,payload)
                  VALUES (:event,:tenant,:packet,:actor,:action,'DOCUMENT_PROPOSAL',:subject,
                          CAST(:payload AS jsonb))"""),
                {
                    "event": uuid4(),
                    "tenant": context.tenant_id,
                    "packet": row["packet_id"],
                    "actor": context.actor_id,
                    "action": f"DOCUMENT_PROPOSAL_{target}",
                    "subject": proposal_id,
                    "payload": json.dumps(
                        {"decision": body.decision, "reason": body.reason},
                        separators=(",", ":"),
                    ),
                },
            )
            counts = (
                (
                    await session.execute(
                        text("""SELECT
              count(*) FILTER (WHERE status='PENDING') AS pending,
              count(*) FILTER (WHERE status='REJECTED') AS rejected
              FROM review.document_proposals WHERE document_id=:doc"""),
                        {"doc": row["document_id"]},
                    )
                )
                .mappings()
                .one()
            )
            document_status = "IN_REVIEW"
            if int(counts["pending"]) == 0 and int(counts["rejected"]) == 0:
                await session.execute(
                    text("""UPDATE packet.document_versions
                  SET status='APPROVED',approved_by=:actor,approved_at=clock_timestamp(),
                      updated_at=clock_timestamp() WHERE id=:doc"""),
                    {"actor": context.actor_id, "doc": row["document_id"]},
                )
                document_status = "APPROVED"
            result = ProposalDecisionResponse(
                proposal_id=proposal_id,
                status=target,
                version=expected + 1,
                document_status=document_status,
            )
            await repo.complete(
                session,
                tenant_id=context.tenant_id,
                actor_id=context.actor_id,
                operation=operation,
                key=idempotency_key,
                status_code=200,
                response_body=result.model_dump(mode="json"),
            )
        return result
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


async def _document_claims(session: AsyncSession, document_id: object) -> list[DocumentClaim]:
    rows = (
        (
            await session.execute(
                text("""SELECT ordinal,criterion_title,claim_snapshot,
      citation_marker,citation_quote_snapshot,artifact_filename,source_locator
      FROM packet.document_claims WHERE document_id=:doc ORDER BY ordinal"""),
                {"doc": document_id},
            )
        )
        .mappings()
        .all()
    )
    return [
        DocumentClaim(
            int(row["ordinal"]),
            str(row["criterion_title"]),
            str(row["claim_snapshot"]),
            str(row["citation_marker"]),
            str(row["citation_quote_snapshot"]),
            str(row["artifact_filename"]),
            dict(row["source_locator"]),
        )
        for row in rows
    ]


async def _editor_document(
    session: AsyncSession,
    context: AuthContext,
    packet_id: str,
    document_id: str,
    *,
    lock: bool = False,
) -> Any:
    query = (
        text(
            """SELECT d.id,d.public_id,d.packet_id,d.status,d.edit_version,
            d.content_html,d.content_sha256,d.touched_chunk_ids
            FROM packet.document_versions d
            JOIN packet.packets p ON p.id=d.packet_id
            WHERE d.tenant_id=:tenant AND p.public_id=:packet
              AND d.public_id=:document AND p.current_document_id=d.id
            FOR UPDATE OF d"""
        )
        if lock
        else text(
            """SELECT d.id,d.public_id,d.packet_id,d.status,d.edit_version,
            d.content_html,d.content_sha256,d.touched_chunk_ids
            FROM packet.document_versions d
            JOIN packet.packets p ON p.id=d.packet_id
            WHERE d.tenant_id=:tenant AND p.public_id=:packet
              AND d.public_id=:document AND p.current_document_id=d.id"""
        )
    )
    return (
        (
            await session.execute(
                query,
                {
                    "tenant": context.tenant_id,
                    "packet": packet_id,
                    "document": document_id,
                },
            )
        )
        .mappings()
        .one_or_none()
    )


def _editor_response(row: Any) -> EditorDocumentResponse:
    return EditorDocumentResponse(
        id=str(row["public_id"]),
        status=str(row["status"]),
        edit_version=int(row["edit_version"]),
        content_html=str(row["content_html"]),
        touched_chunk_ids=list(row["touched_chunk_ids"] or []),
    )


@router.get("/documents/{document_id}/content", response_model=EditorDocumentResponse)
async def get_editor_document(
    packet_id: str,
    document_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:read")],
) -> EditorDocumentResponse:
    row = await _editor_document(session, context, packet_id, document_id)
    if row is None:
        raise ApiError(
            status_code=404,
            code="DOCUMENT_NOT_FOUND",
            message="The current controlled document was not found.",
        )
    return _editor_response(row)


@router.post("/documents/{document_id}/content", response_model=EditorDocumentResponse)
async def save_editor_document(
    packet_id: str,
    document_id: str,
    body: SaveEditorDocumentRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:write")],
    if_match: Annotated[str, Header(alias="If-Match")],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=16, max_length=128)],
) -> EditorDocumentResponse:
    expected = _version(if_match)
    repo = IdempotencyRepository()
    operation = f"save_document_content:{document_id}:{expected}"
    reservation = await repo.reserve(
        session,
        tenant_id=context.tenant_id,
        actor_id=context.actor_id,
        operation=operation,
        key=idempotency_key,
        digest=request_digest(body.model_dump()),
    )
    if not reservation.acquired:
        return EditorDocumentResponse.model_validate(reservation.response_body)
    try:
        async with session.begin():
            row = await _editor_document(
                session, context, packet_id, document_id, lock=True
            )
            if row is None:
                raise ApiError(
                    status_code=404,
                    code="DOCUMENT_NOT_FOUND",
                    message="The current controlled document was not found.",
                )
            if row["status"] != "IN_REVIEW":
                raise ApiError(
                    status_code=409,
                    code="DOCUMENT_NOT_EDITABLE",
                    message="Only an in-review controlled document can be edited.",
                )
            if int(row["edit_version"]) != expected:
                raise ApiError(
                    status_code=412,
                    code="DOCUMENT_EDIT_VERSION_CONFLICT",
                    message="The document changed before this save.",
                    details={"current_version": int(row["edit_version"])},
                )
            active_job = bool(
                (
                    await session.execute(
                        text(
                            """SELECT EXISTS(SELECT 1 FROM document.superdocs_jobs
                            WHERE document_id=:document AND status IN
                            ('STARTING','PENDING','IN_PROGRESS','AWAITING_APPROVAL',
                             'SUBMITTING_DECISION','SUBMITTING_CONTINUATION','CANCELLING'))"""
                        ),
                        {"document": row["id"]},
                    )
                ).scalar_one()
            )
            if active_job:
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_JOB_ACTIVE",
                    message="Finish the active SuperDocs review before editing the document.",
                )
            try:
                validated = validate_document_update(
                    str(row["content_html"]),
                    body.content_html,
                    set(body.touched_chunk_ids),
                )
            except DocumentHtmlError as error:
                raise ApiError(
                    status_code=422,
                    code="UNSAFE_DOCUMENT_HTML",
                    message=str(error),
                ) from error
            before_digest = bytes(row["content_sha256"])
            after_digest = hashlib.sha256(validated.html.encode("utf-8")).digest()
            if after_digest == before_digest:
                raise ApiError(
                    status_code=409,
                    code="DOCUMENT_CONTENT_UNCHANGED",
                    message="The submitted document did not contain a content change.",
                )
            next_version = expected + 1
            await session.execute(
                text(
                    """UPDATE packet.document_versions
                    SET content_html=:html,content_sha256=:digest,edit_version=:version,
                        touched_chunk_ids=CAST(:chunks AS jsonb),updated_at=clock_timestamp()
                    WHERE id=:id"""
                ),
                {
                    "id": row["id"],
                    "html": validated.html,
                    "digest": after_digest,
                    "version": next_version,
                    "chunks": json.dumps(body.touched_chunk_ids),
                },
            )
            await session.execute(
                text(
                    """INSERT INTO review.document_content_edits
                    (id,public_id,tenant_id,packet_id,document_id,actor_id,
                     base_edit_version,result_edit_version,before_sha256,after_sha256,
                     touched_chunk_ids)
                    VALUES (:id,:public,:tenant,:packet,:document,:actor,:base,:result,
                     :before,:after,CAST(:chunks AS jsonb))"""
                ),
                {
                    "id": uuid4(),
                    "public": new_public_id("dce"),
                    "tenant": context.tenant_id,
                    "packet": row["packet_id"],
                    "document": row["id"],
                    "actor": context.actor_id,
                    "base": expected,
                    "result": next_version,
                    "before": before_digest,
                    "after": after_digest,
                    "chunks": json.dumps(body.touched_chunk_ids),
                },
            )
            result = _editor_response(
                await _editor_document(session, context, packet_id, document_id)
            )
            await repo.complete(
                session,
                tenant_id=context.tenant_id,
                actor_id=context.actor_id,
                operation=operation,
                key=idempotency_key,
                status_code=200,
                response_body=result.model_dump(mode="json"),
            )
        return result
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


@router.post("/exports", response_model=ExportResponse, status_code=201)
async def create_export(
    packet_id: str,
    body: ExportRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:write")],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=16, max_length=128)],
) -> ExportResponse:
    repo = IdempotencyRepository()
    operation = f"export_document:{packet_id}:{body.format}"
    reservation = await repo.reserve(
        session,
        tenant_id=context.tenant_id,
        actor_id=context.actor_id,
        operation=operation,
        key=idempotency_key,
        digest=request_digest({"packet": packet_id, "format": body.format}),
    )
    if not reservation.acquired:
        return ExportResponse.model_validate(reservation.response_body)
    object_key: str | None = None
    try:
        async with session.begin():
            document = (
                (
                    await session.execute(
                        text("""SELECT d.id,d.title,d.content_html,d.provider_mode,
              p.id AS packet_uuid,p.target_role,p.target_level,
              (SELECT j.provider_session_id FROM document.superdocs_jobs j
               WHERE j.document_id=d.id AND j.status='COMPLETED'
               ORDER BY j.completed_at DESC LIMIT 1) AS provider_session_id
              FROM packet.document_versions d
              JOIN packet.packets p ON p.id=d.packet_id
              WHERE d.tenant_id=:tenant AND p.public_id=:packet AND d.status='APPROVED'
                AND p.current_document_id=d.id
              LIMIT 1"""),
                        {"tenant": context.tenant_id, "packet": packet_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
            if document is None:
                raise ApiError(
                    status_code=409,
                    code="APPROVED_DOCUMENT_REQUIRED",
                    message="Approve every document proposal before export.",
                )
            claims = await _document_claims(session, document["id"])
        warnings: list[dict[str, Any]] = []
        if document["provider_mode"] == "SUPERDOCS":
            provider_session_id = document["provider_session_id"]
            if not settings.superdocs_configured:
                raise ApiError(
                    status_code=503,
                    code="SUPERDOCS_NOT_CONFIGURED",
                    message="SuperDocs is required to export this controlled document.",
                )
            if not provider_session_id:
                raise ApiError(
                    status_code=409,
                    code="SUPERDOCS_COMPLETED_SESSION_REQUIRED",
                    message="A completed SuperDocs editing session is required before export.",
                )
            try:
                async with create_provider_client(settings) as client:
                    exported = await client.export_document(
                        export_format=ExportFormat(body.format.lower()),
                        session_id=str(provider_session_id),
                        filename=f"{packet_id}-promotion-brief.{body.format.lower()}",
                    )
            except SuperDocsError as error:
                raise ApiError(
                    status_code=503 if error.retryable else 502,
                    code=error.code,
                    message=error.message,
                    retryable=error.retryable,
                    suggested_action=(
                        "retry_provider_operation"
                        if error.retryable
                        else "check_provider_request"
                    ),
                ) from error
            content = exported.content
            warnings = [dict(item) for item in exported.warnings]
        else:
            renderer = render_docx if body.format == "DOCX" else render_pdf
            content = await anyio.to_thread.run_sync(
                renderer,
                str(document["title"]),
                str(document["target_role"]),
                str(document["target_level"]),
                claims,
            )
        manifest = await anyio.to_thread.run_sync(verify_export, content, body.format, claims)
        manifest["provider_warnings"] = warnings
        if not manifest["verified"]:
            raise ApiError(
                status_code=409,
                code="EXPORT_VERIFICATION_FAILED",
                message="The export did not preserve every claim and citation.",
            )
        async with session.begin():
            export_public = new_public_id("exp")
            filename = Path(
                f"{packet_id}-promotion-brief.{body.format.lower()}"
            ).name
            object_key = (
                f"tenants/{context.tenant_id}/packets/{packet_id}/exports/"
                f"{export_public}/{filename}"
            )
            media = (
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                if body.format == "DOCX"
                else "application/pdf"
            )
            await get_object_storage().put(
                object_key=object_key, content=content, content_type=media
            )
            await session.execute(
                text("""INSERT INTO packet.document_exports
              (id,public_id,tenant_id,packet_id,document_id,format,status,object_key,filename,
               media_type,size_bytes,sha256,verification_manifest,created_by,completed_at)
              VALUES (:id,:public,:tenant,:packet,:document,:format,'VERIFIED',:object,:filename,
               :media,:size,:sha,CAST(:manifest AS jsonb),:actor,clock_timestamp())"""),
                {
                    "id": uuid4(),
                    "public": export_public,
                    "tenant": context.tenant_id,
                    "packet": document["packet_uuid"],
                    "document": document["id"],
                    "format": body.format,
                    "object": object_key,
                    "filename": filename,
                    "media": media,
                    "size": len(content),
                    "sha": hashlib.sha256(content).digest(),
                    "manifest": json.dumps(manifest),
                    "actor": context.actor_id,
                },
            )
            await session.execute(
                text("""UPDATE packet.packets
              SET status='COMPLETE',version=version+1,updated_at=clock_timestamp()
              WHERE id=:packet"""),
                {"packet": document["packet_uuid"]},
            )
            result = ExportResponse(
                id=export_public,
                format=body.format,
                status="VERIFIED",
                filename=filename,
                size_bytes=len(content),
                verification=manifest,
                warnings=warnings,
                download_url=f"/api/v1/packets/{packet_id}/exports/{export_public}/download",
            )
            await repo.complete(
                session,
                tenant_id=context.tenant_id,
                actor_id=context.actor_id,
                operation=operation,
                key=idempotency_key,
                status_code=201,
                response_body=result.model_dump(mode="json"),
            )
        return result
    except Exception:
        await session.rollback()
        if object_key is not None:
            await get_object_storage().remove(object_key)
        await repo.release(
            session,
            tenant_id=context.tenant_id,
            actor_id=context.actor_id,
            operation=operation,
            key=idempotency_key,
        )
        raise


@router.get("/exports/{export_id}/download")
async def download_export(
    packet_id: str,
    export_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:read")],
) -> StreamingResponse:
    row = (
        (
            await session.execute(
                text("""SELECT e.object_key,e.filename,e.media_type,e.sha256
      FROM packet.document_exports e JOIN packet.packets p ON p.id=e.packet_id
      WHERE e.tenant_id=:tenant AND p.public_id=:packet AND e.public_id=:export
        AND e.status='VERIFIED'"""),
                {"tenant": context.tenant_id, "packet": packet_id, "export": export_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ApiError(
            status_code=404, code="EXPORT_NOT_FOUND", message="Verified export was not found."
        )
    expected_sha256 = bytes(row["sha256"])
    content = await get_object_storage().stream_verified(
        str(row["object_key"]), expected_sha256
    )
    return StreamingResponse(
        content,
        media_type=str(row["media_type"]),
        headers={
            "Content-Disposition": f'attachment; filename="{row["filename"]}"',
            "Cache-Control": "private, no-store",
            "X-Content-SHA256": expected_sha256.hex(),
        },
    )
