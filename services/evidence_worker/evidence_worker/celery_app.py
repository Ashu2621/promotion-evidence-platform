from celery import Celery
from promotion_gateway.config import get_settings

settings = get_settings()
broker_url = settings.redis_url.get_secret_value()

celery_app = Celery(
    "promotion-evidence-worker",
    broker=broker_url,
    backend=broker_url,
    include=["evidence_worker.tasks"],
)
celery_app.conf.update(
    accept_content=["json"],
    task_serializer="json",
    result_serializer="json",
    task_default_queue="evidence-processing",
    task_routes={
        "criteria.analyze_packet": {"queue": "criteria-analysis"},
        "evidence.process_artifact": {"queue": "evidence-processing"},
    },
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_track_started=True,
    task_time_limit=300,
    task_soft_time_limit=270,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "publish-transactional-outbox": {
            "task": "events.publish_outbox",
            "schedule": 5.0,
        },
        "recover-undispatched-evidence-jobs": {
            "task": "evidence.dispatch_pending",
            "schedule": 15.0,
        }
    },
)
