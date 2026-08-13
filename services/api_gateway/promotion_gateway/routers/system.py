from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from promotion_gateway.config import Settings, get_settings
from promotion_gateway.database import get_session
from promotion_gateway.errors import ApiError

router = APIRouter(tags=["System"])


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    version: str
    time: datetime


class IntegrationStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    configured: bool
    mode: str


@router.get("/health", response_model=HealthResponse, operation_id="getHealth")
async def health() -> HealthResponse:
    return HealthResponse(status="ok", version="0.7.0", time=datetime.now(UTC))


@router.get("/readiness", response_model=HealthResponse, operation_id="getReadiness")
async def readiness(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> HealthResponse:
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:
        raise ApiError(
            status_code=503,
            code="DATABASE_NOT_READY",
            message="The canonical database is not ready.",
            retryable=True,
        ) from exc
    return HealthResponse(status="ready", version="0.7.0", time=datetime.now(UTC))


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
