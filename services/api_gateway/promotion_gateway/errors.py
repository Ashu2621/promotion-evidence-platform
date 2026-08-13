import logging
from collections.abc import Mapping

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

_logger = logging.getLogger("promotion.errors")


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,80}$")
    message: str = Field(max_length=500)
    retryable: bool = False
    suggested_action: str | None = Field(default=None, max_length=80)
    request_id: str
    details: Mapping[str, str | int | float | bool | None] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorDetail


class ApiError(Exception):
    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        retryable: bool = False,
        suggested_action: str | None = None,
        details: Mapping[str, str | int | float | bool | None] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.suggested_action = suggested_action
        self.details = details or {}


async def api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiError):
        raise exc
    request_id = getattr(request.state, "request_id", "unknown")
    envelope = ErrorEnvelope(
        error=ErrorDetail(
            code=exc.code,
            message=exc.message,
            retryable=exc.retryable,
            suggested_action=exc.suggested_action,
            request_id=request_id,
            details=exc.details,
        )
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=envelope.model_dump(mode="json"),
        media_type="application/problem+json",
        headers={"X-Request-ID": request_id},
    )


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    request_id = getattr(request.state, "request_id", "unknown")
    envelope = ErrorEnvelope(
        error=ErrorDetail(
            code="REQUEST_VALIDATION_FAILED",
            message="The request does not satisfy the API contract.",
            retryable=False,
            suggested_action="correct_request",
            request_id=request_id,
            details={"error_count": len(exc.errors())},
        )
    )
    return JSONResponse(
        status_code=422,
        content=envelope.model_dump(mode="json"),
        media_type="application/problem+json",
        headers={"X-Request-ID": request_id},
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    _logger.exception(
        "unhandled request failure",
        exc_info=exc,
        extra={"event": "unhandled_request_failure", "request_id": request_id},
    )
    envelope = ErrorEnvelope(
        error=ErrorDetail(
            code="INTERNAL_SERVER_ERROR",
            message="The server could not complete the request.",
            retryable=True,
            suggested_action="retry_request",
            request_id=request_id,
        )
    )
    return JSONResponse(
        status_code=500,
        content=envelope.model_dump(mode="json"),
        media_type="application/problem+json",
        headers={"X-Request-ID": request_id},
    )
