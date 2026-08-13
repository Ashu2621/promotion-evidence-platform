import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from promotion_gateway.config import Settings, get_settings
from promotion_gateway.errors import ApiError

router = APIRouter(tags=["Operations"])


@router.get("/internal/metrics", include_in_schema=False)
async def metrics(
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    if not settings.metrics_enabled:
        raise ApiError(status_code=404, code="METRICS_DISABLED", message="Metrics are disabled.")
    expected = settings.metrics_bearer_token.get_secret_value()
    if not expected:
        raise ApiError(
            status_code=503,
            code="METRICS_AUTHENTICATION_NOT_CONFIGURED",
            message="Metrics authentication is not configured.",
        )
    scheme, separator, supplied = (authorization or "").partition(" ")
    if separator != " " or scheme.lower() != "bearer" or not hmac.compare_digest(
        supplied, expected
    ):
        raise ApiError(
            status_code=401,
            code="METRICS_AUTHENTICATION_REQUIRED",
            message="Metrics authentication is required.",
        )
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
