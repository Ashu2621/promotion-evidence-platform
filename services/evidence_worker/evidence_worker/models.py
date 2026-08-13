from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from uuid import UUID


class ProcessingOutcome(StrEnum):
    READY = "READY"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    RETRY = "RETRY"
    FAILED = "FAILED"
    ALREADY_TERMINAL = "ALREADY_TERMINAL"
    ALREADY_RUNNING = "ALREADY_RUNNING"


@dataclass(frozen=True, slots=True)
class ArtifactJob:
    job_id: UUID
    job_public_id: str
    tenant_id: UUID
    packet_id: UUID
    packet_public_id: str
    artifact_id: UUID
    artifact_public_id: str
    artifact_version_id: UUID
    artifact_version_public_id: str
    artifact_type: str
    object_key: str
    filename: str
    attempts: int
    max_attempts: int


@dataclass(frozen=True, slots=True)
class SourceUnit:
    text: str
    locator: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    id: UUID
    public_id: str
    qdrant_point_id: UUID
    ordinal: int
    content: str
    content_sha256: bytes
    source_locator: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    units: list[SourceUnit]
    classification: str
    classification_confidence: float
