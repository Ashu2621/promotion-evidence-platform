import uuid

import httpx
import pytest
from promotion_gateway.app import create_app
from promotion_gateway.config import get_settings
from promotion_gateway.database import SessionFactory
from promotion_gateway.storage import get_object_storage
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


@pytest.mark.integration
@pytest.mark.asyncio
async def test_controlled_document_review_and_verified_exports() -> None:
    suffix = uuid.uuid4().hex
    settings = get_settings()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    transport = httpx.ASGITransport(app=app)
    packet_id = "pkt_-NP4oOJKe4qmd2dmyfhWYA"
    document_id: str | None = None
    export_ids: list[str] = []
    object_keys: list[str] = []
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
            generated = await client.post(
                f"/api/v1/packets/{packet_id}/documents/generate",
                headers={"Idempotency-Key": f"phase4-generate-{suffix}"},
            )
            assert generated.status_code == 201, generated.text
            document = generated.json()
            document_id = document["id"]
            assert document["status"] == "IN_REVIEW"
            assert document["claim_count"] == 1
            proposal = document["proposals"][0]
            assert proposal["citation_marker"] == "[C1]"

            blocked = await client.post(
                f"/api/v1/packets/{packet_id}/exports",
                json={"format": "DOCX"},
                headers={"Idempotency-Key": f"phase4-blocked-export-{suffix}"},
            )
            assert blocked.status_code == 409
            assert blocked.json()["error"]["code"] == "APPROVED_DOCUMENT_REQUIRED"

            denied = await client.post(
                f"/api/v1/packets/{packet_id}/document-proposals/{proposal['id']}/decisions",
                json={"decision": "APPROVE"},
                headers={"If-Match": '"1"', "Idempotency-Key": f"phase4-denied-{suffix}"},
            )
            assert denied.status_code == 403

            await client.post("/api/v1/auth/demo/session", json={"persona": "reviewer"})
            approved = await client.post(
                f"/api/v1/packets/{packet_id}/document-proposals/{proposal['id']}/decisions",
                json={"decision": "APPROVE"},
                headers={"If-Match": '"1"', "Idempotency-Key": f"phase4-approve-{suffix}"},
            )
            assert approved.status_code == 200, approved.text
            assert approved.json()["document_status"] == "APPROVED"

            replay = await client.post(
                f"/api/v1/packets/{packet_id}/document-proposals/{proposal['id']}/decisions",
                json={"decision": "APPROVE"},
                headers={"If-Match": '"1"', "Idempotency-Key": f"phase4-approve-{suffix}"},
            )
            assert replay.status_code == 200

            await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
            for file_format, signature in (("DOCX", b"PK"), ("PDF", b"%PDF")):
                exported = await client.post(
                    f"/api/v1/packets/{packet_id}/exports",
                    json={"format": file_format},
                    headers={"Idempotency-Key": f"phase4-export-{file_format}-{suffix}"},
                )
                assert exported.status_code == 201, exported.text
                export = exported.json()
                export_ids.append(export["id"])
                assert export["verification"]["verified"] is True
                download = await client.get(export["download_url"])
                assert download.status_code == 200
                assert download.content.startswith(signature)

        async with SessionFactory() as session:
            rows = (
                (
                    await session.execute(
                        text("""
              SELECT object_key FROM packet.document_exports
              WHERE public_id=ANY(:ids)
            """),
                        {"ids": export_ids},
                    )
                )
                .scalars()
                .all()
            )
            object_keys = [str(row) for row in rows]
            audit_count = int(
                (
                    await session.execute(
                        text("""SELECT count(*) FROM review.audit_log
                          WHERE subject_type='DOCUMENT_PROPOSAL'
                            AND subject_id=:proposal"""),
                        {"proposal": proposal["id"]},
                    )
                ).scalar_one()
            )
            assert audit_count == 1

        with pytest.raises(DBAPIError):
            async with SessionFactory.begin() as session:
                await session.execute(
                    text("""UPDATE review.document_decisions
                  SET reason='tamper' WHERE proposal_id=(SELECT id FROM review.document_proposals
                  WHERE public_id=:proposal)"""),
                    {"proposal": proposal["id"]},
                )
    finally:
        for object_key in object_keys:
            await get_object_storage().remove(object_key)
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
                    text("""UPDATE packet.packets SET
                      current_document_id=(SELECT id FROM packet.document_versions
                        WHERE packet_id=packet.packets.id AND status='APPROVED'
                        ORDER BY version_number DESC LIMIT 1),
                      status=CASE WHEN EXISTS (SELECT 1 FROM packet.document_exports e
                        WHERE e.packet_id=packet.packets.id AND e.status='VERIFIED')
                        THEN 'COMPLETE' ELSE 'DOCUMENT_REVIEW' END,
                      updated_at=clock_timestamp() WHERE public_id=:packet"""),
                    {"packet": packet_id},
                )
