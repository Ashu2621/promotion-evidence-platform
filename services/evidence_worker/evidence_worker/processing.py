import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, cast

import psycopg
from promotion_gateway.config import Settings, get_settings
from psycopg.rows import dict_row

from evidence_worker.chunking import chunk_units
from evidence_worker.extractors import ExtractionError, extract_artifact
from evidence_worker.models import ArtifactJob, ChunkDraft, ProcessingOutcome
from evidence_worker.scanner import ScanDisposition, scan_artifact
from evidence_worker.storage import WorkerObjectStorage
from evidence_worker.vector_store import EvidenceVectorStore


class ProcessingJobNotFound(Exception):
    pass


def _database_dsn(settings: Settings) -> str:
    return settings.database_url.get_secret_value().replace(
        "postgresql+psycopg://",
        "postgresql://",
        1,
    )


def _job_from_row(row: Mapping[str, Any]) -> ArtifactJob:
    return ArtifactJob(
        job_id=row["job_id"],
        job_public_id=str(row["job_public_id"]),
        tenant_id=row["tenant_id"],
        packet_id=row["packet_id"],
        packet_public_id=str(row["packet_public_id"]),
        artifact_id=row["artifact_id"],
        artifact_public_id=str(row["artifact_public_id"]),
        artifact_version_id=row["artifact_version_id"],
        artifact_version_public_id=str(row["artifact_version_public_id"]),
        artifact_type=str(row["artifact_type"]),
        object_key=str(row["object_key"]),
        filename=str(row["filename"]),
        attempts=int(row["attempts"]),
        max_attempts=int(row["max_attempts"]),
    )


class EvidenceProcessor:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        storage: WorkerObjectStorage | None = None,
        vectors: EvidenceVectorStore | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._dsn = _database_dsn(self._settings)
        self._storage = storage or WorkerObjectStorage(self._settings)
        self._vectors = vectors or EvidenceVectorStore(self._settings)

    def _claim(self, job_public_id: str) -> tuple[ProcessingOutcome | None, ArtifactJob | None]:
        with psycopg.connect(self._dsn, row_factory=dict_row) as connection:
            row = connection.execute(
                """
                SELECT j.id AS job_id, j.public_id AS job_public_id, j.tenant_id,
                       j.packet_id, p.public_id AS packet_public_id,
                       a.id AS artifact_id, a.public_id AS artifact_public_id,
                       v.id AS artifact_version_id,
                       v.public_id AS artifact_version_public_id,
                       a.declared_type AS artifact_type, v.object_key, v.filename,
                       j.state, j.attempts, j.max_attempts, j.lease_expires_at
                FROM ingestion.processing_jobs j
                JOIN ingestion.artifact_versions v ON v.id = j.artifact_version_id
                JOIN ingestion.artifacts a ON a.id = v.artifact_id
                JOIN packet.packets p ON p.id = j.packet_id
                WHERE j.public_id = %s
                FOR UPDATE OF j, v
                """,
                (job_public_id,),
            ).fetchone()
            if row is None:
                raise ProcessingJobNotFound(job_public_id)
            state = str(row["state"])
            if state in {"READY", "MANUAL_REVIEW", "FAILED", "CANCELLED"}:
                return ProcessingOutcome.ALREADY_TERMINAL, None
            lease = row["lease_expires_at"]
            if state == "RUNNING" and lease is not None and lease > datetime.now(UTC):
                return ProcessingOutcome.ALREADY_RUNNING, None
            claimed = connection.execute(
                """
                UPDATE ingestion.processing_jobs
                SET state='RUNNING', attempts=attempts+1,
                    lease_expires_at=clock_timestamp() + interval '5 minutes',
                    started_at=COALESCE(started_at, clock_timestamp()),
                    updated_at=clock_timestamp(), last_error_code=NULL,
                    last_error_message=NULL
                WHERE id=%s
                RETURNING attempts
                """,
                (row["job_id"],),
            ).fetchone()
            if claimed is None:
                raise RuntimeError("processing job claim failed")
            attempt_number = int(claimed["attempts"])
            connection.execute(
                """
                INSERT INTO ingestion.processing_attempts (
                    job_id, attempt_number, status
                ) VALUES (%s, %s, 'RUNNING')
                ON CONFLICT (job_id, attempt_number) DO UPDATE
                SET status='RUNNING', error_code=NULL, completed_at=NULL
                """,
                (row["job_id"], attempt_number),
            )
            connection.execute(
                """
                UPDATE ingestion.artifact_versions
                SET processing_status='SCANNING', processing_started_at=COALESCE(
                        processing_started_at, clock_timestamp()
                    ),
                    processing_completed_at=NULL, error_code=NULL,
                    updated_at=clock_timestamp()
                WHERE id=%s
                """,
                (row["artifact_version_id"],),
            )
            materialized = dict(row)
            materialized["attempts"] = attempt_number
            return None, _job_from_row(materialized)

    def _set_parsing(self, job: ArtifactJob, scan_code: str) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                """
                UPDATE ingestion.artifact_versions
                SET processing_status='PARSING', scan_result=%s, updated_at=clock_timestamp()
                WHERE id=%s
                """,
                (scan_code, job.artifact_version_id),
            )

    def _stage_chunks(self, job: ArtifactJob, chunks: list[ChunkDraft]) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                "DELETE FROM ingestion.evidence_chunks WHERE artifact_version_id=%s",
                (job.artifact_version_id,),
            )
            with connection.cursor() as cursor:
                cursor.executemany(
                    """
                    INSERT INTO ingestion.evidence_chunks (
                        id, public_id, tenant_id, packet_id, artifact_version_id,
                        ordinal, content, content_sha256, source_locator, qdrant_point_id
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s
                    )
                    """,
                    [
                        (
                            chunk.id,
                            chunk.public_id,
                            job.tenant_id,
                            job.packet_id,
                            job.artifact_version_id,
                            chunk.ordinal,
                            chunk.content,
                            chunk.content_sha256,
                            json.dumps(chunk.source_locator, separators=(",", ":")),
                            chunk.qdrant_point_id,
                        )
                        for chunk in chunks
                    ],
                )
            connection.execute(
                """
                UPDATE ingestion.artifact_versions
                SET processing_status='INDEXING', chunk_count=%s, updated_at=clock_timestamp()
                WHERE id=%s
                """,
                (len(chunks), job.artifact_version_id),
            )

    @staticmethod
    def _add_event(
        connection: psycopg.Connection[Any],
        job: ArtifactJob,
        *,
        event_type: str,
        payload: dict[str, Any],
        topic: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO platform.outbox (
                tenant_id, aggregate_type, aggregate_id, event_type,
                payload, correlation_id, topic
            ) VALUES (%s, 'artifact', %s, %s, %s::jsonb, %s, %s)
            """,
            (
                job.tenant_id,
                job.artifact_public_id,
                event_type,
                json.dumps(payload, separators=(",", ":")),
                f"worker:{job.job_public_id}",
                topic,
            ),
        )

    def _complete_ready(
        self,
        job: ArtifactJob,
        chunks: list[ChunkDraft],
        *,
        classification: str,
        confidence: float,
    ) -> None:
        extracted_hash = hashlib.sha256(
            "\n".join(chunk.content for chunk in chunks).encode("utf-8")
        ).digest()
        with psycopg.connect(self._dsn, row_factory=dict_row) as connection:
            connection.execute(
                """
                UPDATE ingestion.evidence_chunks
                SET indexed_at=clock_timestamp()
                WHERE artifact_version_id=%s
                """,
                (job.artifact_version_id,),
            )
            connection.execute(
                """
                UPDATE ingestion.artifact_versions
                SET processing_status='READY', classification=%s,
                    classification_confidence=%s, extracted_text_sha256=%s,
                    chunk_count=%s, processing_completed_at=clock_timestamp(),
                    error_code=NULL, updated_at=clock_timestamp()
                WHERE id=%s
                """,
                (
                    classification,
                    confidence,
                    extracted_hash,
                    len(chunks),
                    job.artifact_version_id,
                ),
            )
            connection.execute(
                """
                UPDATE ingestion.processing_jobs
                SET state='READY', completed_at=clock_timestamp(), lease_expires_at=NULL,
                    updated_at=clock_timestamp(), last_error_code=NULL,
                    last_error_message=NULL
                WHERE id=%s
                """,
                (job.job_id,),
            )
            connection.execute(
                """
                UPDATE ingestion.processing_attempts
                SET status='READY', completed_at=clock_timestamp(), error_code=NULL
                WHERE job_id=%s AND attempt_number=%s
                """,
                (job.job_id, job.attempts),
            )
            states = connection.execute(
                """
                SELECT bool_and(v.processing_status='READY') AS all_ready,
                       bool_or(v.processing_status='REJECTED') AS any_review,
                       bool_or(v.processing_status='FAILED') AS any_failed
                FROM ingestion.artifact_versions v
                JOIN ingestion.artifacts a ON a.id=v.artifact_id
                WHERE v.tenant_id=%s AND v.packet_id=%s AND a.retired_at IS NULL
                """,
                (job.tenant_id, job.packet_id),
            ).fetchone()
            if states is None:
                packet_status = "EVIDENCE_PROCESSING"
            elif states["any_review"]:
                packet_status = "MANUAL_REVIEW"
            elif states["all_ready"]:
                packet_status = "EVIDENCE_REVIEW"
            elif states["any_failed"]:
                packet_status = "RECOVERY_REQUIRED"
            else:
                packet_status = "EVIDENCE_PROCESSING"
            packet_row = connection.execute(
                """
                UPDATE packet.packets
                SET status=%s, version=version+1, updated_at=clock_timestamp()
                WHERE tenant_id=%s AND id=%s
                RETURNING version
                """,
                (packet_status, job.tenant_id, job.packet_id),
            ).fetchone()
            if packet_row is None:
                raise RuntimeError("packet status update failed")
            if packet_status == "EVIDENCE_REVIEW":
                connection.execute(
                    """
                    INSERT INTO packet.criteria_analysis_jobs (
                        public_id, tenant_id, packet_id, source_packet_version,
                        max_attempts
                    ) VALUES (
                        'caj_' || replace(gen_random_uuid()::text, '-', ''),
                        %s, %s, %s, %s
                    )
                    ON CONFLICT (packet_id) DO UPDATE
                    SET state='QUEUED', source_packet_version=EXCLUDED.source_packet_version,
                        attempts=0, max_attempts=EXCLUDED.max_attempts,
                        dispatched_at=NULL, lease_expires_at=NULL,
                        last_error_code=NULL, next_attempt_at=clock_timestamp(),
                        completed_at=NULL, updated_at=clock_timestamp()
                    """,
                    (
                        job.tenant_id,
                        job.packet_id,
                        int(packet_row["version"]),
                        self._settings.processing_max_attempts,
                    ),
                )
            self._add_event(
                cast(psycopg.Connection[Any], connection),
                job,
                event_type="artifact.ready",
                payload={
                    "artifact_id": job.artifact_public_id,
                    "artifact_version_id": job.artifact_version_public_id,
                    "packet_id": job.packet_public_id,
                    "status": "READY",
                    "classification": classification,
                    "chunk_count": len(chunks),
                },
                topic=self._settings.kafka_evidence_topic,
            )

    def _complete_manual_review(self, job: ArtifactJob, code: str, scan_code: str) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                """
                UPDATE ingestion.artifact_versions
                SET processing_status='REJECTED', scan_result=%s, error_code=%s,
                    processing_completed_at=clock_timestamp(), updated_at=clock_timestamp()
                WHERE id=%s
                """,
                (scan_code, code, job.artifact_version_id),
            )
            connection.execute(
                """
                UPDATE ingestion.processing_jobs
                SET state='MANUAL_REVIEW', completed_at=clock_timestamp(),
                    lease_expires_at=NULL, last_error_code=%s,
                    last_error_message='Human review is required by evidence policy.',
                    updated_at=clock_timestamp()
                WHERE id=%s
                """,
                (code, job.job_id),
            )
            connection.execute(
                """
                UPDATE ingestion.processing_attempts
                SET status='MANUAL_REVIEW', completed_at=clock_timestamp(), error_code=%s
                WHERE job_id=%s AND attempt_number=%s
                """,
                (code, job.job_id, job.attempts),
            )
            connection.execute(
                """
                UPDATE packet.packets
                SET status='MANUAL_REVIEW', version=version+1, updated_at=clock_timestamp()
                WHERE tenant_id=%s AND id=%s
                """,
                (job.tenant_id, job.packet_id),
            )
            self._add_event(
                connection,
                job,
                event_type="artifact.manual_review",
                payload={
                    "artifact_id": job.artifact_public_id,
                    "artifact_version_id": job.artifact_version_public_id,
                    "packet_id": job.packet_public_id,
                    "status": "MANUAL_REVIEW",
                    "reason_code": code,
                },
                topic=self._settings.kafka_evidence_topic,
            )

    def _retry_or_fail(self, job: ArtifactJob, code: str) -> ProcessingOutcome:
        terminal = job.attempts >= job.max_attempts
        job_state = "FAILED" if terminal else "QUEUED"
        packet_status = "RECOVERY_REQUIRED" if terminal else "EVIDENCE_PROCESSING"
        retry_delay_seconds = min(300, 5 * (2 ** min(max(job.attempts - 1, 0), 6)))
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                """
                UPDATE ingestion.artifact_versions
                SET processing_status='FAILED', error_code=%s,
                    processing_completed_at=CASE WHEN %s THEN clock_timestamp() ELSE NULL END,
                    updated_at=clock_timestamp()
                WHERE id=%s
                """,
                (code, terminal, job.artifact_version_id),
            )
            connection.execute(
                """
                UPDATE ingestion.processing_jobs
                SET state=%s, lease_expires_at=NULL, last_error_code=%s,
                    last_error_message='A transient processing dependency failed.',
                    next_attempt_at=clock_timestamp() + (%s * interval '1 second'),
                    dispatched_at=NULL,
                    completed_at=CASE WHEN %s THEN clock_timestamp() ELSE NULL END,
                    updated_at=clock_timestamp()
                WHERE id=%s
                """,
                (job_state, code, retry_delay_seconds, terminal, job.job_id),
            )
            connection.execute(
                """
                UPDATE ingestion.processing_attempts
                SET status='FAILED', completed_at=clock_timestamp(), error_code=%s
                WHERE job_id=%s AND attempt_number=%s
                """,
                (code, job.job_id, job.attempts),
            )
            if terminal:
                connection.execute(
                    """
                    UPDATE packet.packets
                    SET status=%s, version=version+1, updated_at=clock_timestamp()
                    WHERE tenant_id=%s AND id=%s
                    """,
                    (packet_status, job.tenant_id, job.packet_id),
                )
            self._add_event(
                connection,
                job,
                event_type=(
                    "artifact.processing_failed" if terminal else "artifact.processing_retry"
                ),
                payload={
                    "artifact_id": job.artifact_public_id,
                    "artifact_version_id": job.artifact_version_public_id,
                    "packet_id": job.packet_public_id,
                    "status": job_state,
                    "reason_code": code,
                    "attempt": job.attempts,
                },
                topic=self._settings.kafka_evidence_topic,
            )
        return ProcessingOutcome.FAILED if terminal else ProcessingOutcome.RETRY

    def process(self, job_public_id: str) -> ProcessingOutcome:
        early_outcome, job = self._claim(job_public_id)
        if early_outcome is not None:
            return early_outcome
        if job is None:
            raise RuntimeError("claimed processing job was not materialized")
        try:
            content = self._storage.get(job.object_key)
            scan = scan_artifact(content, job.artifact_type)
            if scan.disposition is not ScanDisposition.CLEAN:
                self._complete_manual_review(job, scan.code, scan.code)
                return ProcessingOutcome.MANUAL_REVIEW
            self._set_parsing(job, scan.code)
            extracted = extract_artifact(content, job.artifact_type, job.filename)
            chunks = chunk_units(
                extracted.units,
                maximum_chars=self._settings.evidence_chunk_size,
                artifact_version_public_id=job.artifact_version_public_id,
            )
            if not chunks:
                raise ExtractionError("NO_EXTRACTABLE_TEXT")
            self._stage_chunks(job, chunks)
            self._vectors.upsert(job, chunks)
            self._complete_ready(
                job,
                chunks,
                classification=extracted.classification,
                confidence=extracted.classification_confidence,
            )
            return ProcessingOutcome.READY
        except ExtractionError as exc:
            self._complete_manual_review(job, exc.code, "POLICY_SCAN_CLEAN")
            return ProcessingOutcome.MANUAL_REVIEW
        except Exception as exc:
            safe_code = f"PROCESSING_{type(exc).__name__.upper()}"[:100]
            return self._retry_or_fail(job, safe_code)
