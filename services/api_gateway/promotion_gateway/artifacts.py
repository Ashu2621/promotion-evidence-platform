import csv
import hashlib
import io
import json
import logging
import unicodedata
import zipfile
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, cast
from uuid import UUID, uuid4

import anyio
from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from promotion_gateway.auth import AuthContext, require_scopes
from promotion_gateway.config import Settings, get_settings
from promotion_gateway.database import get_session
from promotion_gateway.errors import ApiError
from promotion_gateway.idempotency import IdempotencyRepository, request_digest
from promotion_gateway.ids import new_public_id
from promotion_gateway.storage import ObjectStorage, get_object_storage

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/packets/{packet_id}/artifacts", tags=["Artifacts"])


class ArtifactType(StrEnum):
    PDF = "PDF"
    DOCX = "DOCX"
    MARKDOWN = "MARKDOWN"
    TEXT = "TEXT"
    KPI_CSV = "KPI_CSV"


class ArtifactStatus(StrEnum):
    QUARANTINED = "QUARANTINED"
    SCANNING = "SCANNING"
    PARSING = "PARSING"
    INDEXING = "INDEXING"
    READY = "READY"
    DUPLICATE = "DUPLICATE"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
    RETIRED = "RETIRED"


class ArtifactResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    packet_id: str
    version_id: str
    filename: str
    type: ArtifactType
    status: ArtifactStatus
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    processing_job_id: str | None = None
    classification: str | None = None
    classification_confidence: float | None = Field(default=None, ge=0, le=1)
    chunk_count: int = Field(default=0, ge=0)
    error_code: str | None = None
    created_at: datetime


class PageInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    next_cursor: str | None = None
    has_more: bool


class ArtifactPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ArtifactResponse]
    page: PageInfo


def _artifact_from_row(row: Mapping[str, Any] | RowMapping) -> ArtifactResponse:
    return ArtifactResponse(
        id=str(row["artifact_public_id"]),
        packet_id=str(row["packet_public_id"]),
        version_id=str(row["version_public_id"]),
        filename=str(row["filename"]),
        type=ArtifactType(str(row["declared_type"])),
        status=ArtifactStatus(str(row["processing_status"])),
        size_bytes=int(row["size_bytes"]),
        sha256=bytes(row["sha256"]).hex(),
        processing_job_id=(
            str(row["processing_job_public_id"])
            if row.get("processing_job_public_id")
            else None
        ),
        classification=(str(row["classification"]) if row.get("classification") else None),
        classification_confidence=(
            float(row["classification_confidence"])
            if row.get("classification_confidence") is not None
            else None
        ),
        chunk_count=int(row.get("chunk_count") or 0),
        error_code=(str(row["error_code"]) if row.get("error_code") else None),
        created_at=row["created_at"],
    )


class ValidatedUpload(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    filename: str
    artifact_type: ArtifactType
    content_type: str
    content: bytes
    sha256_hex: str


_EXTENSIONS: dict[ArtifactType, frozenset[str]] = {
    ArtifactType.PDF: frozenset({".pdf"}),
    ArtifactType.DOCX: frozenset({".docx"}),
    ArtifactType.MARKDOWN: frozenset({".md", ".markdown"}),
    ArtifactType.TEXT: frozenset({".txt"}),
    ArtifactType.KPI_CSV: frozenset({".csv"}),
}
_MIME_TYPES: dict[ArtifactType, frozenset[str]] = {
    ArtifactType.PDF: frozenset({"application/pdf"}),
    ArtifactType.DOCX: frozenset(
        {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    ),
    ArtifactType.MARKDOWN: frozenset({"text/markdown", "text/plain"}),
    ArtifactType.TEXT: frozenset({"text/plain"}),
    ArtifactType.KPI_CSV: frozenset({"text/csv", "application/csv"}),
}


def _safe_filename(value: str | None) -> str:
    if not value:
        raise ApiError(status_code=400, code="FILENAME_REQUIRED", message="A filename is required.")
    normalized = unicodedata.normalize("NFKC", value).replace("\\", "/").split("/")[-1].strip()
    if (
        not normalized
        or len(normalized) > 255
        or normalized in {".", ".."}
        or any(unicodedata.category(character).startswith("C") for character in normalized)
    ):
        raise ApiError(status_code=400, code="INVALID_FILENAME", message="The filename is invalid.")
    return normalized


def _infer_type(filename: str) -> ArtifactType | None:
    lower = filename.lower()
    for artifact_type, extensions in _EXTENSIONS.items():
        if any(lower.endswith(extension) for extension in extensions):
            return artifact_type
    return None


def _verify_content(upload: ValidatedUpload) -> None:
    content = upload.content
    if upload.artifact_type is ArtifactType.PDF and not content.startswith(b"%PDF-"):
        raise ApiError(
            status_code=415,
            code="CONTENT_SIGNATURE_MISMATCH",
            message="The uploaded bytes are not a valid PDF signature.",
        )
    if upload.artifact_type is ArtifactType.DOCX:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                names = set(archive.namelist())
                if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                    raise ValueError("missing Word package entries")
                if sum(item.file_size for item in archive.infolist()) > 200_000_000:
                    raise ValueError("expanded package exceeds policy")
        except (ValueError, zipfile.BadZipFile) as exc:
            raise ApiError(
                status_code=415,
                code="INVALID_DOCX_PACKAGE",
                message="The uploaded file is not a supported DOCX package.",
            ) from exc
    if upload.artifact_type in {ArtifactType.MARKDOWN, ArtifactType.TEXT, ArtifactType.KPI_CSV}:
        try:
            decoded = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ApiError(
                status_code=415,
                code="TEXT_ENCODING_UNSUPPORTED",
                message="Text artifacts must use UTF-8 encoding.",
            ) from exc
        if "\x00" in decoded:
            raise ApiError(
                status_code=415,
                code="BINARY_TEXT_REJECTED",
                message="Text artifacts cannot contain binary null bytes.",
            )
        if upload.artifact_type is ArtifactType.KPI_CSV:
            rows = list(csv.reader(io.StringIO(decoded)))
            if len(rows) < 2 or len(rows[0]) < 2:
                raise ApiError(
                    status_code=400,
                    code="INVALID_KPI_CSV",
                    message="KPI CSV requires a header and at least one data row.",
                )


async def _read_and_validate(
    file: UploadFile,
    declared_type: ArtifactType | None,
    settings: Settings,
) -> ValidatedUpload:
    filename = _safe_filename(file.filename)
    inferred_type = _infer_type(filename)
    artifact_type = declared_type or inferred_type
    if artifact_type is None or inferred_type is not artifact_type:
        raise ApiError(
            status_code=415,
            code="ARTIFACT_TYPE_MISMATCH",
            message="The filename extension and declared artifact type must match.",
        )
    content_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if content_type not in _MIME_TYPES[artifact_type]:
        raise ApiError(
            status_code=415,
            code="MEDIA_TYPE_MISMATCH",
            message="The media type does not match the declared artifact type.",
        )
    maximum = (
        settings.max_csv_size_bytes
        if artifact_type is ArtifactType.KPI_CSV
        else settings.max_artifact_size_bytes
    )
    content = await file.read(maximum + 1)
    await file.close()
    if not content:
        raise ApiError(status_code=400, code="EMPTY_ARTIFACT", message="The artifact is empty.")
    if len(content) > maximum:
        raise ApiError(
            status_code=413,
            code="ARTIFACT_TOO_LARGE",
            message="The artifact exceeds the configured size limit.",
        )
    upload = ValidatedUpload(
        filename=filename,
        artifact_type=artifact_type,
        content_type=content_type,
        content=content,
        sha256_hex=hashlib.sha256(content).hexdigest(),
    )
    _verify_content(upload)
    return upload


class ArtifactRepository:
    async def preflight(
        self,
        session: AsyncSession,
        *,
        context: AuthContext,
        packet_id: str,
        sha256_hex: str,
        maximum_artifacts: int,
    ) -> UUID:
        packet_internal_id = (
            await session.execute(
                text(
                    """
                    SELECT id FROM packet.packets
                    WHERE tenant_id = :tenant_id AND public_id = :packet_id
                      AND archived_at IS NULL
                    """
                ),
                {"tenant_id": context.tenant_id, "packet_id": packet_id},
            )
        ).scalar_one_or_none()
        if packet_internal_id is None:
            raise ApiError(
                status_code=404,
                code="PACKET_NOT_FOUND",
                message="The packet was not found or is not visible to this actor.",
            )
        count = (
            await session.execute(
                text(
                    """
                    SELECT count(*) FROM ingestion.artifacts
                    WHERE tenant_id = :tenant_id AND packet_id = :packet_id
                      AND retired_at IS NULL
                    """
                ),
                {"tenant_id": context.tenant_id, "packet_id": packet_internal_id},
            )
        ).scalar_one()
        if int(count) >= maximum_artifacts:
            raise ApiError(
                status_code=409,
                code="ARTIFACT_LIMIT_REACHED",
                message="The packet has reached its artifact limit.",
            )
        duplicate = (
            await session.execute(
                text(
                    """
                    SELECT 1 FROM ingestion.artifact_versions
                    WHERE tenant_id = :tenant_id AND packet_id = :packet_id
                      AND sha256 = decode(:sha256_hex, 'hex')
                    """
                ),
                {
                    "tenant_id": context.tenant_id,
                    "packet_id": packet_internal_id,
                    "sha256_hex": sha256_hex,
                },
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise ApiError(
                status_code=409,
                code="ARTIFACT_DUPLICATE",
                message="These bytes already exist in this packet.",
            )
        return cast(UUID, packet_internal_id)

    async def insert(
        self,
        session: AsyncSession,
        *,
        context: AuthContext,
        packet_id: str,
        packet_internal_id: UUID,
        upload: ValidatedUpload,
        object_key: str,
        artifact_id: UUID,
        artifact_public_id: str,
        version_id: UUID,
        version_public_id: str,
        processing_job_id: UUID,
        processing_job_public_id: str,
        processing_max_attempts: int,
    ) -> ArtifactResponse:
        created_at = (
            await session.execute(
                text(
                    """
                    INSERT INTO ingestion.artifacts (
                        id, public_id, tenant_id, packet_id, logical_name,
                        declared_type, created_by
                    ) VALUES (
                        :id, :public_id, :tenant_id, :packet_id, :logical_name,
                        :declared_type, :created_by
                    ) RETURNING created_at
                    """
                ),
                {
                    "id": artifact_id,
                    "public_id": artifact_public_id,
                    "tenant_id": context.tenant_id,
                    "packet_id": packet_internal_id,
                    "logical_name": upload.filename,
                    "declared_type": upload.artifact_type.value,
                    "created_by": context.actor_id,
                },
            )
        ).scalar_one()
        await session.execute(
            text(
                """
                INSERT INTO ingestion.artifact_versions (
                    id, public_id, tenant_id, packet_id, artifact_id, version_number,
                    object_key, filename, media_type, size_bytes, sha256, processing_status
                ) VALUES (
                    :id, :public_id, :tenant_id, :packet_id, :artifact_id, 1,
                    :object_key, :filename, :media_type, :size_bytes,
                    decode(:sha256_hex, 'hex'), 'QUARANTINED'
                )
                """
            ),
            {
                "id": version_id,
                "public_id": version_public_id,
                "tenant_id": context.tenant_id,
                "packet_id": packet_internal_id,
                "artifact_id": artifact_id,
                "object_key": object_key,
                "filename": upload.filename,
                "media_type": upload.content_type,
                "size_bytes": len(upload.content),
                "sha256_hex": upload.sha256_hex,
            },
        )
        await session.execute(
            text(
                """
                INSERT INTO ingestion.processing_jobs (
                    id, public_id, tenant_id, packet_id, artifact_version_id, max_attempts
                ) VALUES (
                    :id, :public_id, :tenant_id, :packet_id, :artifact_version_id,
                    :max_attempts
                )
                """
            ),
            {
                "id": processing_job_id,
                "public_id": processing_job_public_id,
                "tenant_id": context.tenant_id,
                "packet_id": packet_internal_id,
                "artifact_version_id": version_id,
                "max_attempts": processing_max_attempts,
            },
        )
        await session.execute(
            text(
                """
                UPDATE packet.packets
                SET status = 'EVIDENCE_PROCESSING', version = version + 1,
                    updated_at = clock_timestamp()
                WHERE tenant_id = :tenant_id AND id = :packet_id
                """
            ),
            {"tenant_id": context.tenant_id, "packet_id": packet_internal_id},
        )
        return ArtifactResponse(
            id=artifact_public_id,
            packet_id=packet_id,
            version_id=version_public_id,
            filename=upload.filename,
            type=upload.artifact_type,
            status=ArtifactStatus.QUARANTINED,
            size_bytes=len(upload.content),
            sha256=upload.sha256_hex,
            processing_job_id=processing_job_public_id,
            created_at=created_at,
        )

    async def add_outbox_event(
        self,
        session: AsyncSession,
        *,
        context: AuthContext,
        artifact: ArtifactResponse,
        correlation_id: str,
    ) -> None:
        await session.execute(
            text(
                """
                INSERT INTO platform.outbox (
                    tenant_id, aggregate_type, aggregate_id, event_type, payload, correlation_id
                ) VALUES (
                    :tenant_id, 'artifact', :aggregate_id, 'artifact.accepted',
                    CAST(:payload AS jsonb), :correlation_id
                )
                """
            ),
            {
                "tenant_id": context.tenant_id,
                "aggregate_id": artifact.id,
                "payload": json.dumps(
                    {
                        "artifact_id": artifact.id,
                        "artifact_version_id": artifact.version_id,
                        "packet_id": artifact.packet_id,
                        "status": artifact.status.value,
                    },
                    separators=(",", ":"),
                ),
                "correlation_id": correlation_id,
            },
        )

    async def list(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        packet_id: str,
        limit: int,
    ) -> tuple[list[ArtifactResponse], bool]:
        packet_exists = (
            await session.execute(
                text(
                    "SELECT 1 FROM packet.packets "
                    "WHERE tenant_id=:tenant_id AND public_id=:packet_id"
                ),
                {"tenant_id": tenant_id, "packet_id": packet_id},
            )
        ).scalar_one_or_none()
        if packet_exists is None:
            raise ApiError(
                status_code=404,
                code="PACKET_NOT_FOUND",
                message="The packet was not found or is not visible to this actor.",
            )
        rows = (
            await session.execute(
                text(
                    """
                    SELECT a.public_id AS artifact_public_id, p.public_id AS packet_public_id,
                           v.public_id AS version_public_id, v.filename, a.declared_type,
                           v.processing_status, v.size_bytes, v.sha256, v.created_at,
                           v.classification, v.classification_confidence,
                           v.chunk_count, v.error_code,
                           j.public_id AS processing_job_public_id
                    FROM ingestion.artifacts a
                    JOIN packet.packets p ON p.id = a.packet_id AND p.tenant_id = a.tenant_id
                    JOIN ingestion.artifact_versions v
                      ON v.artifact_id = a.id AND v.version_number = a.version
                    LEFT JOIN ingestion.processing_jobs j ON j.artifact_version_id = v.id
                    WHERE a.tenant_id = :tenant_id AND p.public_id = :packet_id
                      AND a.retired_at IS NULL
                    ORDER BY v.created_at DESC, v.public_id DESC
                    LIMIT :limit
                    """
                ),
                {"tenant_id": tenant_id, "packet_id": packet_id, "limit": limit + 1},
            )
        ).mappings().all()
        return [_artifact_from_row(row) for row in rows[:limit]], len(rows) > limit


class ArtifactService:
    def __init__(self) -> None:
        self._artifacts = ArtifactRepository()
        self._idempotency = IdempotencyRepository()

    async def upload(
        self,
        session: AsyncSession,
        storage: ObjectStorage,
        *,
        context: AuthContext,
        packet_id: str,
        upload: ValidatedUpload,
        idempotency_key: str,
        request_id: str,
        settings: Settings,
    ) -> ArtifactResponse:
        digest = request_digest(
            {
                "packet_id": packet_id,
                "filename": upload.filename,
                "artifact_type": upload.artifact_type.value,
                "content_type": upload.content_type,
                "size_bytes": len(upload.content),
                "sha256": upload.sha256_hex,
            }
        )
        reservation = await self._idempotency.reserve(
            session,
            tenant_id=context.tenant_id,
            actor_id=context.actor_id,
            operation="upload_small_artifact",
            key=idempotency_key,
            digest=digest,
        )
        if not reservation.acquired:
            return ArtifactResponse.model_validate(reservation.response_body)

        object_key: str | None = None
        try:
            async with session.begin():
                internal_packet_id = await self._artifacts.preflight(
                    session,
                    context=context,
                    packet_id=packet_id,
                    sha256_hex=upload.sha256_hex,
                    maximum_artifacts=settings.max_artifacts_per_packet,
                )
            artifact_id = uuid4()
            artifact_public_id = new_public_id("art")
            version_id = uuid4()
            version_public_id = new_public_id("av")
            processing_job_id = uuid4()
            processing_job_public_id = new_public_id("job")
            object_key = (
                f"tenant/{context.tenant_id}/packet/{internal_packet_id}/"
                f"artifact/{artifact_id}/v1/source"
            )
            await storage.put(
                object_key=object_key,
                content=upload.content,
                content_type=upload.content_type,
            )
            async with session.begin():
                artifact = await self._artifacts.insert(
                    session,
                    context=context,
                    packet_id=packet_id,
                    packet_internal_id=internal_packet_id,
                    upload=upload,
                    object_key=object_key,
                    artifact_id=artifact_id,
                    artifact_public_id=artifact_public_id,
                    version_id=version_id,
                    version_public_id=version_public_id,
                    processing_job_id=processing_job_id,
                    processing_job_public_id=processing_job_public_id,
                    processing_max_attempts=settings.processing_max_attempts,
                )
                await self._artifacts.add_outbox_event(
                    session,
                    context=context,
                    artifact=artifact,
                    correlation_id=request_id,
                )
                await self._idempotency.complete(
                    session,
                    tenant_id=context.tenant_id,
                    actor_id=context.actor_id,
                    operation="upload_small_artifact",
                    key=idempotency_key,
                    status_code=202,
                    response_body=artifact.model_dump(mode="json"),
                )
            if settings.processing_dispatch_enabled:
                try:
                    from evidence_worker.dispatch import enqueue_processing_job

                    await anyio.to_thread.run_sync(
                        enqueue_processing_job,
                        processing_job_public_id,
                    )
                except Exception:
                    logger.warning(
                        "Evidence job remains durably queued after broker dispatch failure",
                        extra={"processing_job_id": processing_job_public_id},
                    )
            return artifact
        except Exception as exc:
            await session.rollback()
            if object_key is not None:
                await storage.remove(object_key)
            await self._idempotency.release(
                session,
                tenant_id=context.tenant_id,
                actor_id=context.actor_id,
                operation="upload_small_artifact",
                key=idempotency_key,
            )
            if isinstance(exc, IntegrityError):
                raise ApiError(
                    status_code=409,
                    code="ARTIFACT_DUPLICATE",
                    message="These bytes already exist in this packet.",
                ) from exc
            raise


_service = ArtifactService()
_repository = ArtifactRepository()


@router.post(
    "",
    response_model=ArtifactResponse,
    status_code=202,
    operation_id="uploadSmallArtifact",
)
async def upload_small_artifact(
    packet_id: str,
    request: Request,
    file: Annotated[UploadFile, File()],
    session: Annotated[AsyncSession, Depends(get_session)],
    storage: Annotated[ObjectStorage, Depends(get_object_storage)],
    context: Annotated[AuthContext, require_scopes("artifacts:write")],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=16, max_length=128),
    ],
    declared_type: Annotated[ArtifactType | None, Form()] = None,
) -> ArtifactResponse:
    upload = await _read_and_validate(file, declared_type, settings)
    return await _service.upload(
        session,
        storage,
        context=context,
        packet_id=packet_id,
        upload=upload,
        idempotency_key=idempotency_key,
        request_id=getattr(request.state, "request_id", "unknown"),
        settings=settings,
    )


@router.get("", response_model=ArtifactPage, operation_id="listArtifacts")
async def list_artifacts(
    packet_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, require_scopes("artifacts:read")],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ArtifactPage:
    items, has_more = await _repository.list(
        session,
        tenant_id=context.tenant_id,
        packet_id=packet_id,
        limit=limit,
    )
    return ArtifactPage(items=items, page=PageInfo(has_more=has_more))
