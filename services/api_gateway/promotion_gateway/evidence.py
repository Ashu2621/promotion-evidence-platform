from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, cast
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import bindparam, text
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from promotion_gateway.auth import AuthContext, require_scopes
from promotion_gateway.config import Settings, get_settings
from promotion_gateway.database import get_session
from promotion_gateway.errors import ApiError
from promotion_gateway.vector_search import TenantSafeVectorSearch

router = APIRouter(prefix="/packets/{packet_id}/evidence", tags=["Evidence"])


class SourceLocator(BaseModel):
    model_config = ConfigDict(extra="allow")

    kind: str


class EvidenceChunkResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    artifact_id: str
    artifact_version_id: str
    ordinal: int = Field(ge=0)
    content: str
    source_locator: SourceLocator
    indexed_at: datetime | None


class EvidenceChunkPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[EvidenceChunkResponse]
    has_more: bool


class EvidenceProcessingSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str
    queued: int = 0
    running: int = 0
    ready: int = 0
    manual_review: int = 0
    failed: int = 0
    chunks: int = 0


class EvidenceSearchHit(EvidenceChunkResponse):
    score: float = Field(ge=-1, le=1)


class EvidenceSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[EvidenceSearchHit]


async def _packet_internal_id(
    session: AsyncSession,
    tenant_id: UUID,
    packet_id: str,
) -> UUID:
    internal_id = (
        await session.execute(
            # Clauses are fixed server-side strings; every value remains a bind parameter.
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
    if internal_id is None:
        raise ApiError(
            status_code=404,
            code="PACKET_NOT_FOUND",
            message="The packet was not found or is not visible to this actor.",
        )
    return cast(UUID, internal_id)


def _chunk_from_row(row: Mapping[str, Any] | RowMapping) -> EvidenceChunkResponse:
    return EvidenceChunkResponse(
        id=str(row["chunk_public_id"]),
        artifact_id=str(row["artifact_public_id"]),
        artifact_version_id=str(row["artifact_version_public_id"]),
        ordinal=int(row["ordinal"]),
        content=str(row["content"]),
        source_locator=SourceLocator.model_validate(row["source_locator"]),
        indexed_at=row["indexed_at"],
    )


@router.get("/chunks", response_model=EvidenceChunkPage, operation_id="listEvidenceChunks")
async def list_evidence_chunks(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("artifacts:read")],
    artifact_version_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> EvidenceChunkPage:
    internal_packet_id = await _packet_internal_id(session, context.tenant_id, packet_id)
    parameters: dict[str, Any] = {
        "tenant_id": context.tenant_id,
        "packet_internal_id": internal_packet_id,
        "limit": limit + 1,
    }
    if artifact_version_id:
        parameters["artifact_version_id"] = artifact_version_id
    rows = (
        await session.execute(
            text(
                """
                SELECT c.public_id AS chunk_public_id,
                       a.public_id AS artifact_public_id,
                       v.public_id AS artifact_version_public_id,
                       c.ordinal, c.content, c.source_locator, c.indexed_at
                FROM ingestion.evidence_chunks c
                JOIN ingestion.artifact_versions v ON v.id=c.artifact_version_id
                JOIN ingestion.artifacts a ON a.id=v.artifact_id
                WHERE c.tenant_id=:tenant_id
                  AND c.packet_id=:packet_internal_id
                  AND c.indexed_at IS NOT NULL
                  AND (
                    CAST(:artifact_version_id AS text) IS NULL
                    OR v.public_id=CAST(:artifact_version_id AS text)
                  )
                ORDER BY v.created_at DESC, c.ordinal LIMIT :limit
                """
            ),
            parameters | {"artifact_version_id": artifact_version_id},
        )
    ).mappings().all()
    return EvidenceChunkPage(
        items=[_chunk_from_row(row) for row in rows[:limit]],
        has_more=len(rows) > limit,
    )


@router.get(
    "/processing-summary",
    response_model=EvidenceProcessingSummary,
    operation_id="getEvidenceProcessingSummary",
)
async def get_processing_summary(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("artifacts:read")],
) -> EvidenceProcessingSummary:
    internal_packet_id = await _packet_internal_id(session, context.tenant_id, packet_id)
    row = (
        await session.execute(
            text(
                """
                SELECT count(*) FILTER (WHERE j.state='QUEUED') AS queued,
                       count(*) FILTER (WHERE j.state='RUNNING') AS running,
                       count(*) FILTER (WHERE j.state='READY') AS ready,
                       count(*) FILTER (WHERE j.state='MANUAL_REVIEW') AS manual_review,
                       count(*) FILTER (WHERE j.state='FAILED') AS failed,
                       (SELECT count(*) FROM ingestion.evidence_chunks c
                        WHERE c.tenant_id=:tenant_id AND c.packet_id=:packet_id
                          AND c.indexed_at IS NOT NULL) AS chunks
                FROM ingestion.processing_jobs j
                WHERE j.tenant_id=:tenant_id AND j.packet_id=:packet_id
                """
            ),
            {"tenant_id": context.tenant_id, "packet_id": internal_packet_id},
        )
    ).mappings().one()
    return EvidenceProcessingSummary(
        packet_id=packet_id,
        queued=int(row["queued"]),
        running=int(row["running"]),
        ready=int(row["ready"]),
        manual_review=int(row["manual_review"]),
        failed=int(row["failed"]),
        chunks=int(row["chunks"]),
    )


@router.get("/search", response_model=EvidenceSearchResponse, operation_id="searchEvidence")
async def search_evidence(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("artifacts:read")],
    settings: Annotated[Settings, Depends(get_settings)],
    query: Annotated[str, Query(alias="q", min_length=2, max_length=500)],
    limit: Annotated[int, Query(ge=1, le=20)] = 8,
) -> EvidenceSearchResponse:
    internal_packet_id = await _packet_internal_id(session, context.tenant_id, packet_id)
    searcher = TenantSafeVectorSearch(settings)
    hits = await anyio.to_thread.run_sync(
        lambda: searcher.search(
            tenant_id=context.tenant_id,
            packet_public_id=packet_id,
            query=query,
            limit=limit,
        )
    )
    if not hits:
        return EvidenceSearchResponse(items=[])
    scores = {hit.chunk_public_id: hit.score for hit in hits}
    statement = text(
        """
        SELECT c.public_id AS chunk_public_id,
               a.public_id AS artifact_public_id,
               v.public_id AS artifact_version_public_id,
               c.ordinal, c.content, c.source_locator, c.indexed_at
        FROM ingestion.evidence_chunks c
        JOIN ingestion.artifact_versions v ON v.id=c.artifact_version_id
        JOIN ingestion.artifacts a ON a.id=v.artifact_id
        WHERE c.tenant_id=:tenant_id AND c.packet_id=:packet_id
          AND c.indexed_at IS NOT NULL AND c.public_id IN :chunk_ids
        """
    ).bindparams(bindparam("chunk_ids", expanding=True))
    rows = (
        await session.execute(
            statement,
            {
                "tenant_id": context.tenant_id,
                "packet_id": internal_packet_id,
                "chunk_ids": list(scores),
            },
        )
    ).mappings().all()
    by_id = {str(row["chunk_public_id"]): row for row in rows}
    items: list[EvidenceSearchHit] = []
    for hit in hits:
        row = by_id.get(hit.chunk_public_id)
        if row is None:
            continue
        chunk = _chunk_from_row(row)
        items.append(
            EvidenceSearchHit(**chunk.model_dump(), score=hit.score)
        )
    return EvidenceSearchResponse(items=items)
