import re
import uuid

import httpx
import pytest
from promotion_gateway.app import create_app
from promotion_gateway.config import get_settings
from promotion_gateway.database import SessionFactory
from sqlalchemy import text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_identity_preserving_editor_save_is_persisted_and_fail_closed() -> None:
    suffix = uuid.uuid4().hex
    packet_id = "pkt_-NP4oOJKe4qmd2dmyfhWYA"
    document_id: str | None = None
    original_document_id: str | None = None
    settings = get_settings()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
            existing = await client.get(f"/api/v1/packets/{packet_id}/documents")
            if existing.json()["items"]:
                original_document_id = str(existing.json()["items"][0]["id"])
            generated = await client.post(
                f"/api/v1/packets/{packet_id}/documents/generate",
                headers={"Idempotency-Key": f"editor-generate-{suffix}"},
            )
            assert generated.status_code == 201, generated.text
            document_id = str(generated.json()["id"])

            loaded = await client.get(
                f"/api/v1/packets/{packet_id}/documents/{document_id}/content"
            )
            assert loaded.status_code == 200, loaded.text
            source = loaded.json()
            match = re.search(
                r'<p data-chunk-id="([^"]+)">(.*?)</p>', source["content_html"]
            )
            assert match is not None
            chunk_id = match.group(1)
            revised_html = source["content_html"].replace(
                match.group(2), f"{match.group(2)} Verified by the employee.", 1
            )
            key = f"editor-save-{suffix}"
            saved = await client.post(
                f"/api/v1/packets/{packet_id}/documents/{document_id}/content",
                json={"content_html": revised_html, "touched_chunk_ids": [chunk_id]},
                headers={"If-Match": '"1"', "Idempotency-Key": key},
            )
            assert saved.status_code == 200, saved.text
            assert saved.json()["edit_version"] == 2
            assert saved.json()["touched_chunk_ids"] == [chunk_id]

            replay = await client.post(
                f"/api/v1/packets/{packet_id}/documents/{document_id}/content",
                json={"content_html": revised_html, "touched_chunk_ids": [chunk_id]},
                headers={"If-Match": '"1"', "Idempotency-Key": key},
            )
            assert replay.status_code == 200
            assert replay.json() == saved.json()

            unsafe = await client.post(
                f"/api/v1/packets/{packet_id}/documents/{document_id}/content",
                json={
                    "content_html": revised_html.replace(
                        f'data-chunk-id="{chunk_id}"',
                        f'data-chunk-id="{chunk_id}" onclick="steal()"',
                        1,
                    ),
                    "touched_chunk_ids": [chunk_id],
                },
                headers={
                    "If-Match": '"2"',
                    "Idempotency-Key": f"editor-xss-{suffix}",
                },
            )
            assert unsafe.status_code == 422
            assert unsafe.json()["error"]["code"] == "UNSAFE_DOCUMENT_HTML"

            await client.post("/api/v1/auth/demo/session", json={"persona": "reviewer"})
            denied = await client.post(
                f"/api/v1/packets/{packet_id}/documents/{document_id}/content",
                json={"content_html": revised_html, "touched_chunk_ids": [chunk_id]},
                headers={
                    "If-Match": '"2"',
                    "Idempotency-Key": f"editor-reviewer-{suffix}",
                },
            )
            assert denied.status_code == 403

        async with SessionFactory() as session:
            audit = (
                await session.execute(
                    text(
                        """SELECT base_edit_version,result_edit_version,touched_chunk_ids
                        FROM review.document_content_edits
                        WHERE document_id=(SELECT id FROM packet.document_versions
                          WHERE public_id=:document)"""
                    ),
                    {"document": document_id},
                )
            ).mappings().one()
            assert int(audit["base_edit_version"]) == 1
            assert int(audit["result_edit_version"]) == 2
            assert list(audit["touched_chunk_ids"]) == [chunk_id]
    finally:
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
