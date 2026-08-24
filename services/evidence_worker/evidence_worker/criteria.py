import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg
from promotion_gateway.config import Settings, get_settings
from psycopg.rows import dict_row

_TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
_CONFLICT_TERMS = frozenset(
    {"declined", "decreased", "failed", "missed", "regressed", "unresolved"}
)


class CriteriaOutcome(StrEnum):
    READY = "READY"
    RETRY = "RETRY"
    FAILED = "FAILED"
    ALREADY_TERMINAL = "ALREADY_TERMINAL"
    ALREADY_RUNNING = "ALREADY_RUNNING"


@dataclass(frozen=True, slots=True)
class AnalysisJob:
    id: UUID
    public_id: str
    tenant_id: UUID
    packet_id: UUID
    packet_public_id: str
    source_packet_version: int
    attempts: int
    max_attempts: int


def _database_dsn(settings: Settings) -> str:
    return settings.database_url.get_secret_value().replace(
        "postgresql+psycopg://",
        "postgresql://",
        1,
    )


def _score(content: str, keywords: list[str]) -> tuple[float, list[str], str]:
    tokens = set(_TOKEN_PATTERN.findall(content.casefold()))
    matches = sorted(set(keyword.casefold() for keyword in keywords) & tokens)
    if not matches:
        return 0.0, [], "SUPPORTING"
    coverage = len(matches) / len(set(keywords))
    density = len(matches) / max(len(tokens), 1)
    score = min(0.99, 0.32 + coverage * 0.52 + min(density * 2, 0.15))
    stance = "CONFLICTING" if tokens & _CONFLICT_TERMS else "SUPPORTING"
    return round(score, 5), matches, stance


class CriteriaAnalyzer:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._dsn = _database_dsn(self._settings)

    def _claim(self, job_public_id: str) -> tuple[CriteriaOutcome | None, AnalysisJob | None]:
        with psycopg.connect(self._dsn, row_factory=dict_row) as connection:
            row = connection.execute(
                """
                SELECT j.id, j.public_id, j.tenant_id, j.packet_id,
                       p.public_id AS packet_public_id, j.source_packet_version,
                       j.state, j.attempts, j.max_attempts, j.lease_expires_at
                FROM packet.criteria_analysis_jobs j
                JOIN packet.packets p ON p.id=j.packet_id AND p.tenant_id=j.tenant_id
                WHERE j.public_id=%s
                FOR UPDATE OF j
                """,
                (job_public_id,),
            ).fetchone()
            if row is None:
                raise ValueError("criteria analysis job was not found")
            if row["state"] == "READY":
                return CriteriaOutcome.ALREADY_TERMINAL, None
            current_time = connection.execute(
                "SELECT clock_timestamp() AS current_time"
            ).fetchone()
            if current_time is None:
                raise RuntimeError("database clock query failed")
            if (
                row["state"] == "RUNNING"
                and row["lease_expires_at"] is not None
                and row["lease_expires_at"] > current_time["current_time"]
            ):
                return CriteriaOutcome.ALREADY_RUNNING, None
            claimed = connection.execute(
                """
                UPDATE packet.criteria_analysis_jobs
                SET state='RUNNING', attempts=attempts+1,
                    lease_expires_at=clock_timestamp() + interval '3 minutes',
                    last_error_code=NULL, updated_at=clock_timestamp()
                WHERE id=%s RETURNING attempts
                """,
                (row["id"],),
            ).fetchone()
            if claimed is None:
                raise RuntimeError("criteria job claim failed")
            return None, AnalysisJob(
                id=row["id"],
                public_id=str(row["public_id"]),
                tenant_id=row["tenant_id"],
                packet_id=row["packet_id"],
                packet_public_id=str(row["packet_public_id"]),
                source_packet_version=int(row["source_packet_version"]),
                attempts=int(claimed["attempts"]),
                max_attempts=int(row["max_attempts"]),
            )

    def _analyze(self, job: AnalysisJob) -> int:
        with psycopg.connect(self._dsn, row_factory=dict_row) as connection:
            criteria = connection.execute(
                """
                SELECT c.id, c.public_id, c.title, c.keywords
                FROM catalog.rubric_criteria c
                JOIN packet.packets p ON p.rubric_version_id=c.rubric_version_id
                    AND p.tenant_id=c.tenant_id
                WHERE p.id=%s AND p.tenant_id=%s
                ORDER BY c.sort_order
                """,
                (job.packet_id, job.tenant_id),
            ).fetchall()
            chunks = connection.execute(
                """
                SELECT c.id, c.public_id, c.content
                FROM ingestion.evidence_chunks c
                WHERE c.tenant_id=%s AND c.packet_id=%s AND c.indexed_at IS NOT NULL
                ORDER BY c.created_at DESC, c.ordinal
                """,
                (job.tenant_id, job.packet_id),
            ).fetchall()
            if not criteria or not chunks:
                raise ValueError("criteria analysis requires seeded criteria and indexed chunks")

            selected: list[tuple[Any, Any, float, list[str], str]] = []
            for criterion in criteria:
                ranked: list[tuple[float, Any, list[str], str]] = []
                for chunk in chunks:
                    score, matches, stance = _score(str(chunk["content"]), criterion["keywords"])
                    if score > 0:
                        ranked.append((score, chunk, matches, stance))
                ranked.sort(key=lambda item: (-item[0], str(item[1]["public_id"])))
                for score, chunk, matches, stance in ranked[:3]:
                    selected.append((criterion, chunk, score, matches, stance))

            connection.execute(
                """
                UPDATE ingestion.criterion_evidence_mappings
                SET status='SUPERSEDED', updated_at=clock_timestamp()
                WHERE tenant_id=%s AND packet_id=%s AND status='PROPOSED'
                """,
                (job.tenant_id, job.packet_id),
            )
            mapping_ids: list[UUID] = []
            for criterion, chunk, score, matches, stance in selected:
                mapping_id = uuid5(
                    NAMESPACE_URL,
                    f"mapping:{criterion['public_id']}:{chunk['public_id']}",
                )
                mapping_public_id = f"map_{mapping_id.hex}"
                rationale = "Matched rubric terms: " + ", ".join(matches)
                returned = connection.execute(
                    """
                    INSERT INTO ingestion.criterion_evidence_mappings (
                        id, public_id, tenant_id, packet_id, criterion_id, chunk_id,
                        score, stance, rationale, analysis_generation
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (criterion_id, chunk_id) DO UPDATE
                    SET score=EXCLUDED.score, stance=EXCLUDED.stance,
                        rationale=EXCLUDED.rationale,
                        analysis_generation=EXCLUDED.analysis_generation,
                        status=CASE
                            WHEN ingestion.criterion_evidence_mappings.status
                                 IN ('APPROVED','REJECTED')
                            THEN ingestion.criterion_evidence_mappings.status
                            ELSE 'PROPOSED'
                        END,
                        updated_at=clock_timestamp()
                    RETURNING id, status
                    """,
                    (
                        mapping_id,
                        mapping_public_id,
                        job.tenant_id,
                        job.packet_id,
                        criterion["id"],
                        chunk["id"],
                        score,
                        stance,
                        rationale,
                        job.source_packet_version,
                    ),
                ).fetchone()
                if returned is None:
                    raise RuntimeError("mapping upsert failed")
                mapping_ids.append(returned["id"])
                if returned["status"] == "PROPOSED":
                    review_id = uuid5(NAMESPACE_URL, f"review:mapping:{returned['id']}")
                    connection.execute(
                        """
                        INSERT INTO review.review_items (
                            id, public_id, tenant_id, packet_id, item_type, mapping_id
                        ) VALUES (%s, %s, %s, %s, 'EVIDENCE_MAPPING', %s)
                        ON CONFLICT (mapping_id) DO UPDATE
                        SET status=CASE
                                WHEN review.review_items.status='SUPERSEDED' THEN 'PENDING'
                                ELSE review.review_items.status
                            END,
                            updated_at=clock_timestamp()
                        """,
                        (
                            review_id,
                            f"rev_{review_id.hex}",
                            job.tenant_id,
                            job.packet_id,
                            returned["id"],
                        ),
                    )
            connection.execute(
                """
                UPDATE review.review_items ri
                SET status='SUPERSEDED', version=version+1,
                    updated_at=clock_timestamp()
                FROM ingestion.criterion_evidence_mappings m
                WHERE ri.mapping_id=m.id AND m.tenant_id=%s AND m.packet_id=%s
                  AND m.status='SUPERSEDED' AND ri.status='PENDING'
                """,
                (job.tenant_id, job.packet_id),
            )
            connection.execute(
                """
                UPDATE packet.criteria_analysis_jobs
                SET state='READY', lease_expires_at=NULL, completed_at=clock_timestamp(),
                    last_error_code=NULL, updated_at=clock_timestamp()
                WHERE id=%s
                """,
                (job.id,),
            )
            connection.execute(
                """
                UPDATE packet.packets
                SET version=version+1, updated_at=clock_timestamp()
                WHERE tenant_id=%s AND id=%s
                """,
                (job.tenant_id, job.packet_id),
            )
            connection.execute(
                """
                INSERT INTO platform.outbox (
                    tenant_id, aggregate_type, aggregate_id, event_type,
                    payload, correlation_id, topic
                ) VALUES (
                    %s, 'packet', %s, 'criteria.analysis_ready', %s::jsonb, %s, %s
                )
                """,
                (
                    job.tenant_id,
                    job.packet_public_id,
                    json.dumps(
                        {
                            "packet_id": job.packet_public_id,
                            "mapping_count": len(mapping_ids),
                            "source_packet_version": job.source_packet_version,
                        },
                        separators=(",", ":"),
                    ),
                    f"criteria:{job.public_id}",
                    self._settings.kafka_evidence_topic,
                ),
            )
            return len(mapping_ids)

    def _fail(self, job: AnalysisJob, code: str) -> CriteriaOutcome:
        terminal = job.attempts >= job.max_attempts
        retry_delay_seconds = min(300, 5 * (2 ** min(max(job.attempts - 1, 0), 6)))
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                """
                UPDATE packet.criteria_analysis_jobs
                SET state=%s, lease_expires_at=NULL, dispatched_at=NULL,
                    last_error_code=%s,
                    next_attempt_at=clock_timestamp() + (%s * interval '1 second'),
                    completed_at=CASE WHEN %s THEN clock_timestamp() ELSE NULL END,
                    updated_at=clock_timestamp()
                WHERE id=%s
                """,
                (
                    "FAILED" if terminal else "QUEUED",
                    code,
                    retry_delay_seconds,
                    terminal,
                    job.id,
                ),
            )
        return CriteriaOutcome.FAILED if terminal else CriteriaOutcome.RETRY

    def analyze(self, job_public_id: str) -> CriteriaOutcome:
        early, job = self._claim(job_public_id)
        if early is not None:
            return early
        if job is None:
            raise RuntimeError("claimed criteria job was not materialized")
        try:
            self._analyze(job)
            return CriteriaOutcome.READY
        except Exception as exc:
            code = f"CRITERIA_{type(exc).__name__.upper()}"[:100]
            return self._fail(job, code)
