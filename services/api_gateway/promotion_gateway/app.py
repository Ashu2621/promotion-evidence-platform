from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import RedirectResponse

from promotion_gateway.agent_mcp import router as agent_mcp_router
from promotion_gateway.agent_runs import router as agent_router
from promotion_gateway.artifacts import router as artifact_router
from promotion_gateway.auth import router as auth_router
from promotion_gateway.config import get_settings
from promotion_gateway.database import engine
from promotion_gateway.documents import router as document_router
from promotion_gateway.errors import (
    ApiError,
    api_error_handler,
    unhandled_error_handler,
    validation_error_handler,
)
from promotion_gateway.evidence import router as evidence_router
from promotion_gateway.middleware import (
    OriginGuardMiddleware,
    RequestIdMiddleware,
    SecurityHeadersMiddleware,
    UnhandledExceptionMiddleware,
)
from promotion_gateway.observability import ObservabilityMiddleware, configure_logging
from promotion_gateway.packets import router as packet_router
from promotion_gateway.proof import router as proof_router
from promotion_gateway.rate_limit import RateLimitMiddleware
from promotion_gateway.reviews import router as review_router
from promotion_gateway.routers.metrics import router as metrics_router
from promotion_gateway.routers.system import router as system_router
from promotion_gateway.superdocs import router as superdocs_router
from promotion_gateway.vector_search import close_vector_search_clients
from promotion_gateway.version import __version__


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    close_vector_search_clients()
    await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Promotion Evidence Platform API",
        version=__version__,
        docs_url="/api/docs" if settings.app_env in {"local", "test"} else None,
        openapi_url="/api/openapi.json" if settings.app_env in {"local", "test"} else None,
        lifespan=lifespan,
    )
    # Starlette wraps middleware in reverse registration order. CORS is registered
    # last so even validation, rate-limit and unexpected-error responses carry it.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(
        OriginGuardMiddleware,
        allowed_origins=settings.client_origins,
        session_cookie_name=settings.session_cookie_name,
    )
    app.add_middleware(
        SecurityHeadersMiddleware,
        hsts=settings.app_env == "production",
    )
    app.add_middleware(RateLimitMiddleware, settings=settings)
    app.add_middleware(ObservabilityMiddleware)
    app.add_middleware(UnhandledExceptionMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.client_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "If-Match",
            "X-Request-ID",
        ],
    )
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(
        RequestValidationError,
        validation_error_handler,
    )
    app.add_exception_handler(Exception, unhandled_error_handler)
    if settings.app_env in {"local", "test"}:
        app.add_api_route(
            "/docs",
            lambda: RedirectResponse(url="/api/docs"),
            include_in_schema=False,
        )
    app.include_router(system_router, prefix="/api/v1")
    app.include_router(agent_mcp_router, prefix="/api/v1")
    app.include_router(metrics_router)
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(packet_router, prefix="/api/v1")
    app.include_router(artifact_router, prefix="/api/v1")
    app.include_router(agent_router, prefix="/api/v1")
    app.include_router(proof_router, prefix="/api/v1")
    app.include_router(evidence_router, prefix="/api/v1")
    app.include_router(review_router, prefix="/api/v1")
    app.include_router(document_router, prefix="/api/v1")
    app.include_router(superdocs_router, prefix="/api/v1")
    return app
