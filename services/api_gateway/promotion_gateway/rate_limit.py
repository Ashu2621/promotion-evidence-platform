import asyncio
import hashlib
import logging
import time
from typing import Any

from redis.asyncio import Redis
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from promotion_gateway.config import Settings

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_DEGRADED_UNTIL = 0.0


def rate_limit_backend_status() -> str:
    return "degraded_local_fallback" if time.monotonic() < _DEGRADED_UNTIL else "distributed"


def _is_guarded_request(scope: Scope) -> bool:
    method = str(scope.get("method", ""))
    if method in _MUTATING_METHODS:
        return True
    path = str(scope.get("path", ""))
    return method == "GET" and (path.endswith("/evidence/search") or "/exports/" in path)


class RateLimitMiddleware:
    """Distributed fixed-window protection for mutating API requests."""

    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        self.app = app
        self._enabled = settings.rate_limit_enabled
        self._limit = settings.rate_limit_mutations_per_minute
        self._session_cookie_name = settings.session_cookie_name
        self._redis: Redis | None = None
        self._redis_url = settings.redis_url.get_secret_value()
        self._logger = logging.getLogger("promotion.rate_limit")
        self._local_counts: dict[tuple[int, str], int] = {}
        self._local_lock = asyncio.Lock()

    def _client_keys(self, scope: Scope, window: int) -> tuple[str, ...]:
        request = Request(scope)
        credential = request.headers.get("authorization") or request.cookies.get(
            self._session_cookie_name
        )
        client = scope.get("client")
        host = str(client[0]) if client else "unknown"
        ip_digest = hashlib.sha256(host.encode("utf-8")).hexdigest()[:24]
        keys = [f"promotion:rate:mutation:{window}:ip:{ip_digest}"]
        if credential:
            credential_digest = hashlib.sha256(credential.encode("utf-8")).hexdigest()[:24]
            keys.append(f"promotion:rate:mutation:{window}:identity:{credential_digest}")
        return tuple(keys)

    async def _increment(self, keys: tuple[str, ...]) -> int:
        if self._redis is None:
            self._redis = Redis.from_url(
                self._redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=1,
                socket_timeout=1,
            )
        pipeline = self._redis.pipeline(transaction=True)
        for key in keys:
            pipeline.incr(key)
            pipeline.expire(key, 70, nx=True)
        result: list[Any] = await pipeline.execute()
        return max(int(result[index]) for index in range(0, len(result), 2))

    async def _increment_local(self, keys: tuple[str, ...], window: int) -> int:
        async with self._local_lock:
            self._local_counts = {
                key: value for key, value in self._local_counts.items() if key[0] >= window - 1
            }
            values: list[int] = []
            for key in keys:
                compound = (window, key)
                self._local_counts[compound] = self._local_counts.get(compound, 0) + 1
                values.append(self._local_counts[compound])
            return max(values)

    @staticmethod
    def _problem(request_id: str, status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(
            status_code=status,
            media_type="application/problem+json",
            headers={"X-Request-ID": request_id, "Retry-After": "60"},
            content={
                "error": {
                    "code": code,
                    "message": message,
                    "retryable": True,
                    "suggested_action": "retry_later",
                    "request_id": request_id,
                    "details": {},
                }
            },
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            not self._enabled
            or scope.get("type") != "http"
            or not _is_guarded_request(scope)
        ):
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        request_id = getattr(request.state, "request_id", "unknown")
        window = int(time.time()) // 60
        try:
            count = await self._increment(self._client_keys(scope, window))
        except Exception:
            global _DEGRADED_UNTIL
            _DEGRADED_UNTIL = time.monotonic() + 70
            self._logger.exception(
                "rate-limit backend unavailable",
                extra={"event": "rate_limit_backend_unavailable", "request_id": request_id},
            )
            count = await self._increment_local(self._client_keys(scope, window), window)
        if count > self._limit:
            response = self._problem(
                request_id,
                429,
                "RATE_LIMIT_EXCEEDED",
                "Too many mutating requests were submitted.",
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
