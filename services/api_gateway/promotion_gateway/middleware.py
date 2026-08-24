import re
import uuid
from collections.abc import Sequence

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from promotion_gateway.errors import unhandled_error_handler

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")


class RequestIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        supplied = request.headers.get("x-request-id", "")
        request_id = supplied if _REQUEST_ID_PATTERN.fullmatch(supplied) else f"req_{uuid.uuid4()}"
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        await self.app(scope, receive, send_with_request_id)


class UnhandledExceptionMiddleware:
    """Convert failures from routes and inner middleware into the public error contract."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        response_started = False

        async def track_response(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, track_response)
        except Exception as exc:
            if response_started:
                raise
            request = Request(scope)
            response = await unhandled_error_handler(request, exc)
            await response(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, hsts: bool = False) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                path = str(scope.get("path", ""))
                headers["Content-Security-Policy"] = (
                    "default-src 'none'; "
                    "script-src https://cdn.jsdelivr.net 'unsafe-inline'; "
                    "style-src https://cdn.jsdelivr.net 'unsafe-inline'; "
                    "img-src data: https://fastapi.tiangolo.com; connect-src 'self'; "
                    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
                    if path == "/api/docs"
                    else "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
                    "form-action 'none'"
                )
                headers["Cross-Origin-Resource-Policy"] = "same-site"
                headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                headers["Referrer-Policy"] = "no-referrer"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                if self.hsts:
                    headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
            await send(message)

        await self.app(scope, receive, send_with_security_headers)


class OriginGuardMiddleware:
    def __init__(
        self, app: ASGIApp, *, allowed_origins: Sequence[str], session_cookie_name: str
    ) -> None:
        self.app = app
        self.allowed_origins = frozenset(value.rstrip("/") for value in allowed_origins)
        self.session_cookie_name = session_cookie_name

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
            request = Request(scope)
            origin = request.headers.get("origin")
            cookie_authenticated = self.session_cookie_name in request.cookies
            browser_metadata_present = any(
                header in request.headers for header in ("sec-fetch-site", "sec-fetch-mode")
            )
            if (origin is None and cookie_authenticated and browser_metadata_present) or (
                origin is not None and origin.rstrip("/") not in self.allowed_origins
            ):
                request_id = getattr(request.state, "request_id", "unknown")
                response = JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "code": "ORIGIN_NOT_ALLOWED",
                            "message": "The request origin is not allowed.",
                            "retryable": False,
                            "suggested_action": None,
                            "request_id": request_id,
                            "details": {},
                        }
                    },
                    media_type="application/problem+json",
                    headers={"X-Request-ID": request_id},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
