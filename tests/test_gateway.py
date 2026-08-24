import httpx
import pytest
from fastapi import Request
from promotion_gateway.app import create_app
from promotion_gateway.config import get_settings


@pytest.mark.asyncio
async def test_health_and_request_id() -> None:
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/api/v1/health",
            headers={"X-Request-ID": "request-1234"},
        )

    assert response.status_code == 200
    assert response.headers["x-request-id"] == "request-1234"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-security-policy"].startswith("default-src 'none'")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_invalid_request_id_is_replaced() -> None:
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health", headers={"X-Request-ID": "bad id"})

    assert response.status_code == 200
    assert response.headers["x-request-id"].startswith("req_")


@pytest.mark.asyncio
async def test_superdocs_status_never_returns_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERDOCS_API_KEY", "sk_test_secret")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/integrations/superdocs/status")

    assert response.status_code == 200
    assert response.json() == {
        "provider": "superdocs",
        "configured": True,
        "mode": "backend_only",
    }
    assert "sk_test_secret" not in response.text
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_metrics_require_configured_bearer_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "metrics-test-token-that-is-long-enough"
    monkeypatch.setenv("METRICS_BEARER_TOKEN", secret)
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        denied = await client.get("/internal/metrics")
        accepted = await client.get(
            "/internal/metrics",
            headers={"Authorization": f"Bearer {secret}"},
        )

    assert denied.status_code == 401
    assert accepted.status_code == 200
    assert "promotion_http_requests_total" in accepted.text
    assert secret not in accepted.text
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_metrics_fail_closed_without_configured_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("METRICS_BEARER_TOKEN", "")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/internal/metrics")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "METRICS_AUTHENTICATION_NOT_CONFIGURED"
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_unhandled_errors_keep_envelope_request_id_and_cors() -> None:
    get_settings.cache_clear()
    app = create_app()

    @app.get("/test/unhandled")
    async def unhandled(_: Request) -> None:
        raise RuntimeError("sensitive internal failure")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/test/unhandled",
            headers={"Origin": "http://127.0.0.1:5173", "X-Request-ID": "request-boom-123"},
        )

    assert response.status_code == 500
    assert response.headers["x-request-id"] == "request-boom-123"
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
    assert response.json() == {
        "error": {
            "code": "INTERNAL_SERVER_ERROR",
            "message": "The server could not complete the request.",
            "retryable": True,
            "suggested_action": "retry_request",
            "request_id": "request-boom-123",
            "details": {},
        }
    }


@pytest.mark.asyncio
async def test_local_docs_alias_and_csp_allow_swagger_assets() -> None:
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", follow_redirects=True
    ) as client:
        response = await client.get("/docs")

    assert response.status_code == 200
    assert "Swagger UI" in response.text
    policy = response.headers["content-security-policy"]
    assert "script-src https://cdn.jsdelivr.net 'unsafe-inline'" in policy
    assert "connect-src 'self'" in policy
    assert "img-src data: https://fastapi.tiangolo.com" in policy


@pytest.mark.asyncio
async def test_agent_mcp_exposes_the_complete_machine_gate_surface() -> None:
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        authenticated = await client.post(
            "/api/v1/auth/demo/session", json={"persona": "employee"}
        )
        assert authenticated.status_code == 200
        initialized = await client.post(
            "/api/v1/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        listed = await client.post(
            "/api/v1/mcp",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
    assert initialized.status_code == 200
    assert initialized.json()["result"]["serverInfo"]["name"] == (
        "promotion-evidence-agent"
    )
    names = {tool["name"] for tool in listed.json()["result"]["tools"]}
    assert names == {
        "start_agent_run",
        "get_agent_run",
        "decide_agent_branch",
        "review_agent_items",
        "get_agent_history",
    }
