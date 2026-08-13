import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, cast
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from promotion_gateway.auth import AuthContext, require_scopes
from promotion_gateway.database import get_session
from promotion_gateway.errors import ApiError
from promotion_gateway.idempotency import IdempotencyRepository, request_digest
from promotion_gateway.ids import new_public_id

router = APIRouter(prefix="/packets/{packet_id}", tags=["Criteria review"])


class CoverageStatus(StrEnum):
    COVERED = "COVERED"
    WEAK = "WEAK"
    MISSING = "MISSING"
    CONFLICTING = "CONFLICTING"


class MappingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    chunk_id: str
    artifact_id: str
    filename: str
    score: float = Field(ge=0, le=1)
    stance: Literal["SUPPORTING", "CONFLICTING"]
    rationale: str
    status: str
    excerpt: str
    source_locator: dict[str, Any]
    review_id: str | None
    review_status: str | None
    review_version: int | None


class CriterionCoverageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    key: str
    title: str
    description: str
    minimum_approved_evidence: int
    status: CoverageStatus
    approved_count: int
    proposed_count: int
    conflicting_count: int
    mappings: list[MappingResponse]


class CoverageSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    covered: int = 0
    weak: int = 0
    missing: int = 0
    conflicting: int = 0


class PacketCoverageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    summary: CoverageSummaryResponse
    criteria: list[CriterionCoverageResponse]


class ReviewItemResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    item_type: Literal["EVIDENCE_MAPPING", "CLAIM"]
    status: str
    version: int
    criterion_id: str
    criterion_title: str
    content: str
    source_locator: dict[str, Any]
    score: float | None = Field(default=None, ge=0, le=1)
    stance: str | None = None
    created_at: datetime


class ReviewQueueResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    items: list[ReviewItemResponse]


class CitationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    quote: str
    source_locator: dict[str, Any]


class ClaimResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    criterion_id: str
    criterion_title: str
    content: str
    status: str
    version: int
    review_id: str
    review_status: str
    review_version: int
    citations: list[CitationResponse]


class ClaimPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    items: list[ClaimResponse]


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVE", "REJECT"]
    reason: str | None = Field(default=None, min_length=3, max_length=1000)

    @model_validator(mode="after")
    def rejection_requires_reason(self) -> "DecisionRequest":
        if self.decision == "REJECT" and not self.reason:
            raise ValueError("A rejection reason is required")
        return self


class DecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_id: str
    review_id: str
    item_type: str
    status: str
    version: int
    generated_claim_id: str | None = None
    packet_status: str


async def _packet_internal_id(
    session: AsyncSession,
    tenant_id: UUID,
    packet_id: str,
) -> UUID:
    value = (
        await session.execute(
            text(
                """
                SELECT id FROM packet.packets
                WHERE tenant_id=:tenant_id AND public_id=:packet_id
                  AND archived_at IS NULL
                """
            ),
            {"tenant_id": tenant_id, "packet_id": packet_id},
        )
    ).scalar_one_or_none()
    if value is None:
        raise ApiError(
            status_code=404,
            code="PACKET_NOT_FOUND",
            message="The packet was not found or is not visible to this actor.",
        )
    return cast(UUID, value)


def _mapping_from_row(row: Mapping[str, Any] | RowMapping) -> MappingResponse:
    return MappingResponse(
        id=str(row["mapping_public_id"]),
        chunk_id=str(row["chunk_public_id"]),
        artifact_id=str(row["artifact_public_id"]),
        filename=str(row["filename"]),
        score=float(row["score"]),
        stance=cast(Literal["SUPPORTING", "CONFLICTING"], str(row["stance"])),
        rationale=str(row["rationale"]),
        status=str(row["mapping_status"]),
        excerpt=str(row["content"])[:500],
        source_locator=dict(row["source_locator"]),
        review_id=(str(row["review_public_id"]) if row["review_public_id"] else None),
        review_status=(str(row["review_status"]) if row["review_status"] else None),
        review_version=(int(row["review_version"]) if row["review_version"] else None),
    )


@router.get("/coverage", response_model=PacketCoverageResponse, operation_id="getPacketCoverage")
async def get_packet_coverage(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:read")],
) -> PacketCoverageResponse:
    internal_packet_id = await _packet_internal_id(session, context.tenant_id, packet_id)
    criterion_rows = (
        await session.execute(
            text(
                """
                SELECT c.id, c.public_id, c.criterion_key, c.title, c.description,
                       c.minimum_approved_evidence
                FROM catalog.rubric_criteria c
                JOIN packet.packets p ON p.rubric_version_id=c.rubric_version_id
                    AND p.tenant_id=c.tenant_id
                WHERE p.id=:packet_id AND p.tenant_id=:tenant_id
                ORDER BY c.sort_order
                """
            ),
            {"packet_id": internal_packet_id, "tenant_id": context.tenant_id},
        )
    ).mappings().all()
    mapping_rows = (
        await session.execute(
            text(
                """
                SELECT m.criterion_id, m.public_id AS mapping_public_id,
                       c.public_id AS chunk_public_id, a.public_id AS artifact_public_id,
                       v.filename, m.score, m.stance, m.rationale,
                       m.status AS mapping_status, c.content, c.source_locator,
                       ri.public_id AS review_public_id, ri.status AS review_status,
                       ri.version AS review_version
                FROM ingestion.criterion_evidence_mappings m
                JOIN ingestion.evidence_chunks c ON c.id=m.chunk_id
                JOIN ingestion.artifact_versions v ON v.id=c.artifact_version_id
                JOIN ingestion.artifacts a ON a.id=v.artifact_id
                LEFT JOIN review.review_items ri ON ri.mapping_id=m.id
                WHERE m.tenant_id=:tenant_id AND m.packet_id=:packet_id
                  AND m.status <> 'SUPERSEDED'
                ORDER BY m.criterion_id, m.score DESC, m.public_id
                """
            ),
            {"tenant_id": context.tenant_id, "packet_id": internal_packet_id},
        )
    ).mappings().all()
    grouped: dict[UUID, list[MappingResponse]] = defaultdict(list)
    for row in mapping_rows:
        grouped[row["criterion_id"]].append(_mapping_from_row(row))

    criteria: list[CriterionCoverageResponse] = []
    summary = CoverageSummaryResponse()
    for row in criterion_rows:
        mappings = grouped[row["id"]]
        approved = sum(
            item.status == "APPROVED" and item.stance == "SUPPORTING" for item in mappings
        )
        proposed = sum(item.status == "PROPOSED" for item in mappings)
        conflicts = sum(
            item.stance == "CONFLICTING" and item.status in {"PROPOSED", "APPROVED"}
            for item in mappings
        )
        minimum = int(row["minimum_approved_evidence"])
        if conflicts:
            status = CoverageStatus.CONFLICTING
            summary.conflicting += 1
        elif approved >= minimum:
            status = CoverageStatus.COVERED
            summary.covered += 1
        elif any(item.status in {"PROPOSED", "APPROVED"} for item in mappings):
            status = CoverageStatus.WEAK
            summary.weak += 1
        else:
            status = CoverageStatus.MISSING
            summary.missing += 1
        criteria.append(
            CriterionCoverageResponse(
                id=str(row["public_id"]),
                key=str(row["criterion_key"]),
                title=str(row["title"]),
                description=str(row["description"]),
                minimum_approved_evidence=minimum,
                status=status,
                approved_count=approved,
                proposed_count=proposed,
                conflicting_count=conflicts,
                mappings=mappings,
            )
        )
    return PacketCoverageResponse(packet_id=packet_id, summary=summary, criteria=criteria)


@router.get("/reviews", response_model=ReviewQueueResponse, operation_id="listPacketReviews")
async def list_packet_reviews(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:read")],
) -> ReviewQueueResponse:
    internal_packet_id = await _packet_internal_id(session, context.tenant_id, packet_id)
    rows = (
        await session.execute(
            text(
                """
                SELECT ri.public_id, ri.item_type, ri.status, ri.version, ri.created_at,
                       crit.public_id AS criterion_public_id, crit.title AS criterion_title,
                       CASE WHEN ri.item_type='EVIDENCE_MAPPING'
                            THEN mapping_chunk.content ELSE cl.content END AS content,
                       CASE WHEN ri.item_type='EVIDENCE_MAPPING'
                            THEN mapping_chunk.source_locator
                            ELSE citation.source_locator END AS source_locator,
                       m.score, m.stance
                FROM review.review_items ri
                LEFT JOIN ingestion.criterion_evidence_mappings m ON m.id=ri.mapping_id
                LEFT JOIN ingestion.evidence_chunks mapping_chunk ON mapping_chunk.id=m.chunk_id
                LEFT JOIN packet.claims cl ON cl.id=ri.claim_id
                LEFT JOIN packet.claim_citations citation ON citation.claim_id=cl.id
                JOIN catalog.rubric_criteria crit
                  ON crit.id=COALESCE(m.criterion_id, cl.criterion_id)
                WHERE ri.tenant_id=:tenant_id AND ri.packet_id=:packet_id
                  AND ri.status <> 'SUPERSEDED'
                ORDER BY CASE WHEN ri.status='PENDING' THEN 0 ELSE 1 END,
                         ri.created_at, ri.public_id
                """
            ),
            {"tenant_id": context.tenant_id, "packet_id": internal_packet_id},
        )
    ).mappings().all()
    return ReviewQueueResponse(
        packet_id=packet_id,
        items=[
            ReviewItemResponse(
                id=str(row["public_id"]),
                item_type=cast(
                    Literal["EVIDENCE_MAPPING", "CLAIM"], str(row["item_type"])
                ),
                status=str(row["status"]),
                version=int(row["version"]),
                criterion_id=str(row["criterion_public_id"]),
                criterion_title=str(row["criterion_title"]),
                content=str(row["content"]),
                source_locator=dict(row["source_locator"]),
                score=(float(row["score"]) if row["score"] is not None else None),
                stance=(str(row["stance"]) if row["stance"] else None),
                created_at=row["created_at"],
            )
            for row in rows
        ],
    )


@router.get("/claims", response_model=ClaimPage, operation_id="listPacketClaims")
async def list_packet_claims(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:read")],
) -> ClaimPage:
    internal_packet_id = await _packet_internal_id(session, context.tenant_id, packet_id)
    rows = (
        await session.execute(
            text(
                """
                SELECT cl.public_id, crit.public_id AS criterion_public_id,
                       crit.title AS criterion_title, cl.content, cl.status, cl.version,
                       ri.public_id AS review_public_id, ri.status AS review_status,
                       ri.version AS review_version, chunk.public_id AS chunk_public_id,
                       cc.quote, cc.source_locator
                FROM packet.claims cl
                JOIN catalog.rubric_criteria crit ON crit.id=cl.criterion_id
                JOIN review.review_items ri ON ri.claim_id=cl.id
                JOIN packet.claim_citations cc ON cc.claim_id=cl.id
                JOIN ingestion.evidence_chunks chunk ON chunk.id=cc.chunk_id
                WHERE cl.tenant_id=:tenant_id AND cl.packet_id=:packet_id
                  AND cl.status <> 'SUPERSEDED'
                ORDER BY cl.created_at, cl.public_id
                """
            ),
            {"tenant_id": context.tenant_id, "packet_id": internal_packet_id},
        )
    ).mappings().all()
    return ClaimPage(
        packet_id=packet_id,
        items=[
            ClaimResponse(
                id=str(row["public_id"]),
                criterion_id=str(row["criterion_public_id"]),
                criterion_title=str(row["criterion_title"]),
                content=str(row["content"]),
                status=str(row["status"]),
                version=int(row["version"]),
                review_id=str(row["review_public_id"]),
                review_status=str(row["review_status"]),
                review_version=int(row["review_version"]),
                citations=[
                    CitationResponse(
                        chunk_id=str(row["chunk_public_id"]),
                        quote=str(row["quote"]),
                        source_locator=dict(row["source_locator"]),
                    )
                ],
            )
            for row in rows
        ],
    )


def _parse_if_match(value: str) -> int:
    normalized = value.strip()
    if normalized.startswith("W/"):
        normalized = normalized[2:].strip()
    normalized = normalized.strip('"')
    try:
        version = int(normalized)
    except ValueError as exc:
        raise ApiError(
            status_code=400,
            code="INVALID_IF_MATCH",
            message="If-Match must contain the current integer review version.",
        ) from exc
    if version < 1:
        raise ApiError(
            status_code=400,
            code="INVALID_IF_MATCH",
            message="If-Match must contain the current integer review version.",
        )
    return version


class ReviewDecisionService:
    def __init__(self) -> None:
        self._idempotency = IdempotencyRepository()

    async def decide(
        self,
        session: AsyncSession,
        *,
        context: AuthContext,
        packet_id: str,
        review_id: str,
        request: DecisionRequest,
        expected_version: int,
        idempotency_key: str,
        request_id: str,
    ) -> DecisionResponse:
        digest = request_digest(
            {
                "packet_id": packet_id,
                "review_id": review_id,
                "decision": request.decision,
                "reason": request.reason,
                "expected_version": expected_version,
            }
        )
        operation = f"decide_review:{review_id}"
        reservation = await self._idempotency.reserve(
            session,
            tenant_id=context.tenant_id,
            actor_id=context.actor_id,
            operation=operation,
            key=idempotency_key,
            digest=digest,
        )
        if not reservation.acquired:
            return DecisionResponse.model_validate(reservation.response_body)
        try:
            async with session.begin():
                row = (
                    await session.execute(
                        text(
                            """
                            SELECT ri.id, ri.public_id, ri.item_type, ri.status, ri.version,
                                   ri.mapping_id, ri.claim_id,
                                   m.public_id AS mapping_public_id,
                                   m.status AS mapping_status,
                                   m.criterion_id AS mapping_criterion_id,
                                   m.chunk_id AS mapping_chunk_id,
                                   chunk.content AS mapping_content,
                                   chunk.source_locator AS mapping_locator,
                                   crit.title AS criterion_title,
                                   cl.public_id AS claim_public_id
                            FROM review.review_items ri
                            LEFT JOIN ingestion.criterion_evidence_mappings m
                              ON m.id=ri.mapping_id
                            LEFT JOIN ingestion.evidence_chunks chunk ON chunk.id=m.chunk_id
                            LEFT JOIN packet.claims cl ON cl.id=ri.claim_id
                            LEFT JOIN catalog.rubric_criteria crit
                              ON crit.id=COALESCE(m.criterion_id, cl.criterion_id)
                            JOIN packet.packets p ON p.id=ri.packet_id
                            WHERE ri.tenant_id=:tenant_id AND p.public_id=:packet_id
                              AND ri.public_id=:review_id
                            FOR UPDATE OF ri
                            """
                        ),
                        {
                            "tenant_id": context.tenant_id,
                            "packet_id": packet_id,
                            "review_id": review_id,
                        },
                    )
                ).mappings().one_or_none()
                if row is None:
                    raise ApiError(
                        status_code=404,
                        code="REVIEW_NOT_FOUND",
                        message="The review item was not found or is not visible to this actor.",
                    )
                current_version = int(row["version"])
                if current_version != expected_version:
                    raise ApiError(
                        status_code=412,
                        code="REVIEW_VERSION_CONFLICT",
                        message="The review item changed before this decision was applied.",
                        details={"current_version": current_version},
                    )
                if row["status"] != "PENDING":
                    raise ApiError(
                        status_code=409,
                        code="REVIEW_ALREADY_DECIDED",
                        message="The review item already has a terminal decision.",
                    )

                decision_id = uuid4()
                decision_public_id = new_public_id("dec")
                target_status = "APPROVED" if request.decision == "APPROVE" else "REJECTED"
                await session.execute(
                    text(
                        """
                        INSERT INTO review.decisions (
                            id, public_id, tenant_id, packet_id, review_item_id,
                            actor_id, decision, item_version, reason
                        )
                        SELECT :id, :public_id, ri.tenant_id, ri.packet_id, ri.id,
                               :actor_id, :decision, :item_version, :reason
                        FROM review.review_items ri WHERE ri.id=:review_internal_id
                        """
                    ),
                    {
                        "id": decision_id,
                        "public_id": decision_public_id,
                        "actor_id": context.actor_id,
                        "decision": request.decision,
                        "item_version": current_version,
                        "reason": request.reason,
                        "review_internal_id": row["id"],
                    },
                )
                await session.execute(
                    text(
                        """
                        UPDATE review.review_items
                        SET status=:status, version=version+1, updated_at=clock_timestamp()
                        WHERE id=:id AND version=:version
                        """
                    ),
                    {
                        "status": target_status,
                        "id": row["id"],
                        "version": current_version,
                    },
                )
                generated_claim_id: str | None = None
                if row["item_type"] == "EVIDENCE_MAPPING":
                    await session.execute(
                        text(
                            """
                            UPDATE ingestion.criterion_evidence_mappings
                            SET status=:status, reviewed_by=:actor_id,
                                reviewed_at=clock_timestamp(), updated_at=clock_timestamp()
                            WHERE id=:id AND status='PROPOSED'
                            """
                        ),
                        {
                            "status": target_status,
                            "actor_id": context.actor_id,
                            "id": row["mapping_id"],
                        },
                    )
                    if target_status == "APPROVED":
                        claim_uuid = uuid5(NAMESPACE_URL, f"claim:{row['mapping_id']}")
                        generated_claim_id = f"clm_{claim_uuid.hex}"
                        evidence = str(row["mapping_content"])
                        claim_content = f"{row['criterion_title']}: {evidence}"[:1200]
                        await session.execute(
                            text(
                                """
                                INSERT INTO packet.claims (
                                    id, public_id, tenant_id, packet_id, criterion_id,
                                    source_mapping_id, content
                                )
                                SELECT :id, :public_id, m.tenant_id, m.packet_id,
                                       m.criterion_id, m.id, :content
                                FROM ingestion.criterion_evidence_mappings m
                                WHERE m.id=:mapping_id
                                """
                            ),
                            {
                                "id": claim_uuid,
                                "public_id": generated_claim_id,
                                "content": claim_content,
                                "mapping_id": row["mapping_id"],
                            },
                        )
                        citation_uuid = uuid5(NAMESPACE_URL, f"citation:{claim_uuid}")
                        await session.execute(
                            text(
                                """
                                INSERT INTO packet.claim_citations (
                                    id, claim_id, tenant_id, packet_id, chunk_id,
                                    quote, source_locator, quote_sha256
                                )
                                SELECT :id, cl.id, cl.tenant_id, cl.packet_id, :chunk_id,
                                       :quote, CAST(:source_locator AS jsonb), :quote_hash
                                FROM packet.claims cl WHERE cl.id=:claim_id
                                """
                            ),
                            {
                                "id": citation_uuid,
                                "claim_id": claim_uuid,
                                "chunk_id": row["mapping_chunk_id"],
                                "quote": evidence,
                                "source_locator": json.dumps(row["mapping_locator"]),
                                "quote_hash": hashlib.sha256(evidence.encode("utf-8")).digest(),
                            },
                        )
                        claim_review_uuid = uuid5(NAMESPACE_URL, f"review:claim:{claim_uuid}")
                        await session.execute(
                            text(
                                """
                                INSERT INTO review.review_items (
                                    id, public_id, tenant_id, packet_id, item_type, claim_id
                                )
                                SELECT :id, :public_id, cl.tenant_id, cl.packet_id,
                                       'CLAIM', cl.id
                                FROM packet.claims cl WHERE cl.id=:claim_id
                                """
                            ),
                            {
                                "id": claim_review_uuid,
                                "public_id": f"rev_{claim_review_uuid.hex}",
                                "claim_id": claim_uuid,
                            },
                        )
                else:
                    await session.execute(
                        text(
                            """
                            UPDATE packet.claims
                            SET status=:status, version=version+1, updated_at=clock_timestamp()
                            WHERE id=:id AND status='PROPOSED'
                            """
                        ),
                        {"status": target_status, "id": row["claim_id"]},
                    )

                counts = (
                    await session.execute(
                        text(
                            """
                            SELECT
                              count(*) FILTER (
                                WHERE item_type='EVIDENCE_MAPPING' AND status='PENDING'
                              ) AS pending_mappings,
                              count(*) FILTER (
                                WHERE item_type='CLAIM' AND status='PENDING'
                              ) AS pending_claims,
                              (SELECT count(*) FROM packet.claims cl
                               WHERE cl.tenant_id=:tenant_id AND cl.packet_id=ri.packet_id
                                 AND cl.status='APPROVED') AS approved_claims
                            FROM review.review_items ri
                            WHERE ri.tenant_id=:tenant_id AND ri.packet_id=(
                                SELECT id FROM packet.packets
                                WHERE tenant_id=:tenant_id AND public_id=:packet_id
                            )
                            GROUP BY ri.packet_id
                            """
                        ),
                        {"tenant_id": context.tenant_id, "packet_id": packet_id},
                    )
                ).mappings().one()
                if int(counts["pending_mappings"]) > 0:
                    packet_status = "EVIDENCE_REVIEW"
                elif int(counts["pending_claims"]) > 0:
                    packet_status = "CLAIM_REVIEW"
                elif int(counts["approved_claims"]) > 0:
                    packet_status = "DOCUMENT_REVIEW"
                else:
                    packet_status = "EVIDENCE_REVIEW"
                await session.execute(
                    text(
                        """
                        UPDATE packet.packets
                        SET status=:status, version=version+1, updated_at=clock_timestamp()
                        WHERE tenant_id=:tenant_id AND public_id=:packet_id
                        """
                    ),
                    {
                        "status": packet_status,
                        "tenant_id": context.tenant_id,
                        "packet_id": packet_id,
                    },
                )
                audit_event_id = uuid4()
                await session.execute(
                    text(
                        """
                        INSERT INTO review.audit_log (
                            event_id, tenant_id, packet_id, actor_id, action,
                            subject_type, subject_id, payload
                        )
                        SELECT :event_id, p.tenant_id, p.id, :actor_id,
                               'review.decided', :subject_type, :subject_id,
                               CAST(:payload AS jsonb)
                        FROM packet.packets p
                        WHERE p.tenant_id=:tenant_id AND p.public_id=:packet_id
                        """
                    ),
                    {
                        "event_id": audit_event_id,
                        "actor_id": context.actor_id,
                        "subject_type": str(row["item_type"]),
                        "subject_id": review_id,
                        "payload": json.dumps(
                            {
                                "decision_id": decision_public_id,
                                "decision": request.decision,
                                "reason": request.reason,
                                "item_version": current_version,
                                "request_id": request_id,
                            },
                            separators=(",", ":"),
                        ),
                        "tenant_id": context.tenant_id,
                        "packet_id": packet_id,
                    },
                )
                await session.execute(
                    text(
                        """
                        INSERT INTO platform.outbox (
                            tenant_id, aggregate_type, aggregate_id, event_type,
                            payload, correlation_id
                        ) VALUES (
                            :tenant_id, 'review', :aggregate_id, 'review.decided',
                            CAST(:payload AS jsonb), :correlation_id
                        )
                        """
                    ),
                    {
                        "tenant_id": context.tenant_id,
                        "aggregate_id": review_id,
                        "payload": json.dumps(
                            {
                                "review_id": review_id,
                                "item_type": str(row["item_type"]),
                                "decision": request.decision,
                                "packet_id": packet_id,
                                "generated_claim_id": generated_claim_id,
                            },
                            separators=(",", ":"),
                        ),
                        "correlation_id": request_id,
                    },
                )
                result = DecisionResponse(
                    decision_id=decision_public_id,
                    review_id=review_id,
                    item_type=str(row["item_type"]),
                    status=target_status,
                    version=current_version + 1,
                    generated_claim_id=generated_claim_id,
                    packet_status=packet_status,
                )
                await self._idempotency.complete(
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
            await self._idempotency.release(
                session,
                tenant_id=context.tenant_id,
                actor_id=context.actor_id,
                operation=operation,
                key=idempotency_key,
            )
            raise


_decision_service = ReviewDecisionService()


@router.post(
    "/reviews/{review_id}/decisions",
    response_model=DecisionResponse,
    operation_id="decidePacketReview",
)
async def decide_packet_review(
    packet_id: str,
    review_id: str,
    decision: DecisionRequest,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("reviews:decide")],
    if_match: Annotated[str, Header(alias="If-Match")],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=16, max_length=128),
    ],
) -> DecisionResponse:
    result = await _decision_service.decide(
        session,
        context=context,
        packet_id=packet_id,
        review_id=review_id,
        request=decision,
        expected_version=_parse_if_match(if_match),
        idempotency_key=idempotency_key,
        request_id=getattr(request.state, "request_id", "unknown"),
    )
    response.headers["ETag"] = f'"{result.version}"'
    return result
