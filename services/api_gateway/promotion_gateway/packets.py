import json
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from promotion_gateway.auth import AuthContext, require_scopes
from promotion_gateway.config import Settings, get_settings
from promotion_gateway.cursor import CursorCodec, PacketCursor
from promotion_gateway.database import get_session
from promotion_gateway.errors import ApiError
from promotion_gateway.idempotency import IdempotencyRepository, request_digest
from promotion_gateway.ids import new_public_id

router = APIRouter(prefix="/packets", tags=["Packets"])


class PacketStatus(StrEnum):
    DRAFT = "DRAFT"
    EVIDENCE_PROCESSING = "EVIDENCE_PROCESSING"
    EVIDENCE_REVIEW = "EVIDENCE_REVIEW"
    CLAIM_REVIEW = "CLAIM_REVIEW"
    DOCUMENT_REVIEW = "DOCUMENT_REVIEW"
    EXPORTING = "EXPORTING"
    VERIFYING = "VERIFYING"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"
    COMPLETE = "COMPLETE"
    ARCHIVED = "ARCHIVED"


class CreatePacketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=120)
    target_role: str = Field(min_length=1, max_length=120)
    target_level: str = Field(min_length=1, max_length=40)
    template_id: str = Field(pattern=r"^tpl_[A-Za-z0-9_-]{6,64}$")
    rubric_version_id: str = Field(pattern=r"^rub_[A-Za-z0-9_-]{6,64}$")

    @field_validator("title", "target_role", "target_level")
    @classmethod
    def reject_blank_values(cls, value: str, info: ValidationInfo) -> str:
        normalized = value.strip()
        minimum_length = 3 if info.field_name == "title" else 1
        if len(normalized) < minimum_length:
            raise ValueError(
                f"must contain at least {minimum_length} non-whitespace characters"
            )
        return normalized


class CoverageSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    covered: int = 0
    weak: int = 0
    missing: int = 0
    conflicting: int = 0


class PacketResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    target_role: str
    target_level: str
    template_id: str
    rubric_version_id: str
    status: PacketStatus
    version: int = Field(ge=1)
    coverage: CoverageSummary = Field(default_factory=CoverageSummary)
    pending_reviews: int = Field(default=0, ge=0)
    current_document_id: str | None = None
    created_at: datetime
    updated_at: datetime


class PageInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    next_cursor: str | None = None
    has_more: bool


class PacketPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[PacketResponse]
    page: PageInfo


class PacketStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    status: PacketStatus
    version: int
    coverage: CoverageSummary = Field(default_factory=CoverageSummary)
    pending_reviews: int = 0
    active_work: list[dict[str, Any]] = Field(default_factory=list)
    updated_at: datetime


def _packet_from_row(row: Mapping[str, Any] | RowMapping) -> PacketResponse:
    return PacketResponse(
        id=str(row["public_id"]),
        title=str(row["title"]),
        target_role=str(row["target_role"]),
        target_level=str(row["target_level"]),
        template_id=str(row["template_public_id"]),
        rubric_version_id=str(row["rubric_public_id"]),
        status=PacketStatus(str(row["status"])),
        version=int(row["version"]),
        coverage=CoverageSummary(
            covered=int(row["coverage_covered"]),
            weak=int(row["coverage_weak"]),
            missing=int(row["coverage_missing"]),
            conflicting=int(row["coverage_conflicting"]),
        ),
        pending_reviews=int(row["pending_reviews"]),
        current_document_id=(
            str(row["current_document_id"]) if row["current_document_id"] else None
        ),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


_PACKET_SELECT = """
    SELECT p.public_id, p.title, p.target_role, p.target_level, p.status, p.version,
           p.current_document_id, p.created_at, p.updated_at,
           t.public_id AS template_public_id, r.public_id AS rubric_public_id,
           COALESCE(cov.covered, 0) AS coverage_covered,
           COALESCE(cov.weak, 0) AS coverage_weak,
           COALESCE(cov.missing, 0) AS coverage_missing,
           COALESCE(cov.conflicting, 0) AS coverage_conflicting,
           COALESCE(pending.count, 0) AS pending_reviews
    FROM packet.packets p
    JOIN catalog.template_versions t ON t.id = p.template_version_id
    JOIN catalog.rubric_versions r ON r.id = p.rubric_version_id
    LEFT JOIN LATERAL (
        SELECT
            count(*) FILTER (WHERE criterion.conflicts > 0) AS conflicting,
            count(*) FILTER (WHERE criterion.conflicts = 0
                AND criterion.approved >= criterion.minimum_approved_evidence) AS covered,
            count(*) FILTER (WHERE criterion.conflicts = 0
                AND criterion.approved < criterion.minimum_approved_evidence
                AND criterion.available > 0) AS weak,
            count(*) FILTER (WHERE criterion.conflicts = 0
                AND criterion.approved < criterion.minimum_approved_evidence
                AND criterion.available = 0) AS missing
        FROM (
            SELECT c.id, c.minimum_approved_evidence,
                   count(m.id) FILTER (WHERE m.status='APPROVED'
                       AND m.stance='SUPPORTING') AS approved,
                   count(m.id) FILTER (WHERE m.status IN ('PROPOSED','APPROVED')) AS available,
                   count(m.id) FILTER (WHERE m.status IN ('PROPOSED','APPROVED')
                       AND m.stance='CONFLICTING') AS conflicts
            FROM catalog.rubric_criteria c
            LEFT JOIN ingestion.criterion_evidence_mappings m
              ON m.criterion_id=c.id AND m.packet_id=p.id AND m.tenant_id=p.tenant_id
              AND m.status <> 'SUPERSEDED'
            WHERE c.tenant_id=p.tenant_id AND c.rubric_version_id=p.rubric_version_id
            GROUP BY c.id, c.minimum_approved_evidence
        ) criterion
    ) cov ON true
    LEFT JOIN LATERAL (
        SELECT count(*) FROM review.review_items ri
        WHERE ri.tenant_id=p.tenant_id AND ri.packet_id=p.id AND ri.status='PENDING'
    ) pending ON true
"""


class PacketRepository:
    async def create(
        self,
        session: AsyncSession,
        context: AuthContext,
        request: CreatePacketRequest,
    ) -> PacketResponse:
        internal_id = uuid4()
        public_id = new_public_id("pkt")
        result = await session.execute(
            text(
                """
                INSERT INTO packet.packets (
                    id, public_id, tenant_id, title, target_role, target_level,
                    rubric_version_id, template_version_id, created_by
                )
                SELECT :id, :public_id, :tenant_id, :title, :target_role, :target_level,
                       r.id, t.id, :actor_id
                FROM catalog.rubric_versions r
                JOIN catalog.template_versions t ON t.tenant_id = r.tenant_id
                WHERE r.tenant_id = :tenant_id AND r.public_id = :rubric_public_id
                  AND r.status = 'ACTIVE' AND t.public_id = :template_public_id
                  AND t.status = 'ACTIVE'
                RETURNING id
                """
            ),
            {
                "id": internal_id,
                "public_id": public_id,
                "tenant_id": context.tenant_id,
                "actor_id": context.actor_id,
                "title": request.title.strip(),
                "target_role": request.target_role.strip(),
                "target_level": request.target_level.strip(),
                "rubric_public_id": request.rubric_version_id,
                "template_public_id": request.template_id,
            },
        )
        if result.scalar_one_or_none() is None:
            raise ApiError(
                status_code=400,
                code="INVALID_PACKET_CONFIGURATION",
                message="The rubric or template is unavailable for this tenant.",
            )
        return await self.get(session, context.tenant_id, public_id)

    async def get(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        packet_id: str,
    ) -> PacketResponse:
        row = (
            await session.execute(
                text(
                    _PACKET_SELECT
                    + " WHERE p.tenant_id = :tenant_id AND p.public_id = :packet_id"
                ),
                {"tenant_id": tenant_id, "packet_id": packet_id},
            )
        ).mappings().one_or_none()
        if row is None:
            raise ApiError(
                status_code=404,
                code="PACKET_NOT_FOUND",
                message="The packet was not found or is not visible to this actor.",
            )
        return _packet_from_row(row)

    async def list(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        *,
        limit: int,
        status: PacketStatus | None,
        query: str | None,
        cursor: PacketCursor | None,
    ) -> tuple[list[PacketResponse], bool]:
        clauses = ["p.tenant_id = :tenant_id", "p.archived_at IS NULL"]
        parameters: dict[str, Any] = {"tenant_id": tenant_id, "limit": limit + 1}
        if status is not None:
            clauses.append("p.status = :status")
            parameters["status"] = status.value
        if query:
            clauses.append("p.title ILIKE :query ESCAPE '\\'")
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            parameters["query"] = f"%{escaped}%"
        if cursor is not None:
            clauses.append("(p.updated_at, p.public_id) < (:cursor_time, :cursor_id)")
            parameters["cursor_time"] = cursor.updated_at
            parameters["cursor_id"] = cursor.public_id
        rows = (
            await session.execute(
                text(
                    _PACKET_SELECT
                    + " WHERE "
                    + " AND ".join(clauses)
                    + " ORDER BY p.updated_at DESC, p.public_id DESC LIMIT :limit"
                ),
                parameters,
            )
        ).mappings().all()
        has_more = len(rows) > limit
        return [_packet_from_row(row) for row in rows[:limit]], has_more

    async def add_outbox_event(
        self,
        session: AsyncSession,
        *,
        context: AuthContext,
        packet: PacketResponse,
        correlation_id: str,
    ) -> None:
        await session.execute(
            text(
                """
                INSERT INTO platform.outbox (
                    tenant_id, aggregate_type, aggregate_id, event_type, payload, correlation_id
                ) VALUES (
                    :tenant_id, 'packet', :aggregate_id, 'packet.created',
                    CAST(:payload AS jsonb), :correlation_id
                )
                """
            ),
            {
                "tenant_id": context.tenant_id,
                "aggregate_id": packet.id,
                "payload": json.dumps(
                    {"packet_id": packet.id, "actor_id": str(context.actor_id)},
                    separators=(",", ":"),
                ),
                "correlation_id": correlation_id,
            },
        )


class PacketService:
    def __init__(self) -> None:
        self._packets = PacketRepository()
        self._idempotency = IdempotencyRepository()

    async def create(
        self,
        session: AsyncSession,
        context: AuthContext,
        request: CreatePacketRequest,
        *,
        idempotency_key: str,
        request_id: str,
    ) -> PacketResponse:
        digest = request_digest(request.model_dump(mode="json"))
        reservation = await self._idempotency.reserve(
            session,
            tenant_id=context.tenant_id,
            actor_id=context.actor_id,
            operation="create_packet",
            key=idempotency_key,
            digest=digest,
        )
        if not reservation.acquired:
            return PacketResponse.model_validate(reservation.response_body)
        try:
            async with session.begin():
                packet = await self._packets.create(session, context, request)
                await self._packets.add_outbox_event(
                    session,
                    context=context,
                    packet=packet,
                    correlation_id=request_id,
                )
                await self._idempotency.complete(
                    session,
                    tenant_id=context.tenant_id,
                    actor_id=context.actor_id,
                    operation="create_packet",
                    key=idempotency_key,
                    status_code=201,
                    response_body=packet.model_dump(mode="json"),
                )
            return packet
        except Exception:
            await session.rollback()
            await self._idempotency.release(
                session,
                tenant_id=context.tenant_id,
                actor_id=context.actor_id,
                operation="create_packet",
                key=idempotency_key,
            )
            raise


_service = PacketService()
_repository = PacketRepository()


@router.post("", response_model=PacketResponse, status_code=201, operation_id="createPacket")
async def create_packet(
    request: CreatePacketRequest,
    http_request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:write")],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=16, max_length=128),
    ],
) -> PacketResponse:
    request_id = getattr(http_request.state, "request_id", "unknown")
    packet = await _service.create(
        session,
        context,
        request,
        idempotency_key=idempotency_key,
        request_id=request_id,
    )
    response.headers["ETag"] = f'"{packet.version}"'
    return packet


@router.get("", response_model=PacketPage, operation_id="listPackets")
async def list_packets(
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:read")],
    settings: Annotated[Settings, Depends(get_settings)],
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    status: PacketStatus | None = None,
    query: Annotated[str | None, Query(max_length=120)] = None,
) -> PacketPage:
    try:
        codec = CursorCodec(settings.cursor_secret)
    except ValueError as exc:
        raise ApiError(
            status_code=503,
            code="CURSOR_SIGNING_NOT_CONFIGURED",
            message="Pagination signing is not configured.",
        ) from exc
    decoded_cursor = codec.decode(cursor) if cursor else None
    items, has_more = await _repository.list(
        session,
        context.tenant_id,
        limit=limit,
        status=status,
        query=query,
        cursor=decoded_cursor,
    )
    next_cursor = None
    if has_more and items:
        last = items[-1]
        next_cursor = codec.encode(PacketCursor(last.updated_at, last.id))
    return PacketPage(items=items, page=PageInfo(next_cursor=next_cursor, has_more=has_more))


@router.get("/{packet_id}", response_model=PacketResponse, operation_id="getPacket")
async def get_packet(
    packet_id: str,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:read")],
) -> PacketResponse:
    packet = await _repository.get(session, context.tenant_id, packet_id)
    response.headers["ETag"] = f'"{packet.version}"'
    return packet


@router.get(
    "/{packet_id}/status",
    response_model=PacketStatusResponse,
    operation_id="getPacketStatus",
)
async def get_packet_status(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("packets:read")],
) -> PacketStatusResponse:
    packet = await _repository.get(session, context.tenant_id, packet_id)
    active_rows = (
        await session.execute(
            text(
                """
                SELECT j.public_id AS id, 'EVIDENCE_PROCESSING' AS kind,
                       j.state AS status, j.updated_at
                FROM ingestion.processing_jobs j
                JOIN packet.packets p ON p.id=j.packet_id
                WHERE j.tenant_id=:tenant AND p.public_id=:packet
                  AND j.state IN ('QUEUED','RUNNING')
                UNION ALL
                SELECT j.public_id AS id, 'SUPERDOCS' AS kind,
                       j.status, j.updated_at
                FROM document.superdocs_jobs j
                JOIN packet.packets p ON p.id=j.packet_id
                WHERE j.tenant_id=:tenant AND p.public_id=:packet
                  AND j.status IN ('STARTING','PENDING','IN_PROGRESS','AWAITING_APPROVAL',
                    'SUBMITTING_DECISION','SUBMITTING_CONTINUATION','CANCELLING')
                ORDER BY updated_at DESC LIMIT 20
                """
            ),
            {"tenant": context.tenant_id, "packet": packet_id},
        )
    ).mappings().all()
    return PacketStatusResponse(
        packet_id=packet.id,
        status=packet.status,
        version=packet.version,
        coverage=packet.coverage,
        pending_reviews=packet.pending_reviews,
        active_work=[
            {
                "id": str(row["id"]),
                "kind": str(row["kind"]),
                "status": str(row["status"]),
                "updated_at": row["updated_at"].isoformat(),
            }
            for row in active_rows
        ],
        updated_at=packet.updated_at,
    )
