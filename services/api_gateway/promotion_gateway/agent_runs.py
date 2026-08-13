import json
from typing import Annotated, Any, Literal, cast
from uuid import UUID, uuid4

import anyio
from agent_orchestrator.state import CommittedClaim
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from agent_orchestrator import DocumentInput, RulePack, postgres_workflow
from promotion_gateway.auth import AuthContext, require_scopes
from promotion_gateway.config import Settings, get_settings
from promotion_gateway.database import get_session
from promotion_gateway.errors import ApiError
from promotion_gateway.ids import new_public_id

router = APIRouter(prefix="/packets/{packet_id}/agent", tags=["Agent workflow"])


class StartAgentRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_pack: RulePack
    changed_document_ids: list[str] = Field(default_factory=list, max_length=100)
    previous_run_id: str | None = Field(
        default=None, pattern=r"^run_[A-Za-z0-9_-]{6,64}$"
    )
    failure_budget: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def require_incremental_scope(self) -> "StartAgentRunRequest":
        if self.previous_run_id is not None and not self.changed_document_ids:
            raise ValueError("Incremental runs require at least one changed document ID")
        return self

    @field_validator("failure_budget")
    @classmethod
    def validate_failure_budget(cls, value: dict[str, int]) -> dict[str, int]:
        allowed = {"inventory", "extract", "rules", "conflicts", "draft"}
        if set(value) - allowed or any(attempts < 0 or attempts > 3 for attempts in value.values()):
            raise ValueError("Failure budget contains an invalid stage or retry count")
        return value


class BranchDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["retry", "skip", "escalate"]


class ProposalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_id: str = Field(min_length=1, max_length=100)
    approved: bool
    feedback: str | None = Field(default=None, max_length=2_000)


class AgentReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acknowledged_findings: bool
    decisions: list[ProposalDecisionRequest]


class AgentRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    packet_id: str
    status: str
    interrupt: dict[str, object] | None
    findings: list[dict[str, object]]
    proposals: list[dict[str, object]]
    committed_claims: list[dict[str, object]]
    zero_findings: bool
    result_hash: str
    stage_trace: list[dict[str, object]]
    stage_timings_ms: dict[str, float]
    estimated_cost_usd: float
    unchanged_claim_hashes: dict[str, str]


class AgentRunHistoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    events: list[dict[str, object]]


def _postgres_url(settings: Settings) -> str:
    return settings.database_url.get_secret_value().replace(
        "postgresql+psycopg://", "postgresql://", 1
    )


def _interrupt_value(result: dict[str, object]) -> dict[str, object] | None:
    interrupts = result.get("__interrupt__")
    if not isinstance(interrupts, list) or not interrupts:
        return None
    value = getattr(interrupts[0], "value", None)
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def _external_status(result: dict[str, object]) -> str:
    interrupt_value = _interrupt_value(result)
    if interrupt_value is not None:
        return (
            "BRANCH_REQUIRED"
            if interrupt_value.get("kind") == "stage_branch"
            else "AWAITING_REVIEW"
        )
    return str(result.get("status", "FAILED"))


def _response(packet_id: str, run_id: str, result: dict[str, object]) -> AgentRunResponse:
    cost = result.get("estimated_cost_usd", 0.0)
    return AgentRunResponse(
        id=run_id,
        packet_id=packet_id,
        status=_external_status(result),
        interrupt=_interrupt_value(result),
        findings=cast(list[dict[str, object]], result.get("findings", [])),
        proposals=cast(list[dict[str, object]], result.get("proposals", [])),
        committed_claims=cast(
            list[dict[str, object]], result.get("committed_claims", [])
        ),
        zero_findings=bool(result.get("zero_findings", False)),
        result_hash=str(result.get("result_hash", "")),
        stage_trace=cast(list[dict[str, object]], result.get("stage_trace", [])),
        stage_timings_ms=cast(dict[str, float], result.get("stage_timings_ms", {})),
        estimated_cost_usd=float(cost) if isinstance(cost, (int, float)) else 0.0,
        unchanged_claim_hashes=cast(
            dict[str, str], result.get("unchanged_claim_hashes", {})
        ),
    )


async def _packet_documents(
    session: AsyncSession,
    context: AuthContext,
    packet_id: str,
) -> tuple[UUID, int, list[DocumentInput]]:
    packet = (
        await session.execute(
            text(
                """SELECT id,version FROM packet.packets
                WHERE tenant_id=:tenant AND public_id=:packet"""
            ),
            {"tenant": context.tenant_id, "packet": packet_id},
        )
    ).mappings().one_or_none()
    if packet is None:
        raise ApiError(
            status_code=404,
            code="PACKET_NOT_FOUND",
            message="The packet was not found or is not visible to this actor.",
        )
    rows = (
        await session.execute(
            text(
                """SELECT av.public_id,av.filename,
                string_agg(c.content, E'\n' ORDER BY c.ordinal) AS content
                FROM ingestion.artifact_versions av
                JOIN ingestion.evidence_chunks c ON c.artifact_version_id=av.id
                WHERE av.tenant_id=:tenant AND av.packet_id=:packet_uuid
                  AND av.processing_status='READY'
                GROUP BY av.public_id,av.filename ORDER BY av.public_id"""
            ),
            {"tenant": context.tenant_id, "packet_uuid": packet["id"]},
        )
    ).mappings().all()
    if not rows:
        raise ApiError(
            status_code=409,
            code="AGENT_EVIDENCE_REQUIRED",
            message="At least one processed evidence document is required.",
            suggested_action="upload_and_wait_for_processing",
        )
    documents = [
        DocumentInput(
            id="doc_" + str(row["public_id"])[3:],
            filename=str(row["filename"]),
            content=str(row["content"]),
        )
        for row in rows
    ]
    return UUID(str(packet["id"])), int(packet["version"]), documents


def _start_workflow(
    connection_string: str,
    run_id: str,
    documents: list[DocumentInput],
    request: StartAgentRunRequest,
    preserved_claims: list[CommittedClaim],
) -> dict[str, object]:
    with postgres_workflow(connection_string) as workflow:
        return workflow.start(
            run_id=run_id,
            documents=documents,
            rule_pack=request.rule_pack,
            failure_budget=request.failure_budget,
            changed_document_ids=request.changed_document_ids,
            preserved_claims=preserved_claims,
        )


def _resume_workflow(
    connection_string: str, run_id: str, decision: object
) -> dict[str, object]:
    with postgres_workflow(connection_string) as workflow:
        return workflow.resume(run_id=run_id, decision=decision)


def _read_workflow(connection_string: str, run_id: str) -> dict[str, object]:
    with postgres_workflow(connection_string) as workflow:
        return workflow.state(run_id)


async def _run_row(
    session: AsyncSession, context: AuthContext, packet_id: str, run_id: str
) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                """SELECT r.*,p.public_id AS packet_public_id
                FROM agent.runs r JOIN packet.packets p ON p.id=r.packet_id
                WHERE r.tenant_id=:tenant AND p.public_id=:packet AND r.public_id=:run"""
            ),
            {"tenant": context.tenant_id, "packet": packet_id, "run": run_id},
        )
    ).mappings().one_or_none()
    if row is None:
        raise ApiError(
            status_code=404,
            code="AGENT_RUN_NOT_FOUND",
            message="The agent run was not found or is not visible to this actor.",
        )
    return dict(row)


async def _persist_result(
    session: AsyncSession,
    *,
    context: AuthContext,
    row: dict[str, Any],
    result: dict[str, object],
    event_type: str,
) -> None:
    status = _external_status(result)
    metrics = {
        "stage_timings_ms": result.get("stage_timings_ms", {}),
        "estimated_cost_usd": result.get("estimated_cost_usd", 0.0),
    }
    await session.execute(
        text(
            """UPDATE agent.runs SET status=:status,result_hash=:result_hash,
            metrics=CAST(:metrics AS jsonb),updated_at=clock_timestamp(),
            completed_at=CASE WHEN :status IN ('COMPLETE','ESCALATED','FAILED')
              THEN clock_timestamp() ELSE NULL END WHERE id=:id"""
        ),
        {
            "id": row["id"],
            "status": status,
            "result_hash": str(result.get("result_hash", "")),
            "metrics": json.dumps(metrics),
        },
    )
    await session.execute(
        text(
            """INSERT INTO agent.run_events
            (event_id,tenant_id,packet_id,run_id,actor_id,event_type,payload)
            VALUES (:event,:tenant,:packet,:run,:actor,:type,CAST(:payload AS jsonb))"""
        ),
        {
            "event": uuid4(),
            "tenant": context.tenant_id,
            "packet": row["packet_id"],
            "run": row["id"],
            "actor": context.actor_id,
            "type": event_type,
            "payload": json.dumps(
                {
                    "status": status,
                    "interrupt": _interrupt_value(result),
                    "result_hash": str(result.get("result_hash", "")),
                }
            ),
        },
    )


@router.post("/runs", response_model=AgentRunResponse, status_code=202)
async def start_agent_run(
    packet_id: str,
    body: StartAgentRunRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:write")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AgentRunResponse:
    packet_uuid, packet_version, documents = await _packet_documents(
        session, context, packet_id
    )
    document_ids = {document.id for document in documents}
    if body.changed_document_ids and not set(body.changed_document_ids).issubset(document_ids):
        raise ApiError(
            status_code=400,
            code="AGENT_CHANGED_DOCUMENT_INVALID",
            message="Changed document IDs must belong to the current packet.",
        )
    preserved: list[CommittedClaim] = []
    previous_internal: UUID | None = None
    if body.previous_run_id is not None:
        previous = await _run_row(session, context, packet_id, body.previous_run_id)
        previous_internal = UUID(str(previous["id"]))
        prior_state = await anyio.to_thread.run_sync(
            _read_workflow, _postgres_url(settings), body.previous_run_id
        )
        for claim in cast(list[CommittedClaim], prior_state.get("committed_claims", [])):
            sources = {citation["document_id"] for citation in claim["citations"]}
            if sources.isdisjoint(body.changed_document_ids):
                copy = dict(claim)
                copy["preserved"] = True
                preserved.append(cast(CommittedClaim, copy))
        if body.changed_document_ids:
            documents = [
                document
                for document in documents
                if document.id in body.changed_document_ids
            ]

    run_id = new_public_id("run")
    run_uuid = uuid4()
    await session.rollback()
    async with session.begin():
        await session.execute(
            text(
                """INSERT INTO agent.runs
                (id,public_id,tenant_id,packet_id,checkpoint_thread_id,
                 source_packet_version,status,rule_pack,changed_document_ids,
                 previous_run_id,created_by)
                VALUES (:id,:public,:tenant,:packet,:thread,:version,'STARTING',
                 CAST(:rules AS jsonb),CAST(:changed AS jsonb),:previous,:actor)"""
            ),
            {
                "id": run_uuid,
                "public": run_id,
                "tenant": context.tenant_id,
                "packet": packet_uuid,
                "thread": run_id,
                "version": packet_version,
                "rules": body.rule_pack.model_dump_json(),
                "changed": json.dumps(body.changed_document_ids),
                "previous": previous_internal,
                "actor": context.actor_id,
            },
        )
    result = await anyio.to_thread.run_sync(
        _start_workflow,
        _postgres_url(settings),
        run_id,
        documents,
        body,
        preserved,
    )
    row = await _run_row(session, context, packet_id, run_id)
    await session.rollback()
    async with session.begin():
        await _persist_result(
            session,
            context=context,
            row=row,
            result=result,
            event_type="AGENT_RUN_STARTED",
        )
    return _response(packet_id, run_id, result)


@router.get("/runs/{run_id}", response_model=AgentRunResponse)
async def get_agent_run(
    packet_id: str,
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:read")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AgentRunResponse:
    await _run_row(session, context, packet_id, run_id)
    result = await anyio.to_thread.run_sync(
        _read_workflow, _postgres_url(settings), run_id
    )
    return _response(packet_id, run_id, result)


@router.post("/runs/{run_id}/branches", response_model=AgentRunResponse)
async def decide_agent_branch(
    packet_id: str,
    run_id: str,
    body: BranchDecisionRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:decide")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AgentRunResponse:
    row = await _run_row(session, context, packet_id, run_id)
    if row["status"] != "BRANCH_REQUIRED":
        raise ApiError(
            status_code=409,
            code="AGENT_BRANCH_NOT_PENDING",
            message="This agent run is not awaiting a branch decision.",
        )
    result = await anyio.to_thread.run_sync(
        _resume_workflow, _postgres_url(settings), run_id, body.decision
    )
    await session.rollback()
    async with session.begin():
        await _persist_result(
            session,
            context=context,
            row=row,
            result=result,
            event_type="AGENT_BRANCH_DECIDED",
        )
    return _response(packet_id, run_id, result)


@router.post("/runs/{run_id}/reviews", response_model=AgentRunResponse)
async def review_agent_run(
    packet_id: str,
    run_id: str,
    body: AgentReviewRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:decide")],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AgentRunResponse:
    row = await _run_row(session, context, packet_id, run_id)
    if row["status"] != "AWAITING_REVIEW":
        raise ApiError(
            status_code=409,
            code="AGENT_REVIEW_NOT_PENDING",
            message="This agent run is not awaiting item review.",
        )
    result = await anyio.to_thread.run_sync(
        _resume_workflow,
        _postgres_url(settings),
        run_id,
        body.model_dump(mode="json"),
    )
    await session.rollback()
    async with session.begin():
        await _persist_result(
            session,
            context=context,
            row=row,
            result=result,
            event_type="AGENT_ITEMS_REVIEWED",
        )
    return _response(packet_id, run_id, result)


@router.get("/runs/{run_id}/history", response_model=AgentRunHistoryResponse)
async def get_agent_run_history(
    packet_id: str,
    run_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:read")],
) -> AgentRunHistoryResponse:
    row = await _run_row(session, context, packet_id, run_id)
    events = (
        await session.execute(
            text(
                """SELECT sequence_id,event_type,payload,created_at
                FROM agent.run_events WHERE tenant_id=:tenant AND run_id=:run
                ORDER BY sequence_id"""
            ),
            {"tenant": context.tenant_id, "run": row["id"]},
        )
    ).mappings().all()
    return AgentRunHistoryResponse(
        run_id=run_id,
        events=[
            {
                "sequence": int(event["sequence_id"]),
                "event_type": str(event["event_type"]),
                "payload": dict(event["payload"]),
                "created_at": event["created_at"].isoformat(),
            }
            for event in events
        ],
    )
