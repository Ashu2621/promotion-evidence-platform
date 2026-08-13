from typing import Any

from celery import Task
from promotion_gateway.config import get_settings

from evidence_worker.celery_app import celery_app
from evidence_worker.criteria import CriteriaAnalyzer, CriteriaOutcome
from evidence_worker.dispatch import dispatch_pending_criteria_jobs, dispatch_pending_jobs
from evidence_worker.events import OutboxPublisher
from evidence_worker.models import ProcessingOutcome
from evidence_worker.processing import EvidenceProcessor


@celery_app.task(bind=True, name="evidence.process_artifact")
def process_artifact(self: Task, job_public_id: str) -> str:
    outcome = EvidenceProcessor().process(job_public_id)
    if outcome is ProcessingOutcome.RETRY:
        raise self.retry(
            countdown=15,
            max_retries=get_settings().processing_max_attempts - 1,
        )
    return outcome.value


@celery_app.task(name="evidence.dispatch_pending")
def dispatch_pending() -> dict[str, Any]:
    job_ids = list(dispatch_pending_jobs())
    criteria_job_ids = list(dispatch_pending_criteria_jobs())
    return {
        "dispatched": len(job_ids) + len(criteria_job_ids),
        "job_ids": job_ids,
        "criteria_job_ids": criteria_job_ids,
    }


@celery_app.task(bind=True, name="criteria.analyze_packet")
def analyze_packet_criteria(self: Task, job_public_id: str) -> str:
    outcome = CriteriaAnalyzer().analyze(job_public_id)
    if outcome is CriteriaOutcome.RETRY:
        raise self.retry(
            countdown=15,
            max_retries=get_settings().processing_max_attempts - 1,
        )
    return outcome.value


@celery_app.task(name="events.publish_outbox")
def publish_outbox() -> dict[str, int]:
    return {"published": OutboxPublisher().publish_batch()}
