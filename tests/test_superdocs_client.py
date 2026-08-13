import base64
import json

import httpx
import pytest

from superdocs_client import (
    ApprovalDecision,
    AsyncEditRequest,
    ExportFormat,
    SuperDocsClient,
    SuperDocsError,
)


@pytest.mark.asyncio
async def test_list_sessions_uses_backend_bearer_header() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer sk_test"
        assert request.url.path == "/v1/sessions"
        return httpx.Response(200, json={"sessions": []})

    async with SuperDocsClient(
        api_key="sk_test",
        transport=httpx.MockTransport(handler),
    ) as client:
        payload = await client.list_sessions()

    assert payload == {"sessions": []}


@pytest.mark.asyncio
async def test_start_async_edit_forces_safe_defaults() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert request.url.path == "/v1/chat/async"
        assert payload["approval_mode"] == "ask_every_time"
        assert payload["response_mode"] == "compact"
        assert payload["cross_session_memory"] is False
        assert payload["cross_session_search"] is False
        return httpx.Response(202, json={"job_id": "job-1", "status": "pending"})

    async with SuperDocsClient(
        api_key="sk_test",
        transport=httpx.MockTransport(handler),
    ) as client:
        job = await client.start_async_edit(
            AsyncEditRequest(
                session_id="promotion.dev.tenant.packet",
                document_id="document-1",
                message="Update only the approved target section.",
            )
        )

    assert job.job_id == "job-1"


@pytest.mark.asyncio
async def test_mixed_decisions_include_required_top_level_approved() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert request.url.path == "/v1/chat/session-1/approve"
        assert payload == {
            "job_id": "job-1",
            "approved": True,
            "changes": [
                {"change_id": "change-a", "approved": True},
                {
                    "change_id": "change-b",
                    "approved": False,
                    "feedback": "Missing evidence",
                },
            ],
        }
        return httpx.Response(200, json={"status": "in_progress"})

    async with SuperDocsClient(
        api_key="sk_test",
        transport=httpx.MockTransport(handler),
    ) as client:
        response = await client.submit_decisions(
            session_id="session-1",
            job_id="job-1",
            decisions=[
                ApprovalDecision(change_id="change-a", approved=True),
                ApprovalDecision(
                    change_id="change-b",
                    approved=False,
                    feedback="Missing evidence",
                ),
            ],
        )

    assert response["status"] == "in_progress"


@pytest.mark.asyncio
async def test_rate_limit_is_retryable_and_honors_retry_after() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(429, headers={"Retry-After": "12"}, text="slow down")
    )

    async with SuperDocsClient(api_key="sk_test", transport=transport) as client:
        with pytest.raises(SuperDocsError) as error:
            await client.list_sessions()

    assert error.value.code == "SUPERDOCS_RATE_LIMITED"
    assert error.value.retryable is True
    assert error.value.retry_after_seconds == 12


@pytest.mark.asyncio
async def test_export_decodes_warnings_and_sanitizes_filename() -> None:
    warning = base64.b64encode(json.dumps([{"code": "IMAGE_FALLBACK"}]).encode()).decode()
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=b"document-bytes",
            headers={
                "Content-Type": (
                    "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document"
                ),
                "Content-Disposition": 'attachment; filename="../packet.docx"',
                "X-Export-Warnings": warning,
            },
        )
    )

    async with SuperDocsClient(api_key="sk_test", transport=transport) as client:
        exported = await client.export_document(
            export_format=ExportFormat.DOCX,
            session_id="session-1",
        )

    assert exported.filename == "packet.docx"
    assert exported.warnings == ({"code": "IMAGE_FALLBACK"},)
    assert exported.content == b"document-bytes"


def test_rejects_bearer_prefix_to_prevent_double_prefix() -> None:
    with pytest.raises(ValueError, match="without the Bearer prefix"):
        SuperDocsClient(api_key="Bearer sk_test")
