import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, cast

import anyio
from agent_orchestrator.graph import source_records
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from agent_orchestrator import DocumentInput, SourceSegment
from promotion_gateway.agent_runs import _postgres_url, _read_workflow, _run_row
from promotion_gateway.auth import AuthContext, require_scopes
from promotion_gateway.config import Settings, get_settings
from promotion_gateway.database import get_session

router = APIRouter(prefix="/packets/{packet_id}/agent/runs", tags=["Evidence replay"])


class RunSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    status: str
    previous_run_id: str | None
    changed_document_ids: list[str]
    result_hash: str
    estimated_cost_usd: float
    created_at: datetime
    completed_at: datetime | None


class RunPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    items: list[RunSummary]
    total: int


class ProofSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    filename: str
    chunk_id: str
    line: int
    source_locator: dict[str, Any]
    quote: str | None
    redacted: bool


class ClaimProof(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    status: Literal["PENDING", "APPROVED", "REJECTED", "PRESERVED"]
    hash_status: Literal["NEW", "CHANGED", "UNCHANGED"]
    before: str | None
    after: str
    previous_sha256: str | None
    current_sha256: str
    changed_by_document: bool
    feedback: str | None
    citations: list[ProofSource]


class FindingProof(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    code: str
    severity: str
    message: str
    decision: bool | None
    feedback: str | None
    sources: list[ProofSource]


class ReplayEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sequence: int
    event_type: str
    actor: str
    payload: dict[str, Any]
    created_at: datetime
    previous_hash: str | None
    record_hash: str
    hash_valid: bool
    link_valid: bool


class ExportProof(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    format: str
    status: str
    filename: str | None
    size_bytes: int | None
    sha256: str | None
    verification: dict[str, Any]
    completed_at: datetime | None


class ProofResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    run: RunSummary
    source_content_redacted: bool
    planning_reason: str
    execution_plan: list[str]
    stage_trace: list[dict[str, Any]]
    change_manifest: dict[str, Any]
    claims: list[ClaimProof]
    claim_total: int
    findings: list[FindingProof]
    events: list[ReplayEvent]
    event_total: int
    latest_export: ExportProof | None


class VerificationCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    status: Literal["PASS", "FAIL", "NOT_RUN", "NOT_APPLICABLE"]
    detail: str


class ProofVerificationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    run_id: str
    status: Literal["VERIFIED", "PARTIAL", "FAILED"]
    verified_at: datetime
    checks: list[VerificationCheck]
    result_hash: str


def _run_summary(row: dict[str, Any]) -> RunSummary:
    metrics = cast(dict[str, Any], row.get("metrics") or {})
    cost = metrics.get("estimated_cost_usd", 0.0)
    return RunSummary(
        id=str(row["public_id"]),
        status=str(row["status"]),
        previous_run_id=(
            str(row["previous_public_id"]) if row.get("previous_public_id") else None
        ),
        changed_document_ids=[str(value) for value in row.get("changed_document_ids") or []],
        result_hash=str(row.get("result_hash") or ""),
        estimated_cost_usd=float(cost) if isinstance(cost, (int, float)) else 0.0,
        created_at=cast(datetime, row["created_at"]),
        completed_at=cast(datetime | None, row.get("completed_at")),
    )


async def _proof_run_row(
    session: AsyncSession, context: AuthContext, packet_id: str, run_id: str
) -> dict[str, Any]:
    row = await _run_row(session, context, packet_id, run_id)
    previous_public = None
    if row.get("previous_run_id"):
        previous_public = (
            await session.execute(
                text("SELECT public_id FROM agent.runs WHERE id=:id AND tenant_id=:tenant"),
                {"id": row["previous_run_id"], "tenant": context.tenant_id},
            )
        ).scalar_one_or_none()
    row["previous_public_id"] = previous_public
    return row


def _source(value: dict[str, Any], reveal: bool) -> ProofSource:
    return ProofSource(
        document_id=str(value.get("document_id", "")),
        filename=str(value.get("filename", "Unknown source")),
        chunk_id=str(value.get("chunk_id") or ""),
        line=int(value.get("line", 0) or 0),
        source_locator=cast(dict[str, Any], value.get("source_locator") or {}),
        quote=str(value.get("quote", "")) if reveal else None,
        redacted=not reveal,
    )


def build_claim_proofs(state: dict[str, Any], *, reveal_sources: bool) -> list[ClaimProof]:
    proposals = cast(list[dict[str, Any]], state.get("proposals", []))
    committed = cast(list[dict[str, Any]], state.get("committed_claims", []))
    superseded = cast(list[dict[str, Any]], state.get("superseded_claims", []))
    decisions = {
        str(item.get("proposal_id")): item
        for item in cast(list[dict[str, Any]], state.get("decisions", []))
    }
    committed_by_id = {str(item.get("id")): item for item in committed}
    changed_documents = {str(value) for value in state.get("changed_document_ids", [])}
    unchanged = cast(dict[str, str], state.get("unchanged_claim_hashes", {}))
    proofs: list[ClaimProof] = []

    for proposal in proposals:
        proposal_id = str(proposal.get("id", ""))
        citation_values = cast(list[dict[str, Any]], proposal.get("citations", []))
        proposal_documents = {str(item.get("document_id", "")) for item in citation_values}
        prior = next(
            (
                item
                for item in superseded
                if proposal_documents
                & {
                    str(citation.get("document_id", ""))
                    for citation in cast(list[dict[str, Any]], item.get("citations", []))
                }
            ),
            None,
        )
        after = str(proposal.get("text", ""))
        current = committed_by_id.get(proposal_id)
        decision = decisions.get(proposal_id)
        approved = bool(decision.get("approved")) if decision is not None else None
        status: Literal["PENDING", "APPROVED", "REJECTED", "PRESERVED"]
        if approved is True or current is not None:
            status = "APPROVED"
        elif approved is False:
            status = "REJECTED"
        else:
            status = "PENDING"
        previous_hash = str(prior.get("sha256")) if prior else None
        current_hash = (
            str(current.get("sha256"))
            if current
            else hashlib.sha256(after.encode()).hexdigest()
        )
        hash_status: Literal["NEW", "CHANGED", "UNCHANGED"] = (
            "NEW" if prior is None else "UNCHANGED" if previous_hash == current_hash else "CHANGED"
        )
        proofs.append(
            ClaimProof(
                id=proposal_id,
                status=status,
                hash_status=hash_status,
                before=str(prior.get("text")) if prior else None,
                after=after,
                previous_sha256=previous_hash,
                current_sha256=current_hash,
                changed_by_document=bool(proposal_documents & changed_documents),
                feedback=(
                    str(decision.get("feedback"))
                    if decision and decision.get("feedback")
                    else None
                ),
                citations=[_source(value, reveal_sources) for value in citation_values],
            )
        )

    proposal_ids = {str(item.get("id")) for item in proposals}
    for claim in committed:
        claim_id = str(claim.get("id", ""))
        if claim_id in proposal_ids or not bool(claim.get("preserved")):
            continue
        claim_text = str(claim.get("text", ""))
        claim_hash = str(claim.get("sha256", unchanged.get(claim_id, "")))
        citations = cast(list[dict[str, Any]], claim.get("citations", []))
        proofs.append(
            ClaimProof(
                id=claim_id,
                status="PRESERVED",
                hash_status="UNCHANGED",
                before=claim_text,
                after=claim_text,
                previous_sha256=claim_hash,
                current_sha256=claim_hash,
                changed_by_document=False,
                feedback=None,
                citations=[_source(value, reveal_sources) for value in citations],
            )
        )
    return proofs


def _finding_proofs(state: dict[str, Any], reveal_sources: bool) -> list[FindingProof]:
    decisions = {
        str(item.get("finding_id")): item
        for item in cast(list[dict[str, Any]], state.get("finding_decisions", []))
    }
    result: list[FindingProof] = []
    for finding in cast(list[dict[str, Any]], state.get("findings", [])):
        finding_id = str(finding.get("id", ""))
        decision = decisions.get(finding_id)
        result.append(
            FindingProof(
                id=finding_id,
                code=str(finding.get("code", "UNKNOWN")),
                severity=str(finding.get("severity", "warning")),
                message=str(finding.get("message", "")),
                decision=(bool(decision.get("approved")) if decision is not None else None),
                feedback=(
                    str(decision.get("feedback"))
                    if decision and decision.get("feedback")
                    else None
                ),
                sources=[
                    _source(value, reveal_sources)
                    for value in cast(list[dict[str, Any]], finding.get("sources", []))
                ],
            )
        )
    return result


async def _events(
    session: AsyncSession,
    context: AuthContext,
    run_uuid: object,
    *,
    limit: int,
    offset: int,
    state: dict[str, Any],
) -> tuple[list[ReplayEvent], int]:
    total = int(
        (
            await session.execute(
                text(
                    "SELECT count(*) FROM agent.run_events WHERE tenant_id=:tenant AND run_id=:run"
                ),
                {"tenant": context.tenant_id, "run": run_uuid},
            )
        ).scalar_one()
    )
    rows = (
        await session.execute(
            text(
                """WITH chained AS (
                  SELECT e.*,u.display_name,
                    lag(e.record_hash) OVER (
                      PARTITION BY e.tenant_id,e.run_id ORDER BY e.sequence_id
                    )
                      AS expected_previous
                  FROM agent.run_events e
                  JOIN identity.users u ON u.tenant_id=e.tenant_id AND u.id=e.actor_id
                  WHERE e.tenant_id=:tenant AND e.run_id=:run
                )
                SELECT *,
                  previous_hash IS NOT DISTINCT FROM expected_previous AS link_valid,
                  record_hash=digest(
                    coalesce(encode(previous_hash,'hex'),'') || '|' || event_id::text || '|' ||
                    actor_id::text || '|' || event_type || '|' || payload::text,
                    'sha256'
                  ) AS hash_valid
                FROM chained ORDER BY sequence_id LIMIT :limit OFFSET :offset"""
            ),
            {
                "tenant": context.tenant_id,
                "run": run_uuid,
                "limit": limit,
                "offset": offset,
            },
        )
    ).mappings().all()
    result: list[ReplayEvent] = []
    for row in rows:
        payload = dict(row["payload"])
        if row["event_type"] == "AGENT_ITEMS_REVIEWED" and "decisions" not in payload:
            payload["decisions"] = list(state.get("decisions", []))
            payload["finding_decisions"] = list(state.get("finding_decisions", []))
            payload["decision_provenance"] = "durable_checkpoint_for_legacy_event"
        result.append(
            ReplayEvent(
                sequence=int(row["sequence_id"]),
                event_type=str(row["event_type"]),
                actor=str(row["display_name"]),
                payload=payload,
                created_at=cast(datetime, row["created_at"]),
                previous_hash=(bytes(row["previous_hash"]).hex() if row["previous_hash"] else None),
                record_hash=bytes(row["record_hash"]).hex(),
                hash_valid=bool(row["hash_valid"]),
                link_valid=bool(row["link_valid"]),
            )
        )
    return result, total


async def _latest_export(
    session: AsyncSession,
    context: AuthContext,
    packet_id: str,
    *,
    run_id: str,
) -> ExportProof | None:
    row = (
        await session.execute(
            text(
                """SELECT e.public_id,e.format,e.status,e.filename,e.size_bytes,e.sha256,
                e.verification_manifest,e.completed_at
                FROM packet.document_exports e
                JOIN packet.packets p ON p.id=e.packet_id
                WHERE e.tenant_id=:tenant AND p.public_id=:packet
                  AND e.verification_manifest->>'agent_run_id'=:run
                ORDER BY e.created_at DESC LIMIT 1"""
            ),
            {"tenant": context.tenant_id, "packet": packet_id, "run": run_id},
        )
    ).mappings().one_or_none()
    if row is None:
        return None
    return ExportProof(
        id=str(row["public_id"]),
        format=str(row["format"]),
        status=str(row["status"]),
        filename=str(row["filename"]) if row["filename"] else None,
        size_bytes=int(row["size_bytes"]) if row["size_bytes"] is not None else None,
        sha256=bytes(row["sha256"]).hex() if row["sha256"] else None,
        verification=dict(row["verification_manifest"] or {}),
        completed_at=cast(datetime | None, row["completed_at"]),
    )


async def _audit_chain_valid(
    session: AsyncSession, context: AuthContext, run_uuid: object
) -> tuple[bool, int]:
    row = (
        await session.execute(
            text(
                """WITH chained AS (
                  SELECT e.*,
                    lag(e.record_hash) OVER (
                      PARTITION BY e.tenant_id,e.run_id ORDER BY e.sequence_id
                    )
                      AS expected_previous
                  FROM agent.run_events e
                  WHERE e.tenant_id=:tenant AND e.run_id=:run
                )
                SELECT count(*) AS count,
                  coalesce(bool_and(
                    previous_hash IS NOT DISTINCT FROM expected_previous AND
                    record_hash=digest(
                      coalesce(encode(previous_hash,'hex'),'') || '|' || event_id::text || '|' ||
                      actor_id::text || '|' || event_type || '|' || payload::text,
                      'sha256'
                    )
                  ),false) AS valid
                FROM chained"""
            ),
            {"tenant": context.tenant_id, "run": run_uuid},
        )
    ).mappings().one()
    return bool(row["valid"]), int(row["count"])


async def _active_source_documents(
    session: AsyncSession,
    context: AuthContext,
    packet_uuid: object,
) -> dict[str, DocumentInput]:
    rows = (
        await session.execute(
            text(
                """SELECT a.public_id,av.filename,
                jsonb_agg(jsonb_build_object(
                  'chunk_id',c.public_id,
                  'content',c.content,
                  'source_locator',c.source_locator
                ) ORDER BY c.ordinal) AS chunks
                FROM ingestion.artifacts a
                JOIN ingestion.artifact_versions av
                  ON av.artifact_id=a.id AND av.version_number=a.version
                JOIN ingestion.evidence_chunks c ON c.artifact_version_id=av.id
                WHERE a.tenant_id=:tenant AND a.packet_id=:packet
                  AND a.retired_at IS NULL AND av.processing_status='READY'
                GROUP BY a.public_id,av.filename"""
            ),
            {"tenant": context.tenant_id, "packet": packet_uuid},
        )
    ).mappings().all()
    documents: dict[str, DocumentInput] = {}
    for row in rows:
        segments = tuple(SourceSegment.model_validate(item) for item in row["chunks"])
        document_id = "doc_" + str(row["public_id"]).removeprefix("art_")
        documents[document_id] = DocumentInput(
            id=document_id,
            filename=str(row["filename"]),
            content="\n".join(segment.content for segment in segments),
            source_segments=segments,
        )
    return documents


def _citations_match_sources(
    claims: list[dict[str, Any]],
    documents: dict[str, DocumentInput],
) -> bool:
    if not claims:
        return False
    for claim in claims:
        citations = cast(list[dict[str, Any]], claim.get("citations", []))
        if not citations:
            return False
        for citation in citations:
            document_id = str(citation.get("document_id", ""))
            document = documents.get(document_id)
            if document is None:
                return False
            expected = {
                item["evidence_id"]: item for item in source_records(document)
            }.get(str(citation.get("evidence_id", "")))
            if expected is None or any(
                citation.get(key) != expected.get(key)
                for key in (
                    "document_id",
                    "filename",
                    "chunk_id",
                    "line",
                    "source_locator",
                    "quote",
                    "evidence_id",
                )
            ):
                return False
    return True


@router.get("", response_model=RunPage)
async def list_agent_runs(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:read")],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> RunPage:
    rows = (
        await session.execute(
            text(
                """SELECT r.*,previous.public_id AS previous_public_id
                FROM agent.runs r
                JOIN packet.packets p ON p.id=r.packet_id
                LEFT JOIN agent.runs previous ON previous.id=r.previous_run_id
                WHERE r.tenant_id=:tenant AND p.public_id=:packet
                ORDER BY r.created_at DESC LIMIT :limit"""
            ),
            {"tenant": context.tenant_id, "packet": packet_id, "limit": limit},
        )
    ).mappings().all()
    total = int(
        (
            await session.execute(
                text(
                    """SELECT count(*) FROM agent.runs r JOIN packet.packets p ON p.id=r.packet_id
                    WHERE r.tenant_id=:tenant AND p.public_id=:packet"""
                ),
                {"tenant": context.tenant_id, "packet": packet_id},
            )
        ).scalar_one()
    )
    return RunPage(
        packet_id=packet_id,
        items=[_run_summary(dict(row)) for row in rows],
        total=total,
    )


@router.get("/{run_id}/proof", response_model=ProofResponse)
async def get_run_proof(
    packet_id: str,
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:read")],
    settings: Annotated[Settings, Depends(get_settings)],
    claim_limit: Annotated[int, Query(ge=1, le=100)] = 50,
    claim_offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
    event_limit: Annotated[int, Query(ge=1, le=100)] = 50,
    event_offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> ProofResponse:
    row = await _proof_run_row(session, context, packet_id, run_id)
    state = cast(
        dict[str, Any],
        await anyio.to_thread.run_sync(_read_workflow, _postgres_url(settings), run_id),
    )
    reveal_sources = "artifacts:read" in context.scopes
    all_claims = build_claim_proofs(state, reveal_sources=reveal_sources)
    events, event_total = await _events(
        session,
        context,
        row["id"],
        limit=event_limit,
        offset=event_offset,
        state=state,
    )
    return ProofResponse(
        packet_id=packet_id,
        run=_run_summary(row),
        source_content_redacted=not reveal_sources,
        planning_reason=str(state.get("planning_reason", "")),
        execution_plan=[str(value) for value in state.get("execution_plan", [])],
        stage_trace=cast(list[dict[str, Any]], state.get("stage_trace", [])),
        change_manifest=cast(dict[str, Any], state.get("change_manifest", {})),
        claims=all_claims[claim_offset : claim_offset + claim_limit],
        claim_total=len(all_claims),
        findings=_finding_proofs(state, reveal_sources),
        events=events,
        event_total=event_total,
        latest_export=await _latest_export(session, context, packet_id, run_id=run_id),
    )


@router.get("/{run_id}/proof/verify", response_model=ProofVerificationResponse)
async def verify_run_proof(
    packet_id: str,
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:read")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ProofVerificationResponse:
    row = await _proof_run_row(session, context, packet_id, run_id)
    state = cast(
        dict[str, Any],
        await anyio.to_thread.run_sync(_read_workflow, _postgres_url(settings), run_id),
    )
    committed = cast(list[dict[str, Any]], state.get("committed_claims", []))
    claim_ids = [str(claim.get("id", "")) for claim in committed]
    canonical = json.dumps(committed, sort_keys=True, separators=(",", ":"))
    expected_result_hash = hashlib.sha256(canonical.encode()).hexdigest()
    claim_hashes_valid = (
        bool(committed)
        and len(claim_ids) == len(set(claim_ids))
        and all(
            bool(claim_id)
            and str(claim.get("sha256"))
            == hashlib.sha256(str(claim.get("text", "")).encode()).hexdigest()
            for claim_id, claim in zip(claim_ids, committed, strict=True)
        )
        and str(state.get("result_hash", "")) == expected_result_hash
    )
    source_documents = await _active_source_documents(
        session, context, row["packet_id"]
    )
    citations_valid = _citations_match_sources(committed, source_documents)
    unchanged = cast(dict[str, str], state.get("unchanged_claim_hashes", {}))
    current_hashes = {str(item.get("id")): str(item.get("sha256")) for item in committed}
    previous_hashes: dict[str, str] = {}
    previous_public = row.get("previous_public_id")
    if previous_public:
        prior = cast(
            dict[str, Any],
            await anyio.to_thread.run_sync(
                _read_workflow, _postgres_url(settings), str(previous_public)
            ),
        )
        previous_hashes = {
            str(item.get("id")): str(item.get("sha256"))
            for item in cast(list[dict[str, Any]], prior.get("committed_claims", []))
        }
    unchanged_valid = all(
        current_hashes.get(claim_id) == digest and previous_hashes.get(claim_id) == digest
        for claim_id, digest in unchanged.items()
    )
    audit_valid, event_count = await _audit_chain_valid(session, context, row["id"])
    export = await _latest_export(session, context, packet_id, run_id=run_id)
    export_verified = bool(
        export
        and export.status == "VERIFIED"
        and export.sha256
        and export.verification.get("verified") is True
    )
    checks = [
        VerificationCheck(
            key="claim_hashes",
            label="Claim content hashes",
            status="PASS" if claim_hashes_valid else "NOT_RUN" if not committed else "FAIL",
            detail=(
                f"Recomputed {len(committed)} committed claim hash(es)."
                if committed
                else "The run has not committed reviewed claims yet."
            ),
        ),
        VerificationCheck(
            key="unchanged_claims",
            label="Unchanged claim proof",
            status=(
                "PASS"
                if unchanged and unchanged_valid
                else "FAIL"
                if unchanged
                else "NOT_APPLICABLE"
            ),
            detail=(
                f"Matched {len(unchanged)} claim hash(es) across the previous and current run."
                if unchanged
                else "This run does not preserve claims from an earlier run."
            ),
        ),
        VerificationCheck(
            key="citations",
            label="Citation grounding",
            status="PASS" if citations_valid else "NOT_RUN" if not committed else "FAIL",
            detail=(
                f"Re-resolved {len(committed)} committed claim(s) against active source text."
                if committed
                else "The run has not committed claims to verify against active sources."
            ),
        ),
        VerificationCheck(
            key="audit_chain",
            label="Tamper-evident decision history",
            status="PASS" if audit_valid and event_count > 0 else "FAIL",
            detail=f"Validated {event_count} immutable run event(s).",
        ),
        VerificationCheck(
            key="export",
            label="Exported document reparse",
            status="PASS" if export_verified else "NOT_RUN" if export is None else "FAIL",
            detail=(
                "The latest export manifest confirms claims, citations and source quotes survived."
                if export_verified
                else "No verified export is cryptographically linked to this agent run yet."
                if export is None
                else "The latest export does not have a complete verification manifest."
            ),
        ),
    ]
    statuses = {check.status for check in checks}
    overall: Literal["VERIFIED", "PARTIAL", "FAILED"] = (
        "FAILED" if "FAIL" in statuses else "PARTIAL" if "NOT_RUN" in statuses else "VERIFIED"
    )
    return ProofVerificationResponse(
        packet_id=packet_id,
        run_id=run_id,
        status=overall,
        verified_at=datetime.now(UTC),
        checks=checks,
        result_hash=str(state.get("result_hash", "")),
    )
