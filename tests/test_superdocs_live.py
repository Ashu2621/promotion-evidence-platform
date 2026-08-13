import pytest
from promotion_gateway.config import Settings

from superdocs_client import SuperDocsClient, SuperDocsMcpClient


@pytest.mark.live
@pytest.mark.asyncio
async def test_development_key_can_list_sessions() -> None:
    settings = Settings()
    if not settings.superdocs_live_tests:
        pytest.skip("Set SUPERDOCS_LIVE_TESTS=true to enable the external contract test")
    api_key = settings.superdocs_api_key.get_secret_value().strip()
    if not api_key:
        pytest.skip("SUPERDOCS_API_KEY is not configured in this process")

    async with SuperDocsClient(api_key=api_key) as client:
        payload = await client.list_sessions()

    assert isinstance(payload, dict)


@pytest.mark.live
@pytest.mark.asyncio
async def test_development_key_can_discover_mcp_tools() -> None:
    settings = Settings()
    if not settings.superdocs_live_tests:
        pytest.skip("Set SUPERDOCS_LIVE_TESTS=true to enable the external contract test")
    api_key = settings.superdocs_api_key.get_secret_value().strip()
    if not api_key:
        pytest.skip("SUPERDOCS_API_KEY is not configured in this process")

    async with SuperDocsMcpClient(api_key=api_key) as client:
        health = await client.health()
        tools = await client.list_tools()

    assert health["status"] == "healthy"
    names = {str(tool["name"]) for tool in tools}
    assert {
        "upload_document_base64",
        "chat_async",
        "approve_change",
        "export_document",
    }.issubset(names)
