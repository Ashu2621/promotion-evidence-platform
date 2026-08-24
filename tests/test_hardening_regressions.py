import json
import logging
import sys
from datetime import UTC, datetime

import httpx
import pytest
from promotion_gateway.app import create_app
from promotion_gateway.config import get_settings
from promotion_gateway.cursor import CursorCodec, PacketCursor
from promotion_gateway.errors import ApiError
from promotion_gateway.observability import JsonFormatter
from promotion_gateway.rate_limit import RateLimitMiddleware, rate_limit_backend_status
from promotion_gateway.superdocs import _pending_changes


def test_cursor_expires_and_rejects_weak_signing_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="24 bytes"):
        CursorCodec("short")

    monkeypatch.setattr("promotion_gateway.cursor.time.time", lambda: 1_000)
    codec = CursorCodec("cursor-signing-secret-with-32-bytes", ttl_seconds=60)
    encoded = codec.encode(PacketCursor(datetime.now(UTC), "pkt_cursor_test"))
    monkeypatch.setattr("promotion_gateway.cursor.time.time", lambda: 1_061)
    with pytest.raises(ApiError, match="invalid or expired"):
        codec.decode(encoded)


def test_provider_noop_changes_are_removed_before_review() -> None:
    changes = _pending_changes(
        {
            "pending_changes": [
                {
                    "change_id": "noop",
                    "operation": "edit",
                    "old_html": "<p>Unchanged</p>",
                    "new_html": "  <p>Unchanged</p>  ",
                },
                {
                    "change_id": "material",
                    "operation": "edit",
                    "old_html": "<p>Before</p>",
                    "new_html": "<p>After</p>",
                    "explanation": "Material wording update.",
                },
            ]
        },
        [],
    )

    assert [change["change_id"] for change in changes] == ["material"]
    assert changes[0]["explanation"] == "Material wording update."


def test_json_logs_keep_traceback() -> None:
    try:
        raise RuntimeError("trace-test")
    except RuntimeError:
        record = logging.LogRecord(
            "test", logging.ERROR, __file__, 1, "failed", (), exc_info=sys.exc_info()
        )
    payload = json.loads(JsonFormatter().format(record))

    assert payload["exception"] == "RuntimeError"
    assert "RuntimeError: trace-test" in payload["traceback"]


@pytest.mark.asyncio
async def test_cookie_authenticated_browser_request_without_origin_fails_closed() -> None:
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
        response = await client.post(
            "/api/v1/auth/demo/session",
            json={"persona": "employee"},
            headers={"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors"},
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"


@pytest.mark.asyncio
async def test_rate_limit_degrades_to_bounded_local_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unavailable(*_: object) -> int:
        raise ConnectionError("redis unavailable")

    monkeypatch.setattr(RateLimitMiddleware, "_increment", unavailable)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/auth/demo/session", json={"persona": "employee"}
        )

    assert response.status_code == 200
    assert rate_limit_backend_status() == "degraded_local_fallback"
    get_settings.cache_clear()
