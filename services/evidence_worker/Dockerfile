FROM python:3.12.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

RUN groupadd --system --gid 10001 worker \
    && useradd --system --uid 10001 --gid worker --home-dir /app worker
COPY pyproject.toml README.md ./
COPY services ./services
COPY packages ./packages
COPY scripts ./scripts
RUN --mount=type=cache,target=/root/.cache/pip python -m pip install . \
    && python -m pip check \
    && find /usr/local/lib/python3.12 -type d -name __pycache__ -prune -exec rm -rf {} +

USER worker
CMD ["python", "-m", "celery", "-A", "evidence_worker.celery_app:celery_app", "worker", "--pool=solo", "--queues=evidence-processing,criteria-analysis", "--loglevel=INFO"]
