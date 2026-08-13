import uuid

import httpx
import pytest
from promotion_gateway.app import create_app
from promotion_gateway.config import get_settings
from promotion_gateway.database import SessionFactory
from promotion_gateway.storage import get_object_storage
from sqlalchemy import text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_packet_to_private_artifact_vertical_slice() -> None:
    suffix = uuid.uuid4().hex
    packet_key = f"packet-create-{suffix}"
    upload_key = f"artifact-upload-{suffix}"
    packet_id: str | None = None
    artifact_id: str | None = None
    object_key: str | None = None

    app = create_app()
    integration_settings = get_settings().model_copy(
        update={"processing_dispatch_enabled": False}
    )
    app.dependency_overrides[get_settings] = lambda: integration_settings
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        unauthorized = await client.get("/api/v1/packets")
        assert unauthorized.status_code == 401
        assert unauthorized.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"

        login = await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
        assert login.status_code == 200
        assert "HttpOnly" in login.headers["set-cookie"]

        blocked_origin = await client.post(
            "/api/v1/auth/demo/session",
            json={"persona": "employee"},
            headers={"Origin": "https://attacker.example"},
        )
        assert blocked_origin.status_code == 403
        assert blocked_origin.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"

        request = {
            "title": f"Synthetic packet {suffix[:8]}",
            "target_role": "Staff Engineer",
            "target_level": "L6",
            "template_id": "tpl_promotion_standard_v1",
            "rubric_version_id": "rub_promotion_standard_v1",
        }
        created = await client.post(
            "/api/v1/packets",
            json=request,
            headers={"Idempotency-Key": packet_key},
        )
        assert created.status_code == 201, created.text
        packet = created.json()
        packet_id = packet["id"]
        assert created.headers["etag"] == '"1"'
        assert packet["status"] == "DRAFT"

        replay = await client.post(
            "/api/v1/packets",
            json=request,
            headers={"Idempotency-Key": packet_key},
        )
        assert replay.status_code == 201
        assert replay.json()["id"] == packet_id

        conflict = await client.post(
            "/api/v1/packets",
            json={**request, "title": "Different synthetic packet"},
            headers={"Idempotency-Key": packet_key},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"

        content = b"Promotion evidence is synthetic and source-linked.\n"
        uploaded = await client.post(
            f"/api/v1/packets/{packet_id}/artifacts",
            files={"file": ("evidence.txt", content, "text/plain")},
            data={"declared_type": "TEXT"},
            headers={"Idempotency-Key": upload_key},
        )
        assert uploaded.status_code == 202, uploaded.text
        artifact = uploaded.json()
        artifact_id = artifact["id"]
        assert artifact["status"] == "QUARANTINED"
        assert artifact["sha256"] not in uploaded.text.replace(artifact["sha256"], "")
        assert "object_key" not in artifact

        upload_replay = await client.post(
            f"/api/v1/packets/{packet_id}/artifacts",
            files={"file": ("evidence.txt", content, "text/plain")},
            data={"declared_type": "TEXT"},
            headers={"Idempotency-Key": upload_key},
        )
        assert upload_replay.status_code == 202
        assert upload_replay.json()["id"] == artifact_id

        duplicate = await client.post(
            f"/api/v1/packets/{packet_id}/artifacts",
            files={"file": ("evidence-copy.txt", content, "text/plain")},
            data={"declared_type": "TEXT"},
            headers={"Idempotency-Key": f"artifact-duplicate-{suffix}"},
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "ARTIFACT_DUPLICATE"

        artifacts = await client.get(f"/api/v1/packets/{packet_id}/artifacts")
        assert artifacts.status_code == 200
        assert [item["id"] for item in artifacts.json()["items"]] == [artifact_id]

        status = await client.get(f"/api/v1/packets/{packet_id}/status")
        assert status.status_code == 200
        assert status.json()["status"] == "EVIDENCE_PROCESSING"
        assert status.json()["version"] == 2

    reviewer_app = create_app()
    reviewer_app.dependency_overrides[get_settings] = lambda: integration_settings
    reviewer_transport = httpx.ASGITransport(app=reviewer_app)
    async with httpx.AsyncClient(
        transport=reviewer_transport,
        base_url="http://test",
    ) as reviewer:
        await reviewer.post("/api/v1/auth/demo/session", json={"persona": "reviewer"})
        denied = await reviewer.post(
            "/api/v1/packets",
            json={
                "title": "Reviewer must not create",
                "target_role": "Staff Engineer",
                "target_level": "L6",
                "template_id": "tpl_promotion_standard_v1",
                "rubric_version_id": "rub_promotion_standard_v1",
            },
            headers={"Idempotency-Key": f"reviewer-forbidden-{suffix}"},
        )
        assert denied.status_code == 403

    try:
        async with SessionFactory() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT v.object_key
                        FROM ingestion.artifact_versions v
                        JOIN packet.packets p ON p.id = v.packet_id
                        WHERE p.public_id = :packet_id
                        """
                    ),
                    {"packet_id": packet_id},
                )
            ).mappings().all()
            assert len(rows) == 1
            object_key = str(rows[0]["object_key"])
            assert await get_object_storage().exists(object_key)
            async with httpx.AsyncClient() as anonymous_storage_client:
                private_object = await anonymous_storage_client.get(
                    f"http://127.0.0.1:9000/promotion-evidence/{object_key}"
                )
            assert private_object.status_code == 403
            outbox_count = (
                await session.execute(
                    text(
                        """
                        SELECT count(*) FROM platform.outbox
                        WHERE aggregate_id IN (:packet_id, :artifact_id)
                        """
                    ),
                    {"packet_id": packet_id, "artifact_id": artifact_id},
                )
            ).scalar_one()
            assert outbox_count == 2
    finally:
        if object_key is not None:
            await get_object_storage().remove(object_key)
        if packet_id is not None:
            async with SessionFactory.begin() as session:
                common = {"packet_id": packet_id, "artifact_id": artifact_id}
                await session.execute(
                    text(
                        "DELETE FROM platform.outbox "
                        "WHERE aggregate_id = :packet_id OR aggregate_id = :artifact_id"
                    ),
                    common,
                )
                await session.execute(
                    text(
                        "DELETE FROM platform.idempotency_records "
                        "WHERE idempotency_key IN (:packet_key, :upload_key) "
                        "OR idempotency_key LIKE :duplicate_key"
                    ),
                    {
                        "packet_key": packet_key,
                        "upload_key": upload_key,
                        "duplicate_key": f"%{suffix}",
                    },
                )
                packet_lookup = "(SELECT id FROM packet.packets WHERE public_id=:packet_id)"
                await session.execute(
                    text(
                        "DELETE FROM ingestion.artifact_versions "
                        f"WHERE packet_id = {packet_lookup}"
                    ),
                    {"packet_id": packet_id},
                )
                await session.execute(
                    text(f"DELETE FROM ingestion.artifacts WHERE packet_id = {packet_lookup}"),
                    {"packet_id": packet_id},
                )
                await session.execute(
                    text("DELETE FROM packet.packets WHERE public_id=:packet_id"),
                    {"packet_id": packet_id},
                )
