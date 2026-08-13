import base64
import hmac
import json
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Literal, cast
from uuid import UUID

import anyio
import jwt
from fastapi import APIRouter, Depends, Header, Request, Response, params
from jwt import InvalidTokenError, PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from promotion_gateway.config import Settings, get_settings
from promotion_gateway.database import get_session
from promotion_gateway.errors import ApiError

router = APIRouter(prefix="/auth", tags=["Authentication"])

DEMO_TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
DEMO_EMPLOYEE_ID = UUID("22222222-2222-4222-8222-222222222222")
DEMO_REVIEWER_ID = UUID("33333333-3333-4333-8333-333333333333")

_PERSONAS: dict[str, tuple[UUID, frozenset[str], str]] = {
    "employee": (
        DEMO_EMPLOYEE_ID,
        frozenset(
            {
                "packets:read",
                "packets:write",
                "artifacts:read",
                "artifacts:write",
                "reviews:read",
            }
        ),
        "Avery Employee",
    ),
    "reviewer": (
        DEMO_REVIEWER_ID,
        frozenset({"packets:read", "artifacts:read", "reviews:read", "reviews:decide"}),
        "Riley Reviewer",
    ),
}


@dataclass(frozen=True, slots=True)
class AuthContext:
    tenant_id: UUID
    actor_id: UUID
    persona: str
    display_name: str
    scopes: frozenset[str]
    expires_in_seconds: int = 0


class DemoSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona: Literal["employee", "reviewer"] = "employee"


class SessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona: str
    display_name: str
    scopes: list[str]
    expires_in_seconds: int


def _encode_part(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode_part(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _issue_session(context: AuthContext, settings: Settings) -> str:
    secret = settings.demo_auth_secret.get_secret_value().encode("utf-8")
    if len(secret) < 24:
        raise ApiError(
            status_code=503,
            code="DEMO_AUTH_NOT_CONFIGURED",
            message="Local demo authentication is not safely configured.",
        )
    payload = {
        "v": 1,
        "tid": str(context.tenant_id),
        "aid": str(context.actor_id),
        "persona": context.persona,
        "scopes": sorted(context.scopes),
        "exp": int(time.time()) + settings.demo_session_ttl_seconds,
    }
    encoded = _encode_part(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = _encode_part(hmac.digest(secret, encoded.encode("ascii"), "sha256"))
    return f"{encoded}.{signature}"


def _read_session(token: str, settings: Settings) -> AuthContext:
    if len(settings.demo_auth_secret.get_secret_value().encode("utf-8")) < 24:
        raise ApiError(
            status_code=503,
            code="DEMO_AUTH_NOT_CONFIGURED",
            message="Local demo authentication is not safely configured.",
        )
    try:
        encoded, supplied_signature = token.split(".", 1)
        secret = settings.demo_auth_secret.get_secret_value().encode("utf-8")
        expected_signature = _encode_part(hmac.digest(secret, encoded.encode("ascii"), "sha256"))
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise ValueError("signature mismatch")
        payload = json.loads(_decode_part(encoded))
        if payload.get("v") != 1 or int(payload["exp"]) <= int(time.time()):
            raise ValueError("expired or invalid version")
        persona = str(payload["persona"])
        actor_id, allowed_scopes, display_name = _PERSONAS[persona]
        token_scopes = frozenset(str(scope) for scope in payload["scopes"])
        if UUID(str(payload["tid"])) != DEMO_TENANT_ID:
            raise ValueError("tenant mismatch")
        if UUID(str(payload["aid"])) != actor_id or not token_scopes.issubset(allowed_scopes):
            raise ValueError("actor mismatch")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ApiError(
            status_code=401,
            code="INVALID_SESSION",
            message="Authentication is required or the session is invalid.",
            suggested_action="start_demo_session",
        ) from exc
    return AuthContext(
        tenant_id=DEMO_TENANT_ID,
        actor_id=actor_id,
        persona=persona,
        display_name=display_name,
        scopes=token_scopes,
        expires_in_seconds=max(0, int(payload["exp"]) - int(time.time())),
    )


def _context_for_persona(persona: str) -> AuthContext:
    actor_id, scopes, display_name = _PERSONAS[persona]
    return AuthContext(DEMO_TENANT_ID, actor_id, persona, display_name, scopes)


@lru_cache(maxsize=8)
def _jwks_client(url: str, timeout: float) -> PyJWKClient:
    return PyJWKClient(url, cache_keys=True, lifespan=300, timeout=timeout)


def _decode_oidc_token(token: str, settings: Settings) -> dict[str, Any]:
    client = _jwks_client(settings.oidc_jwks_url, settings.oidc_jwks_timeout_seconds)
    signing_key = client.get_signing_key_from_jwt(token)
    payload: dict[str, Any] = jwt.decode(
        token,
        key=signing_key.key,
        algorithms=list(settings.oidc_allowed_algorithms),
        audience=settings.oidc_audience,
        issuer=settings.oidc_issuer,
        leeway=settings.oidc_clock_skew_seconds,
        options={"require": ["aud", "exp", "iss", "sub"]},
    )
    return payload


async def _read_oidc_context(
    token: str,
    settings: Settings,
    session: AsyncSession,
) -> AuthContext:
    if not settings.oidc_configured:
        raise ApiError(
            status_code=503,
            code="OIDC_NOT_CONFIGURED",
            message="Production authentication is not configured.",
        )
    if not token or len(token) > 16_384:
        raise ApiError(
            status_code=401,
            code="INVALID_ACCESS_TOKEN",
            message="Access token is invalid.",
        )
    try:
        payload = await anyio.to_thread.run_sync(_decode_oidc_token, token, settings)
        issuer = str(payload["iss"])
        subject = str(payload["sub"])
        tenant_public_id = str(payload[settings.oidc_tenant_claim])
        expires_at = int(payload["exp"])
    except PyJWKClientConnectionError as exc:
        raise ApiError(
            status_code=503,
            code="IDENTITY_PROVIDER_UNAVAILABLE",
            message="The identity provider is temporarily unavailable.",
            retryable=True,
        ) from exc
    except (InvalidTokenError, PyJWKClientError, KeyError, TypeError, ValueError) as exc:
        raise ApiError(
            status_code=401,
            code="INVALID_ACCESS_TOKEN",
            message="Access token is invalid or expired.",
        ) from exc

    row = (
        await session.execute(
            text(
                """
                SELECT u.id, u.tenant_id, u.persona, u.display_name,
                       coalesce(array_agg(s.scope ORDER BY s.scope)
                           FILTER (WHERE s.scope IS NOT NULL), ARRAY[]::text[]) AS scopes
                FROM identity.users u
                JOIN identity.tenants t ON t.id=u.tenant_id
                LEFT JOIN identity.user_scopes s
                    ON s.tenant_id=u.tenant_id AND s.user_id=u.id
                WHERE u.oidc_issuer=:issuer AND u.oidc_subject=:subject
                  AND t.public_id=:tenant AND u.status='ACTIVE'
                GROUP BY u.id, u.tenant_id, u.persona, u.display_name
                """
            ),
            {"issuer": issuer, "subject": subject, "tenant": tenant_public_id},
        )
    ).mappings().one_or_none()
    if row is None:
        raise ApiError(
            status_code=403,
            code="IDENTITY_NOT_PROVISIONED",
            message="The authenticated identity is not provisioned for this tenant.",
        )
    return AuthContext(
        tenant_id=row["tenant_id"],
        actor_id=row["id"],
        persona=str(row["persona"]),
        display_name=str(row["display_name"]),
        scopes=frozenset(str(scope) for scope in row["scopes"]),
        expires_in_seconds=max(0, expires_at - int(time.time())),
    )


@router.post("/demo/session", response_model=SessionResponse, operation_id="createDemoSession")
async def create_demo_session(
    request: DemoSessionRequest,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
) -> SessionResponse:
    if not settings.demo_auth_enabled or settings.app_env not in {"local", "test"}:
        raise ApiError(
            status_code=404,
            code="DEMO_AUTH_DISABLED",
            message="Demo authentication is not available.",
        )
    context = _context_for_persona(request.persona)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=_issue_session(context, settings),
        max_age=settings.demo_session_ttl_seconds,
        httponly=True,
        secure=settings.app_env == "production",
        samesite="lax",
        path="/api/v1",
    )
    return SessionResponse(
        persona=context.persona,
        display_name=context.display_name,
        scopes=sorted(context.scopes),
        expires_in_seconds=settings.demo_session_ttl_seconds,
    )


async def get_auth_context(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> AuthContext:
    if authorization is not None:
        scheme, separator, token = authorization.partition(" ")
        if separator != " " or scheme.lower() != "bearer":
            raise ApiError(
                status_code=401,
                code="INVALID_AUTHORIZATION_HEADER",
                message="A Bearer access token is required.",
            )
        return await _read_oidc_context(token.strip(), settings, session)
    if settings.app_env in {"local", "test"} and settings.demo_auth_enabled:
        promotion_session = request.cookies.get(settings.session_cookie_name)
        if promotion_session is None:
            raise ApiError(
                status_code=401,
                code="AUTHENTICATION_REQUIRED",
                message="Authentication is required.",
                suggested_action="start_demo_session",
            )
        return _read_session(promotion_session, settings)
    raise ApiError(
        status_code=401,
        code="AUTHENTICATION_REQUIRED",
        message="Authentication is required.",
    )


def require_scopes(*required: str) -> params.Depends:
    async def authorize(
        context: Annotated[AuthContext, Depends(get_auth_context)],
    ) -> AuthContext:
        if not set(required).issubset(context.scopes):
            raise ApiError(
                status_code=403,
                code="INSUFFICIENT_SCOPE",
                message="The authenticated actor lacks the required permission.",
            )
        return context

    return cast(params.Depends, Depends(authorize))


@router.get("/me", response_model=SessionResponse, operation_id="getCurrentSession")
async def get_current_session(
    context: Annotated[AuthContext, Depends(get_auth_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SessionResponse:
    return SessionResponse(
        persona=context.persona,
        display_name=context.display_name,
        scopes=sorted(context.scopes),
        expires_in_seconds=max(0, context.expires_in_seconds),
    )
