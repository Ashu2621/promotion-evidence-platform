import uuid

import anyio
import httpx
import pytest
from confluent_kafka import Producer
from evidence_worker.events import LifecycleInboxConsumer, OutboxPublisher
from evidence_worker.models import ProcessingOutcome
from evidence_worker.processing import EvidenceProcessor
from evidence_worker.vector_store import EvidenceVectorStore
from promotion_gateway.app import create_app
from promotion_gateway.config import get_settings
from promotion_gateway.database import SessionFactory
from promotion_gateway.storage import get_object_storage
from sqlalchemy import text


@pytest.mark.integration
@pytest.mark.asyncio
async def test_kafka_poison_event_is_quarantined_and_offset_can_advance() -> None:
    suffix = uuid.uuid4().hex
    topic = f"promotion.evidence.poison.{suffix}"
    consumer_name = f"phase2-poison-{suffix}"
    settings = get_settings().model_copy(
        update={"kafka_consumer_group": consumer_name, "kafka_evidence_topic": topic}
    )
    producer = Producer(settings.kafka_client_config)
    producer.produce(topic, key=b"poison", value=b"not-json")
    assert producer.flush(10) == 0

    consumer = LifecycleInboxConsumer(settings)
    try:
        consumed = False
        for _ in range(20):
            if await anyio.to_thread.run_sync(consumer.consume_one, 0.5):
                consumed = True
                break
        assert consumed
        async with SessionFactory() as session:
            dead_letter = (
                await session.execute(
                    text(
                        """
                        SELECT payload,error_type
                        FROM platform.kafka_dead_letters
                        WHERE consumer_name=:consumer_name AND topic=:topic
                        """
                    ),
                    {"consumer_name": consumer_name, "topic": topic},
                )
            ).mappings().one()
        assert bytes(dead_letter["payload"]) == b"not-json"
        assert dead_letter["error_type"] == "JSONDecodeError"
    finally:
        await anyio.to_thread.run_sync(consumer.close)
        async with SessionFactory.begin() as session:
            await session.execute(
                text(
                    "DELETE FROM platform.kafka_dead_letters "
                    "WHERE consumer_name=:consumer_name AND topic=:topic"
                ),
                {"consumer_name": consumer_name, "topic": topic},
            )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_outbox_terminal_failure_is_dead_lettered() -> None:
    settings = get_settings().model_copy(update={"kafka_outbox_max_attempts": 2})
    outbox_id: str | None = None
    try:
        async with SessionFactory.begin() as session:
            outbox_id = str(
                (
                    await session.execute(
                        text(
                            """
                            INSERT INTO platform.outbox (
                                tenant_id,aggregate_type,aggregate_id,event_type,payload,
                                correlation_id,topic,attempts
                            )
                            SELECT id,'test','bad-topic','test.poison','{}'::jsonb,
                                   'integration-poison','invalid topic',1
                            FROM identity.tenants ORDER BY created_at LIMIT 1
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
            )
        await anyio.to_thread.run_sync(OutboxPublisher(settings).publish_batch)
        async with SessionFactory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT attempts,last_error,dead_lettered_at "
                        "FROM platform.outbox WHERE id=CAST(:id AS uuid)"
                    ),
                    {"id": outbox_id},
                )
            ).mappings().one()
        assert row["attempts"] == 2
        assert row["last_error"] == "INVALID_TOPIC"
        assert row["dead_lettered_at"] is not None
    finally:
        if outbox_id is not None:
            async with SessionFactory.begin() as session:
                await session.execute(
                    text("DELETE FROM platform.outbox WHERE id=CAST(:id AS uuid)"),
                    {"id": outbox_id},
                )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_async_evidence_processing_projects_db_kafka_and_qdrant() -> None:
    suffix = uuid.uuid4().hex
    packet_key = f"phase2-packet-{suffix}"
    upload_key = f"phase2-artifact-{suffix}"
    packet_id: str | None = None
    artifact_id: str | None = None
    artifact_version_id: str | None = None
    object_key: str | None = None
    settings = get_settings().model_copy(
        update={
            "kafka_consumer_group": f"phase2-integration-{suffix}",
            "kafka_evidence_topic": f"promotion.evidence.integration.{suffix}",
        }
    )
    vectors = EvidenceVectorStore(settings)

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings.model_copy(
        update={"processing_dispatch_enabled": False}
    )
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            login = await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
            assert login.status_code == 200
            created = await client.post(
                "/api/v1/packets",
                json={
                    "title": f"Phase 2 synthetic {suffix[:8]}",
                    "target_role": "Staff Engineer",
                    "target_level": "L6",
                    "template_id": "tpl_promotion_standard_v1",
                    "rubric_version_id": "rub_promotion_standard_v1",
                },
                headers={"Idempotency-Key": packet_key},
            )
            assert created.status_code == 201, created.text
            packet_id = created.json()["id"]

            content = (
                b"Led the reliability project across three teams.\n"
                b"Reduced production incidents by 42 percent with source-linked evidence.\n"
            )
            uploaded = await client.post(
                f"/api/v1/packets/{packet_id}/artifacts",
                files={"file": ("phase2-evidence.txt", content, "text/plain")},
                data={"declared_type": "TEXT"},
                headers={"Idempotency-Key": upload_key},
            )
            assert uploaded.status_code == 202, uploaded.text
            artifact = uploaded.json()
            artifact_id = artifact["id"]
            artifact_version_id = artifact["version_id"]
            processing_job_id = artifact["processing_job_id"]
            assert processing_job_id is not None

            outcome = await anyio.to_thread.run_sync(
                EvidenceProcessor(settings).process,
                processing_job_id,
            )
            assert outcome is ProcessingOutcome.READY

            artifacts = await client.get(f"/api/v1/packets/{packet_id}/artifacts")
            processed = artifacts.json()["items"][0]
            assert processed["status"] == "READY"
            assert processed["classification"] == "PROJECT_EVIDENCE"
            assert processed["chunk_count"] == 1
            assert processed["error_code"] is None

            chunks = await client.get(f"/api/v1/packets/{packet_id}/evidence/chunks")
            assert chunks.status_code == 200, chunks.text
            assert len(chunks.json()["items"]) == 1
            assert chunks.json()["items"][0]["source_locator"] == {
                "kind": "text",
                "line_start": 1,
                "line_end": 2,
                "segments": [
                    {
                        "text_line_start": 1,
                        "text_line_end": 1,
                        "kind": "text",
                        "line_start": 1,
                        "line_end": 1,
                    },
                    {
                        "text_line_start": 2,
                        "text_line_end": 2,
                        "kind": "text",
                        "line_start": 2,
                        "line_end": 2,
                    },
                ],
            }

            summary = await client.get(
                f"/api/v1/packets/{packet_id}/evidence/processing-summary"
            )
            assert summary.json() == {
                "packet_id": packet_id,
                "queued": 0,
                "running": 0,
                "ready": 1,
                "manual_review": 0,
                "failed": 0,
                "chunks": 1,
            }
            status = await client.get(f"/api/v1/packets/{packet_id}/status")
            assert status.json()["status"] == "EVIDENCE_REVIEW"
            assert status.json()["version"] == 3

        assert await anyio.to_thread.run_sync(
            vectors.count_artifact_version,
            str(artifact_version_id),
        ) == 1

        async with SessionFactory() as session:
            record = (
                await session.execute(
                    text(
                        """
                        SELECT v.object_key
                        FROM ingestion.artifact_versions v
                        JOIN packet.packets p ON p.id=v.packet_id
                        WHERE p.public_id=:packet_id
                        """
                    ),
                    {"packet_id": packet_id},
                )
            ).mappings().one()
            object_key = str(record["object_key"])

        published = await anyio.to_thread.run_sync(OutboxPublisher(settings).publish_batch)
        assert published >= 3
        consumer = LifecycleInboxConsumer(settings)
        try:
            ready_event_seen = False
            for _ in range(40):
                await anyio.to_thread.run_sync(consumer.consume_one, 0.5)
                async with SessionFactory() as session:
                    ready_event_seen = bool(
                        (
                            await session.execute(
                                text(
                                    """
                                    SELECT 1
                                    FROM platform.event_log
                                    WHERE aggregate_id=:artifact_id
                                      AND event_type='artifact.ready'
                                    """
                                ),
                                {"artifact_id": artifact_id},
                            )
                        ).scalar_one_or_none()
                    )
                if ready_event_seen:
                    break
            assert ready_event_seen
        finally:
            await anyio.to_thread.run_sync(consumer.close)
    finally:
        if artifact_version_id is not None:
            await anyio.to_thread.run_sync(
                vectors.delete_artifact_version,
                str(artifact_version_id),
            )
        if object_key is not None:
            await get_object_storage().remove(object_key)
        if packet_id is not None:
            async with SessionFactory.begin() as session:
                identifiers = {"packet_id": packet_id, "artifact_id": artifact_id}
                event_subquery = (
                    "SELECT id FROM platform.outbox "
                    "WHERE aggregate_id=:packet_id OR aggregate_id=:artifact_id"
                )
                await session.execute(
                    text(f"DELETE FROM platform.inbox WHERE event_id IN ({event_subquery})"),
                    identifiers,
                )
                await session.execute(
                    text(f"DELETE FROM platform.event_log WHERE event_id IN ({event_subquery})"),
                    identifiers,
                )
                await session.execute(
                    text(
                        "DELETE FROM platform.outbox "
                        "WHERE aggregate_id=:packet_id OR aggregate_id=:artifact_id"
                    ),
                    identifiers,
                )
                await session.execute(
                    text(
                        "DELETE FROM platform.idempotency_records "
                        "WHERE idempotency_key IN (:packet_key, :upload_key)"
                    ),
                    {"packet_key": packet_key, "upload_key": upload_key},
                )
                packet_lookup = "(SELECT id FROM packet.packets WHERE public_id=:packet_id)"
                await session.execute(
                    text(
                        "DELETE FROM ingestion.artifact_versions "
                        f"WHERE packet_id={packet_lookup}"
                    ),
                    {"packet_id": packet_id},
                )
                await session.execute(
                    text(f"DELETE FROM ingestion.artifacts WHERE packet_id={packet_lookup}"),
                    {"packet_id": packet_id},
                )
                await session.execute(
                    text("DELETE FROM packet.packets WHERE public_id=:packet_id"),
                    {"packet_id": packet_id},
                )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_unsafe_artifact_enters_manual_review() -> None:
    suffix = uuid.uuid4().hex
    packet_key = f"unsafe-packet-{suffix}"
    upload_key = f"unsafe-artifact-{suffix}"
    packet_id: str | None = None
    artifact_id: str | None = None
    object_key: str | None = None
    settings = get_settings().model_copy(update={"processing_dispatch_enabled": False})
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
            created = await client.post(
                "/api/v1/packets",
                json={
                    "title": f"Unsafe synthetic {suffix[:8]}",
                    "target_role": "Staff Engineer",
                    "target_level": "L6",
                    "template_id": "tpl_promotion_standard_v1",
                    "rubric_version_id": "rub_promotion_standard_v1",
                },
                headers={"Idempotency-Key": packet_key},
            )
            packet_id = created.json()["id"]
            eicar = (
                b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$"
                b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
            )
            uploaded = await client.post(
                f"/api/v1/packets/{packet_id}/artifacts",
                files={"file": ("unsafe-test.txt", eicar, "text/plain")},
                data={"declared_type": "TEXT"},
                headers={"Idempotency-Key": upload_key},
            )
            assert uploaded.status_code == 202
            artifact = uploaded.json()
            artifact_id = artifact["id"]
            outcome = await anyio.to_thread.run_sync(
                EvidenceProcessor(settings).process,
                artifact["processing_job_id"],
            )
            assert outcome is ProcessingOutcome.MANUAL_REVIEW

            artifacts = await client.get(f"/api/v1/packets/{packet_id}/artifacts")
            rejected = artifacts.json()["items"][0]
            assert rejected["status"] == "REJECTED"
            assert rejected["error_code"] == "MALWARE_TEST_SIGNATURE"
            chunks = await client.get(f"/api/v1/packets/{packet_id}/evidence/chunks")
            assert chunks.json()["items"] == []
            packet = await client.get(f"/api/v1/packets/{packet_id}/status")
            assert packet.json()["status"] == "MANUAL_REVIEW"

        async with SessionFactory() as session:
            object_key = str(
                (
                    await session.execute(
                        text(
                            """
                            SELECT v.object_key
                            FROM ingestion.artifact_versions v
                            JOIN packet.packets p ON p.id=v.packet_id
                            WHERE p.public_id=:packet_id
                            """
                        ),
                        {"packet_id": packet_id},
                    )
                ).scalar_one()
            )
    finally:
        if object_key is not None:
            await get_object_storage().remove(object_key)
        if packet_id is not None:
            async with SessionFactory.begin() as session:
                identifiers = {"packet_id": packet_id, "artifact_id": artifact_id}
                await session.execute(
                    text(
                        "DELETE FROM platform.outbox "
                        "WHERE aggregate_id=:packet_id OR aggregate_id=:artifact_id"
                    ),
                    identifiers,
                )
                await session.execute(
                    text(
                        "DELETE FROM platform.idempotency_records "
                        "WHERE idempotency_key IN (:packet_key, :upload_key)"
                    ),
                    {"packet_key": packet_key, "upload_key": upload_key},
                )
                packet_lookup = "(SELECT id FROM packet.packets WHERE public_id=:packet_id)"
                await session.execute(
                    text(
                        "DELETE FROM ingestion.artifact_versions "
                        f"WHERE packet_id={packet_lookup}"
                    ),
                    {"packet_id": packet_id},
                )
                await session.execute(
                    text(f"DELETE FROM ingestion.artifacts WHERE packet_id={packet_lookup}"),
                    {"packet_id": packet_id},
                )
                await session.execute(
                    text("DELETE FROM packet.packets WHERE public_id=:packet_id"),
                    {"packet_id": packet_id},
                )
