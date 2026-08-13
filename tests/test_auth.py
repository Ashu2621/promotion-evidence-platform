import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from promotion_gateway import auth
from promotion_gateway.auth import (
    _context_for_persona,
    _decode_oidc_token,
    _issue_session,
    _read_session,
)
from promotion_gateway.config import Settings
from promotion_gateway.errors import ApiError
from pydantic import SecretStr


def test_signed_demo_session_rejects_tampering() -> None:
    settings = Settings(
        app_env="test",
        demo_auth_secret=SecretStr("a-test-secret-that-is-long-enough"),
    )
    token = _issue_session(_context_for_persona("employee"), settings)
    encoded, signature = token.split(".", 1)
    replacement = "A" if signature[-1] != "A" else "B"

    with pytest.raises(ApiError) as error:
        _read_session(f"{encoded}.{signature[:-1]}{replacement}", settings)

    assert error.value.code == "INVALID_SESSION"


def test_reviewer_session_has_read_only_packet_scope() -> None:
    settings = Settings(
        app_env="test",
        demo_auth_secret=SecretStr("a-test-secret-that-is-long-enough"),
        demo_session_ttl_seconds=300,
    )
    token = _issue_session(_context_for_persona("reviewer"), settings)

    context = _read_session(token, settings)

    assert context.persona == "reviewer"
    assert "packets:write" not in context.scopes


def test_oidc_token_requires_fixed_algorithm_issuer_and_audience(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private_key = rsa.generate_private_key(public_exponent=65_537, key_size=2_048)

    class SigningKey:
        key = private_key.public_key()

    class JwksClient:
        def get_signing_key_from_jwt(self, _token: str) -> SigningKey:
            return SigningKey()

    monkeypatch.setattr(auth, "_jwks_client", lambda _url, _timeout: JwksClient())
    settings = Settings(
        app_env="test",
        oidc_issuer="https://identity.example.test",
        oidc_audience="promotion-api",
        oidc_jwks_url="https://identity.example.test/.well-known/jwks.json",
    )
    token = jwt.encode(
        {
            "iss": settings.oidc_issuer,
            "aud": settings.oidc_audience,
            "sub": "subject-123",
            "promotion_tenant": "ten_promotion_demo",
            "exp": int(time.time()) + 300,
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "key-1"},
    )

    payload = _decode_oidc_token(token, settings)

    assert payload["sub"] == "subject-123"
    with pytest.raises(jwt.InvalidAudienceError):
        _decode_oidc_token(token, settings.model_copy(update={"oidc_audience": "wrong"}))
