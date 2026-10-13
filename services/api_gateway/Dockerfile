FROM python:3.15.0rc3-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app app
COPY pyproject.toml README.md requirements-prod-lock.txt ./
COPY services ./services
COPY packages ./packages
COPY alembic.ini ./
COPY infrastructure/migrations ./infrastructure/migrations
COPY scripts ./scripts
# The service never executes Perl; remove the Debian runtime interpreter only after installation.
RUN --mount=type=cache,target=/root/.cache/pip python -m pip install -r requirements-prod-lock.txt \
    && python -m pip install --no-deps . \
    && python -m pip check \
    && dpkg --purge --force-remove-essential perl-base \
    && find /usr/local/lib/python3.12 -type d -name __pycache__ -prune -exec rm -rf {} +

USER app
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "promotion_gateway.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--no-proxy-headers", "--limit-concurrency", "200", "--backlog", "2048", "--timeout-graceful-shutdown", "25"]
