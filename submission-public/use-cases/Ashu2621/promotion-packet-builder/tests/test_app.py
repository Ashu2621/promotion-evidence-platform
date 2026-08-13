from collections.abc import AsyncIterator
from typing import Any

import app as subject
import httpx
import pytest


class FakeMcp:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((name, arguments))
        if name == "chat_async":
            return {"job_id": "job-test", "status": "pending"}
        if name == "export_document":
            return {"download_url": "https://download.example/export.docx"}
        return {"status": "ok"}


def setup_client() -> tuple[httpx.AsyncClient, FakeMcp]:
    fake = FakeMcp()

    async def override() -> AsyncIterator[FakeMcp]:
        yield fake

    subject.app.dependency_overrides[subject.provider] = override
    transport = httpx.ASGITransport(app=subject.app)
    return httpx.AsyncClient(transport=transport, base_url="http://test"), fake


@pytest.mark.asyncio
async def test_upload_document_attachments_and_optional_template() -> None:
    client, fake = setup_client()
    async with client:
        response = await client.post(
            "/api/upload",
            files=[
                (
                    "primary",
                    (
                        "packet.docx",
                        b"PK synthetic document",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    ),
                ),
                (
                    "evidence",
                    ("review.txt", b"Reduced latency by 42 percent.", "text/plain"),
                ),
            ],
            data={"save_template": "true"},
        )
    assert response.status_code == 200, response.text
    assert [name for name, _ in fake.calls] == [
        "upload_document_base64",
        "upload_template_base64",
        "upload_attachment_base64",
    ]
    assert response.json()["session_id"].startswith("promotion_")


@pytest.mark.asyncio
async def test_edit_and_mixed_review_force_safe_provider_contract() -> None:
    client, fake = setup_client()
    session_id = "promotion_1234567890abcdef"
    async with client:
        edited = await client.post(
            "/api/edit",
            json={
                "session_id": session_id,
                "instruction": "Improve clarity but preserve the measured evidence.",
                "model_tier": "pro",
            },
        )
        edit_arguments = fake.calls[-1][1]
        reviewed = await client.post(
            "/api/review",
            json={
                "session_id": session_id,
                "job_id": "job-test",
                "changes": [
                    {"change_id": "a", "approved": True},
                    {"change_id": "b", "approved": False, "feedback": "Unsupported."},
                ],
            },
        )
    assert edited.status_code == 200
    assert edit_arguments["approval_mode"] == "ask_every_time"
    assert edit_arguments["cross_session_memory"] is False
    assert edit_arguments["cross_session_search"] is False

    assert reviewed.status_code == 200
    arguments = fake.calls[-1][1]
    assert arguments["approved"] is True
    assert [item["approved"] for item in arguments["changes"]] == [True, False]


@pytest.mark.asyncio
async def test_rejection_requires_feedback_and_export_proxies_without_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, fake = setup_client()
    session_id = "promotion_1234567890abcdef"
    async with client:
        invalid = await client.post(
            "/api/review",
            json={
                "session_id": session_id,
                "job_id": "job-test",
                "changes": [{"change_id": "b", "approved": False}],
            },
        )
        assert invalid.status_code == 422

        async def download(url: str) -> bytes:
            assert url == "https://download.example/export.docx"
            return b"PK provider docx"

        monkeypatch.setattr(subject, "download_bytes", download)
        exported = await client.post(
            "/api/export", json={"session_id": session_id, "format": "docx"}
        )
    assert exported.status_code == 200
    assert exported.content == b"PK provider docx"
    assert fake.calls[-1][0] == "export_document"
