import base64
import json
import socket
from pathlib import Path

import httpx
import pytest

from superdocs_client import (
    ApprovalDecision,
    AsyncEditRequest,
    ExportFormat,
    SuperDocsError,
    SuperDocsMcpClient,
)


@pytest.mark.asyncio
async def test_mcp_health_uses_header_and_structured_content() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.superdocs.app/mcp/"
        assert request.headers["authorization"] == "Bearer sk_test"
        assert "text/event-stream" in request.headers["accept"]
        body = json.loads(request.content)
        assert body["method"] == "tools/call"
        assert body["params"] == {"name": "health", "arguments": {}}
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {
                    "content": [{"type": "text", "text": '{"status":"healthy"}'}],
                    "structuredContent": {"status": "healthy"},
                    "isError": False,
                },
            },
        )

    async with SuperDocsMcpClient(
        api_key="sk_test",
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.health()

    assert result == {"status": "healthy"}


@pytest.mark.asyncio
async def test_mcp_tool_error_fails_closed() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "result": {
                    "content": [{"type": "text", "text": "invalid session"}],
                    "isError": True,
                },
            },
        )
    )
    async with SuperDocsMcpClient(api_key="sk_test", transport=transport) as client:
        with pytest.raises(SuperDocsError) as error:
            await client.call_tool("get_job", {"job_id": "missing"})

    assert error.value.code == "SUPERDOCS_MCP_TOOL_ERROR"
    assert "invalid session" in error.value.message


def test_mcp_rejects_bearer_prefix() -> None:
    with pytest.raises(ValueError, match="without the Bearer prefix"):
        SuperDocsMcpClient(api_key="Bearer sk_test")


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://127.0.0.1/mcp/",
        "https://[::1]/mcp/",
        "https://metadata.internal/mcp/",
        "https://user:password@api.superdocs.app/mcp/",
        "https://api.superdocs.app:8443/mcp/",
    ],
)
def test_mcp_rejects_unsafe_external_endpoint(endpoint: str) -> None:
    with pytest.raises(SuperDocsError, match=r"unsafe|non-public"):
        SuperDocsMcpClient(
            api_key="sk_test",
            endpoint=endpoint,
            transport=httpx.MockTransport(lambda request: httpx.Response(200)),
        )


@pytest.mark.asyncio
async def test_external_request_is_pinned_to_the_validated_public_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "superdocs_client.mcp.socket.getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
        ],
    )
    async with SuperDocsMcpClient(api_key="sk_test") as client:
        target, headers, extensions = await client._external_request_target(
            "https://uploads.example.com/object?signature=abc"
        )

    assert target == "https://1.1.1.1/object?signature=abc"
    assert headers == {"Host": "uploads.example.com"}
    assert extensions == {"sni_hostname": "uploads.example.com"}


@pytest.mark.asyncio
async def test_external_request_rejects_mixed_public_private_dns_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "superdocs_client.mcp.socket.getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
        ],
    )
    async with SuperDocsMcpClient(api_key="sk_test") as client:
        with pytest.raises(SuperDocsError) as error:
            await client._external_request_target("https://uploads.example.com/object")

    assert error.value.code == "SUPERDOCS_MCP_UNSAFE_URL"


@pytest.mark.asyncio
async def test_mcp_rejects_private_provider_download_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {
                    "content": [],
                    "structuredContent": {"download_url": "https://169.254.169.254/latest"},
                    "isError": False,
                },
            },
        )

    async with SuperDocsMcpClient(
        api_key="sk_test", transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(SuperDocsError) as error:
            await client.export_document(
                export_format=ExportFormat.DOCX,
                session_id="session-1",
            )

    assert error.value.code == "SUPERDOCS_MCP_UNSAFE_URL"


@pytest.mark.asyncio
async def test_mcp_upload_edit_and_mixed_review_contract() -> None:
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        tool = body["params"]["name"]
        arguments = body["params"]["arguments"]
        methods.append(tool)
        if tool == "upload_document_base64":
            assert base64.b64decode(arguments["file_base64"]) == b"<h1>Packet</h1>"
            payload = {"session_id": "session-1", "version_id": "version-1"}
        elif tool == "chat_async":
            assert "document_id" not in arguments
            assert arguments["approval_mode"] == "ask_every_time"
            payload = {"job_id": "job-1", "status": "pending"}
        elif tool == "approve_change":
            assert arguments["approved"] is True
            assert arguments["changes"] == [
                {"change_id": "one", "approved": True},
                {"change_id": "two", "approved": False, "feedback": "unsupported"},
            ]
            payload = {"status": "ok"}
        else:
            raise AssertionError(tool)
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"content": [], "structuredContent": payload, "isError": False},
            },
        )

    async with SuperDocsMcpClient(
        api_key="sk_test", transport=httpx.MockTransport(handler)
    ) as client:
        await client.upload_document_bytes(
            filename="packet.html", content=b"<h1>Packet</h1>", session_id="session-1"
        )
        await client.start_async_edit(
            AsyncEditRequest(
                session_id="session-1",
                document_id="session-loaded",
                message="Improve the evidence packet.",
            )
        )
        await client.submit_decisions(
            session_id="session-1",
            job_id="job-1",
            decisions=[
                ApprovalDecision(change_id="one", approved=True),
                ApprovalDecision(change_id="two", approved=False, feedback="unsupported"),
            ],
        )

    assert methods == ["upload_document_base64", "chat_async", "approve_change"]


@pytest.mark.asyncio
async def test_mcp_export_download_does_not_forward_authorization() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.superdocs.app":
            body = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "content": [],
                        "structuredContent": {
                            "download_url": "https://download.example/packet",
                            "filename": "../packet.docx",
                            "warnings": [{"code": "IMAGE_FALLBACK"}],
                        },
                        "isError": False,
                    },
                },
            )
        assert request.url.host == "download.example"
        assert "authorization" not in request.headers
        return httpx.Response(200, content=b"PK-document", headers={"Content-Type": "docx"})

    async with SuperDocsMcpClient(
        api_key="sk_test", transport=httpx.MockTransport(handler)
    ) as client:
        result = await client.export_document(
            export_format=ExportFormat.DOCX,
            session_id="session-1",
            filename="packet",
        )

    assert result.content == b"PK-document"
    assert result.filename == "packet.docx"
    assert result.warnings == ({"code": "IMAGE_FALLBACK"},)


@pytest.mark.asyncio
async def test_large_path_uses_presigned_stream_without_forwarding_key(
    tmp_path: Path,
) -> None:
    source = tmp_path / "large.docx"
    source.write_bytes(b"x" * 110_000)
    methods: list[str] = []
    uploaded = bytearray()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "upload.example":
            assert request.method == "PUT"
            assert "authorization" not in request.headers
            uploaded.extend(await request.aread())
            return httpx.Response(200)
        body = json.loads(await request.aread())
        tool = body["params"]["name"]
        arguments = body["params"]["arguments"]
        methods.append(tool)
        if tool == "request_upload_url":
            assert arguments == {
                "filename": "large.docx",
                "content_type": (
                    "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document"
                ),
                "size_bytes": 110_000,
                "purpose": "document",
            }
            payload = {
                "upload_url": "https://upload.example/signed",
                "upload_id": "upload-1",
            }
        elif tool == "process_uploaded_document":
            assert arguments["upload_id"] == "upload-1"
            assert arguments["parse_mode"] == "document"
            payload = {"session_id": "session-1", "status": "completed"}
        else:
            raise AssertionError(tool)
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"content": [], "structuredContent": payload, "isError": False},
            },
        )

    async with SuperDocsMcpClient(
        api_key="sk_test", transport=httpx.MockTransport(handler)
    ) as client:
        result = await client.upload_document_path(
            path=source,
            session_id="session-1",
            content_type=(
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            ),
        )

    assert result["status"] == "completed"
    assert uploaded == source.read_bytes()
    assert methods == ["request_upload_url", "process_uploaded_document"]
