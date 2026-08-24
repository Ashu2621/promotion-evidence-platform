import re
import uuid
from types import TracebackType

import httpx
import pytest
from promotion_gateway.app import create_app
from promotion_gateway.config import get_settings
from promotion_gateway.database import SessionFactory
from promotion_gateway.document_rendering import render_html_docx
from promotion_gateway.storage import get_object_storage
from pydantic import SecretStr
from sqlalchemy import text
from superdocs_client.models import JsonObject

from superdocs_client import AsyncEditRequest, AsyncJob, ExportedDocument


class FakeSuperDocsClient:
    source_html = ""
    source_h1 = ""
    updated_h1 = ""
    decided = False

    async def __aenter__(self) -> "FakeSuperDocsClient":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None

    async def start_async_edit(self, request: AsyncEditRequest) -> AsyncJob:
        assert request.document_html is not None
        assert request.approval_mode == "ask_every_time"
        assert request.cross_session_memory is False
        assert request.cross_session_search is False
        FakeSuperDocsClient.source_html = request.document_html
        heading = re.search(r"<h1[^>]*>.*?</h1>", request.document_html)
        assert heading is not None
        FakeSuperDocsClient.source_h1 = heading.group(0)
        FakeSuperDocsClient.updated_h1 = heading.group(0).replace("</h1>", " — Refined</h1>")
        FakeSuperDocsClient.decided = False
        return AsyncJob(job_id="provider-job-phase5", status="pending")

    async def get_job(self, job_id: str) -> AsyncJob:
        assert job_id == "provider-job-phase5"
        change: JsonObject = {
            "change_id": "provider-change-title",
            "operation": "edit",
            "chunk_id": "title",
            "old_html": FakeSuperDocsClient.source_h1,
            "new_html": FakeSuperDocsClient.updated_h1,
            "ai_explanation": "Improved the controlled document title.",
        }
        if not FakeSuperDocsClient.decided:
            return AsyncJob(
                job_id=job_id,
                status="awaiting_approval",
                metadata={"pending_changes": [change]},
            )
        return AsyncJob(
            job_id=job_id,
            status="completed",
            result={
                "response": "The approved change was applied.",
                "document_changes": {
                    "updated_html": None,
                    "changes": [change],
                },
            },
        )

    async def submit_decisions(self, **_: object) -> dict[str, str]:
        FakeSuperDocsClient.decided = True
        return {"status": "in_progress"}

    async def export_document(self, **_: object) -> ExportedDocument:
        revised_html = FakeSuperDocsClient.source_html.replace(
            FakeSuperDocsClient.source_h1, FakeSuperDocsClient.updated_h1
        )
        return ExportedDocument(
            content=render_html_docx(revised_html),
            content_type=(
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            ),
            filename="provider-export.docx",
            warnings=({"code": "STYLE_NORMALIZED", "message": "Style was normalized."},),
        )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_persisted_superdocs_human_review_and_grounded_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from promotion_gateway import documents, superdocs

    monkeypatch.setattr(superdocs, "_provider_client", lambda settings: FakeSuperDocsClient())
    monkeypatch.setattr(documents, "create_provider_client", lambda settings: FakeSuperDocsClient())
    suffix = uuid.uuid4().hex
    packet_id = "pkt_-NP4oOJKe4qmd2dmyfhWYA"
    document_id: str | None = None
    original_document_id: str | None = None
    export_object_key: str | None = None
    settings = get_settings().model_copy(
        update={"superdocs_api_key": SecretStr("synthetic-test-credential")}
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
            current_documents = await client.get(f"/api/v1/packets/{packet_id}/documents")
            assert current_documents.status_code == 200
            if current_documents.json()["items"]:
                original_document_id = str(current_documents.json()["items"][0]["id"])
            generated = await client.post(
                f"/api/v1/packets/{packet_id}/documents/generate",
                headers={"Idempotency-Key": f"phase5-generate-{suffix}"},
            )
            assert generated.status_code == 201, generated.text
            document_id = str(generated.json()["id"])

            started = await client.post(
                f"/api/v1/packets/{packet_id}/superdocs/jobs",
                json={
                    "document_id": document_id,
                    "instruction": "Improve only the title while preserving all evidence.",
                    "model_tier": "pro",
                    "thinking_depth": "balanced",
                },
                headers={"Idempotency-Key": f"phase5-provider-{suffix}"},
            )
            assert started.status_code == 202, started.text
            job = started.json()
            assert job["status"] == "PENDING"
            assert "provider-job-phase5" not in started.text
            assert settings.superdocs_api_key.get_secret_value() not in started.text

            awaiting = await client.post(
                f"/api/v1/packets/{packet_id}/superdocs/jobs/{job['id']}/refresh"
            )
            assert awaiting.status_code == 200, awaiting.text
            job = awaiting.json()
            assert job["status"] == "AWAITING_APPROVAL"
            assert job["changes"][0]["change_id"] == "provider-change-title"

            employee_denied = await client.post(
                f"/api/v1/packets/{packet_id}/superdocs/jobs/{job['id']}/decisions",
                json={"changes": [{"change_id": "provider-change-title", "decision": "APPROVE"}]},
                headers={
                    "If-Match": f'"{job["version"]}"',
                    "Idempotency-Key": f"phase5-employee-denied-{suffix}",
                },
            )
            assert employee_denied.status_code == 403

            await client.post("/api/v1/auth/demo/session", json={"persona": "reviewer"})
            decided = await client.post(
                f"/api/v1/packets/{packet_id}/superdocs/jobs/{job['id']}/decisions",
                json={"changes": [{"change_id": "provider-change-title", "decision": "APPROVE"}]},
                headers={
                    "If-Match": f'"{job["version"]}"',
                    "Idempotency-Key": f"phase5-reviewer-approve-{suffix}",
                },
            )
            assert decided.status_code == 200, decided.text
            assert decided.json()["status"] == "IN_PROGRESS"

            completed = await client.post(
                f"/api/v1/packets/{packet_id}/superdocs/jobs/{job['id']}/refresh"
            )
            assert completed.status_code == 200, completed.text
            assert completed.json()["status"] == "COMPLETED"

            proposal = generated.json()["proposals"][0]
            approved = await client.post(
                f"/api/v1/packets/{packet_id}/document-proposals/{proposal['id']}/decisions",
                json={"decision": "APPROVE"},
                headers={
                    "If-Match": '"1"',
                    "Idempotency-Key": f"phase5-document-approve-{suffix}",
                },
            )
            assert approved.status_code == 200, approved.text
            assert approved.json()["document_status"] == "APPROVED"

            await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
            exported = await client.post(
                f"/api/v1/packets/{packet_id}/exports",
                json={"format": "DOCX"},
                headers={"Idempotency-Key": f"phase5-provider-export-{suffix}"},
            )
            assert exported.status_code == 201, exported.text
            assert exported.json()["verification"]["verified"] is True
            assert exported.json()["warnings"][0]["code"] == "STYLE_NORMALIZED"
            download = await client.get(exported.json()["download_url"])
            assert download.status_code == 200
            assert download.content.startswith(b"PK")

        async with SessionFactory() as session:
            row = (
                (
                    await session.execute(
                        text(
                            """SELECT d.provider_mode,d.provider_job_id,d.content_html,
                        j.status,j.provider_session_id
                        FROM packet.document_versions d
                        JOIN document.superdocs_jobs j ON j.document_id=d.id
                        WHERE d.public_id=:document"""
                        ),
                        {"document": document_id},
                    )
                )
                .mappings()
                .one()
            )
            assert row["provider_mode"] == "SUPERDOCS"
            assert row["provider_job_id"] == "provider-job-phase5"
            assert row["status"] == "COMPLETED"
            assert "— Refined</h1>" in row["content_html"]
            assert "data-chunk-id" in row["content_html"]
            assert row["provider_session_id"]
            export_object_key = str(
                (
                    await session.execute(
                        text(
                            """SELECT object_key FROM packet.document_exports
                            WHERE document_id=(SELECT id FROM packet.document_versions
                              WHERE public_id=:document)"""
                        ),
                        {"document": document_id},
                    )
                ).scalar_one()
            )
    finally:
        if export_object_key is not None:
            await get_object_storage().remove(export_object_key)
        if document_id is not None:
            async with SessionFactory.begin() as session:
                await session.execute(
                    text(
                        """DELETE FROM platform.idempotency_records
                        WHERE idempotency_key LIKE :suffix"""
                    ),
                    {"suffix": f"%{suffix}%"},
                )
                await session.execute(
                    text("DELETE FROM packet.document_versions WHERE public_id=:document"),
                    {"document": document_id},
                )
                await session.execute(
                    text(
                        """UPDATE packet.packets SET
                        current_document_id=(SELECT id FROM packet.document_versions
                          WHERE public_id=:original),
                        status=CASE WHEN :original IS NULL THEN 'DOCUMENT_REVIEW'
                          ELSE 'COMPLETE' END,
                        updated_at=clock_timestamp() WHERE public_id=:packet"""
                    ),
                    {"packet": packet_id, "original": original_document_id},
                )
