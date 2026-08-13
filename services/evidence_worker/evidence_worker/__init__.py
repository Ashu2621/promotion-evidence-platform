"""Asynchronous evidence processing worker."""

from evidence_worker.celery_app import celery_app

__all__ = ["celery_app"]
