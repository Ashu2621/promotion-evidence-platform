import asyncio
import time
from datetime import UTC, datetime
from typing import Annotated

from confluent_kafka import Producer
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from redis.asyncio import Redis
from sqlalchemy import text

from promotion_gateway.config import Settings, get_settings
from promotion_gateway.database import SessionFactory
from promotion_gateway.errors import ApiError
from promotion_gateway.rate_limit import rate_limit_backend_status
from promotion_gateway.storage import get_object_storage
from promotion_gateway.vector_search import get_vector_search
from promotion_gateway.version import __version__

router = APIRouter(tags=["System"])
_READINESS_CACHE_SECONDS = 2.0
_readiness_cache: tuple[float, dict[str, str]] | None = None
_readiness_lock = asyncio.Lock()


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    version: str
    time: datetime


class ReadinessResponse(HealthResponse):
    dependencies: dict[str, str]


class IntegrationStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    configured: bool
    mode: str


@router.get("/health", response_model=HealthResponse, operation_id="getHealth")
async def health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__, time=datetime.now(UTC))


@router.get("/readiness", response_model=ReadinessResponse, operation_id="getReadiness")
async def readiness(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ReadinessResponse:
    global _readiness_cache

    now = time.monotonic()
    if _readiness_cache is not None and now - _readiness_cache[0] < _READINESS_CACHE_SECONDS:
        dependencies = _readiness_cache[1]
        return ReadinessResponse(
            status="ready",
            version=__version__,
            time=datetime.now(UTC),
            dependencies=dependencies | {"rate_limiter": rate_limit_backend_status()},
        )

    async def database_ready() -> None:
        async with SessionFactory() as session:
            await session.execute(text("SELECT 1"))

    async def redis_ready() -> None:
        client = Redis.from_url(
            settings.redis_url.get_secret_value(),
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        try:
            await client.ping()
        finally:
            await client.aclose()

    async def qdrant_ready() -> None:
        await asyncio.to_thread(get_vector_search(settings).ready)

    async def minio_ready() -> None:
        await get_object_storage().ready()

    async def kafka_ready() -> None:
        await asyncio.to_thread(
            lambda: Producer(settings.kafka_client_config).list_topics(timeout=2)
        )

    async with _readiness_lock:
        now = time.monotonic()
        if _readiness_cache is not None and now - _readiness_cache[0] < _READINESS_CACHE_SECONDS:
            dependencies = _readiness_cache[1]
        else:
            checks = {
                "database": database_ready,
                "redis": redis_ready,
                "qdrant": qdrant_ready,
                "object_storage": minio_ready,
                "kafka": kafka_ready,
            }
            for dependency, check in checks.items():
                try:
                    await asyncio.wait_for(check(), timeout=3)
                except Exception as exc:
                    raise ApiError(
                        status_code=503,
                        code="DEPENDENCY_NOT_READY",
                        message="A required platform dependency is not ready.",
                        retryable=True,
                        details={"dependency": dependency},
                    ) from exc
            dependencies = {name: "ready" for name in checks}
            _readiness_cache = (time.monotonic(), dependencies)
    return ReadinessResponse(
        status="ready",
        version=__version__,
        time=datetime.now(UTC),
        dependencies=dependencies | {"rate_limiter": rate_limit_backend_status()},
    )


@router.get(
    "/integrations/superdocs/status",
    response_model=IntegrationStatus,
    operation_id="getSuperDocsConfigurationStatus",
)
async def superdocs_status(
    settings: Annotated[Settings, Depends(get_settings)],
) -> IntegrationStatus:
    return IntegrationStatus(
        provider="superdocs",
        configured=settings.superdocs_configured,
        mode="backend_only",
    )
