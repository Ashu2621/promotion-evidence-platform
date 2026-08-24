FROM python:3.12.14-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 worker \
    && useradd --system --uid 10001 --gid worker --home-dir /app worker
COPY pyproject.toml README.md requirements-prod-lock.txt ./
COPY services ./services
COPY packages ./packages
COPY scripts ./scripts
# The worker never executes Perl; remove the Debian runtime interpreter only after installation.
RUN --mount=type=cache,target=/root/.cache/pip python -m pip install -r requirements-prod-lock.txt \
    && python -m pip install --no-deps . \
    && python -m pip check \
    && dpkg --purge --force-remove-essential perl-base \
    && find /usr/local/lib/python3.12 -type d -name __pycache__ -prune -exec rm -rf {} +

USER worker
CMD ["python", "-m", "celery", "-A", "evidence_worker.celery_app:celery_app", "worker", "--pool=solo", "--queues=evidence-processing,criteria-analysis", "--loglevel=INFO"]
