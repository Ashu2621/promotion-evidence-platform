from collections.abc import Sequence

import psycopg
from promotion_gateway.config import Settings, get_settings

from evidence_worker.celery_app import celery_app


def _database_dsn(settings: Settings) -> str:
    return settings.database_url.get_secret_value().replace(
        "postgresql+psycopg://",
        "postgresql://",
        1,
    )


def enqueue_processing_job(job_public_id: str) -> None:
    celery_app.send_task(
        "evidence.process_artifact",
        args=[job_public_id],
        task_id=job_public_id,
        queue="evidence-processing",
    )


def enqueue_criteria_job(job_public_id: str) -> None:
    celery_app.send_task(
        "criteria.analyze_packet",
        args=[job_public_id],
        task_id=job_public_id,
        queue="criteria-analysis",
    )


def dispatch_pending_jobs(limit: int = 50) -> Sequence[str]:
    settings = get_settings()
    dispatched: list[str] = []
    with psycopg.connect(_database_dsn(settings)) as connection:
        rows = connection.execute(
            """
            SELECT public_id
            FROM ingestion.processing_jobs
            WHERE state='QUEUED' AND next_attempt_at <= clock_timestamp()
              AND (
                    dispatched_at IS NULL
                    OR dispatched_at < clock_timestamp() - interval '30 seconds'
              )
            ORDER BY next_attempt_at, created_at
            FOR UPDATE SKIP LOCKED
            LIMIT %s
            """,
            (limit,),
        ).fetchall()
        for row in rows:
            public_id = str(row[0])
            enqueue_processing_job(public_id)
            connection.execute(
                """
                UPDATE ingestion.processing_jobs
                SET dispatched_at=clock_timestamp(), updated_at=clock_timestamp()
                WHERE public_id=%s AND state='QUEUED'
                """,
                (public_id,),
            )
            dispatched.append(public_id)
    return dispatched


def dispatch_pending_criteria_jobs(limit: int = 50) -> Sequence[str]:
    settings = get_settings()
    dispatched: list[str] = []
    with psycopg.connect(_database_dsn(settings)) as connection:
        rows = connection.execute(
            """
            SELECT public_id
            FROM packet.criteria_analysis_jobs
            WHERE state='QUEUED' AND next_attempt_at <= clock_timestamp()
              AND (
                    dispatched_at IS NULL
                    OR dispatched_at < clock_timestamp() - interval '30 seconds'
              )
            ORDER BY next_attempt_at, created_at
            FOR UPDATE SKIP LOCKED
            LIMIT %s
            """,
            (limit,),
        ).fetchall()
        for row in rows:
            public_id = str(row[0])
            enqueue_criteria_job(public_id)
            connection.execute(
                """
                UPDATE packet.criteria_analysis_jobs
                SET dispatched_at=clock_timestamp(), updated_at=clock_timestamp()
                WHERE public_id=%s AND state='QUEUED'
                """,
                (public_id,),
            )
            dispatched.append(public_id)
    return dispatched
