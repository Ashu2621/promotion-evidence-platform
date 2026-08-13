import json
import logging
import sys
import time
from datetime import UTC, datetime
from typing import Any

from prometheus_client import Counter, Gauge, Histogram
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HTTP_REQUESTS = Counter(
    "promotion_http_requests_total",
    "HTTP requests processed by the gateway.",
    ("method", "route", "status"),
)
HTTP_DURATION = Histogram(
    "promotion_http_request_duration_seconds",
    "Gateway HTTP request duration in seconds.",
    ("method", "route"),
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
HTTP_IN_PROGRESS = Gauge(
    "promotion_http_requests_in_progress",
    "Gateway HTTP requests currently in progress.",
)


class JsonFormatter(logging.Formatter):
    """One-line structured logs without request bodies, query strings or credentials."""

    _fields = ("request_id", "method", "route", "status", "duration_ms", "event")

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in self._fields:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            exception_type = record.exc_info[0]
            payload["exception"] = exception_type.__name__ if exception_type else "Exception"
            payload["traceback"] = self.formatException(record.exc_info)
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=True)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    for logger_name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(logger_name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True


def _route_label(scope: Scope) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None)
    return str(path) if path else "unmatched"


class ObservabilityMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._logger = logging.getLogger("promotion.http")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status = 500
        HTTP_IN_PROGRESS.inc()

        async def send_observed(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_observed)
        finally:
            duration = time.perf_counter() - started
            method = str(scope.get("method", "UNKNOWN"))
            route = _route_label(scope)
            HTTP_IN_PROGRESS.dec()
            HTTP_REQUESTS.labels(method, route, str(status)).inc()
            HTTP_DURATION.labels(method, route).observe(duration)
            request = Request(scope)
            self._logger.info(
                "request completed",
                extra={
                    "event": "http_request_completed",
                    "request_id": getattr(request.state, "request_id", "unknown"),
                    "method": method,
                    "route": route,
                    "status": status,
                    "duration_ms": round(duration * 1_000, 2),
                },
            )
