import uuid

import anyio
import httpx
import pytest
from evidence_worker.criteria import CriteriaAnalyzer, CriteriaOutcome
from evidence_worker.models import ProcessingOutcome
from evidence_worker.processing import EvidenceProcessor
from evidence_worker.vector_store import EvidenceVectorStore
from promotion_gateway.app import create_app
from promotion_gateway.config import get_settings
from promotion_gateway.database import SessionFactory
from promotion_gateway.storage import get_object_storage
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


@pytest.mark.integration
@pytest.mark.asyncio
async def test_reviewed_mapping_creates_cited_claim_and_audit_chain() -> None:
    suffix = uuid.uuid4().hex
    packet_key = f"phase3-packet-{suffix}"
    upload_key = f"phase3-artifact-{suffix}"
    mapping_decision_key = f"phase3-map-decision-{suffix}"
    claim_decision_key = f"phase3-claim-decision-{suffix}"
    packet_id: str | None = None
    artifact_id: str | None = None
    artifact_version_id: str | None = None
    object_key: str | None = None
    settings = get_settings().model_copy(update={"processing_dispatch_enabled": False})
    vectors = EvidenceVectorStore(settings)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
            created = await client.post(
                "/api/v1/packets",
                json={
                    "title": f"Phase 3 reviewed packet {suffix[:8]}",
                    "target_role": "Staff Engineer",
                    "target_level": "L6",
                    "template_id": "tpl_promotion_standard_v1",
                    "rubric_version_id": "rub_promotion_standard_v1",
                },
                headers={"Idempotency-Key": packet_key},
            )
            assert created.status_code == 201, created.text
            packet_id = created.json()["id"]
            content = b"Reduced latency by 42 percent with documented outcomes.\n"
            uploaded = await client.post(
                f"/api/v1/packets/{packet_id}/artifacts",
                files={"file": ("impact-evidence.txt", content, "text/plain")},
                data={"declared_type": "TEXT"},
                headers={"Idempotency-Key": upload_key},
            )
            assert uploaded.status_code == 202, uploaded.text
            artifact = uploaded.json()
            artifact_id = artifact["id"]
            artifact_version_id = artifact["version_id"]
            assert await anyio.to_thread.run_sync(
                EvidenceProcessor(settings).process,
                artifact["processing_job_id"],
            ) is ProcessingOutcome.READY

            async with SessionFactory() as session:
                row = (
                    await session.execute(
                        text(
                            """
                            SELECT j.public_id AS analysis_job_id, v.object_key
                            FROM packet.criteria_analysis_jobs j
                            JOIN packet.packets p ON p.id=j.packet_id
                            JOIN ingestion.artifact_versions v ON v.packet_id=p.id
                            WHERE p.public_id=:packet_id
                            """
                        ),
                        {"packet_id": packet_id},
                    )
                ).mappings().one()
                object_key = str(row["object_key"])
                analysis_job_id = str(row["analysis_job_id"])
            assert await anyio.to_thread.run_sync(
                CriteriaAnalyzer(settings).analyze,
                analysis_job_id,
            ) is CriteriaOutcome.READY

            coverage = await client.get(f"/api/v1/packets/{packet_id}/coverage")
            assert coverage.status_code == 200, coverage.text
            impact = next(
                criterion
                for criterion in coverage.json()["criteria"]
                if criterion["key"] == "impact"
            )
            assert impact["status"] == "WEAK"
            assert impact["proposed_count"] == 1
            assert sum(len(item["mappings"]) for item in coverage.json()["criteria"]) == 1

            search = await client.get(
                f"/api/v1/packets/{packet_id}/evidence/search",
                params={"q": "reduced latency outcome"},
            )
            assert search.status_code == 200, search.text
            assert len(search.json()["items"]) == 1
            assert search.json()["items"][0]["artifact_id"] == artifact_id

            employee_reviews = await client.get(f"/api/v1/packets/{packet_id}/reviews")
            mapping_review = employee_reviews.json()["items"][0]
            denied = await client.post(
                f"/api/v1/packets/{packet_id}/reviews/{mapping_review['id']}/decisions",
                json={"decision": "APPROVE"},
                headers={
                    "If-Match": '"1"',
                    "Idempotency-Key": f"phase3-denied-{suffix}",
                },
            )
            assert denied.status_code == 403

            await client.post("/api/v1/auth/demo/session", json={"persona": "reviewer"})
            mapping_approved = await client.post(
                f"/api/v1/packets/{packet_id}/reviews/{mapping_review['id']}/decisions",
                json={"decision": "APPROVE"},
                headers={
                    "If-Match": '"1"',
                    "Idempotency-Key": mapping_decision_key,
                },
            )
            assert mapping_approved.status_code == 200, mapping_approved.text
            assert mapping_approved.json()["packet_status"] == "CLAIM_REVIEW"
            generated_claim_id = mapping_approved.json()["generated_claim_id"]
            assert generated_claim_id is not None

            replay = await client.post(
                f"/api/v1/packets/{packet_id}/reviews/{mapping_review['id']}/decisions",
                json={"decision": "APPROVE"},
                headers={
                    "If-Match": '"1"',
                    "Idempotency-Key": mapping_decision_key,
                },
            )
            assert replay.status_code == 200
            assert replay.json()["decision_id"] == mapping_approved.json()["decision_id"]

            stale = await client.post(
                f"/api/v1/packets/{packet_id}/reviews/{mapping_review['id']}/decisions",
                json={"decision": "APPROVE"},
                headers={
                    "If-Match": '"1"',
                    "Idempotency-Key": f"phase3-stale-{suffix}",
                },
            )
            assert stale.status_code == 412
            assert stale.json()["error"]["code"] == "REVIEW_VERSION_CONFLICT"

            covered = await client.get(f"/api/v1/packets/{packet_id}/coverage")
            impact = next(
                criterion
                for criterion in covered.json()["criteria"]
                if criterion["key"] == "impact"
            )
            assert impact["status"] == "COVERED"

            claims = await client.get(f"/api/v1/packets/{packet_id}/claims")
            claim = claims.json()["items"][0]
            assert claim["id"] == generated_claim_id
            assert claim["status"] == "PROPOSED"
            assert claim["citations"][0]["quote"] == content.decode().strip()

            reviews = await client.get(f"/api/v1/packets/{packet_id}/reviews")
            claim_review = next(
                item
                for item in reviews.json()["items"]
                if item["item_type"] == "CLAIM" and item["status"] == "PENDING"
            )
            claim_approved = await client.post(
                f"/api/v1/packets/{packet_id}/reviews/{claim_review['id']}/decisions",
                json={"decision": "APPROVE"},
                headers={
                    "If-Match": f'"{claim_review["version"]}"',
                    "Idempotency-Key": claim_decision_key,
                },
            )
            assert claim_approved.status_code == 200, claim_approved.text
            assert claim_approved.json()["packet_status"] == "DOCUMENT_REVIEW"
            packet_status = await client.get(f"/api/v1/packets/{packet_id}/status")
            assert packet_status.json()["status"] == "DOCUMENT_REVIEW"

        async with SessionFactory() as session:
            audit = (
                await session.execute(
                    text(
                        """
                        SELECT previous_hash, record_hash
                        FROM review.audit_log a
                        JOIN packet.packets p ON p.id=a.packet_id
                        WHERE p.public_id=:packet_id
                        ORDER BY sequence_id
                        """
                    ),
                    {"packet_id": packet_id},
                )
            ).mappings().all()
            assert len(audit) == 2
            assert audit[0]["previous_hash"] is None
            assert bytes(audit[1]["previous_hash"]) == bytes(audit[0]["record_hash"])

        with pytest.raises(DBAPIError):
            async with SessionFactory.begin() as session:
                await session.execute(
                    text(
                        """
                        UPDATE review.decisions SET reason='tamper attempt'
                        WHERE public_id=:decision_id
                        """
                    ),
                    {"decision_id": mapping_approved.json()["decision_id"]},
                )
    finally:
        if artifact_version_id is not None:
            await anyio.to_thread.run_sync(
                vectors.delete_artifact_version,
                artifact_version_id,
            )
        if object_key is not None:
            await get_object_storage().remove(object_key)
        if packet_id is not None:
            async with SessionFactory.begin() as session:
                await session.execute(
                    text(
                        "DELETE FROM platform.outbox "
                        "WHERE aggregate_id=:packet_id OR aggregate_id=:artifact_id "
                        "OR correlation_id LIKE :suffix"
                    ),
                    {
                        "packet_id": packet_id,
                        "artifact_id": artifact_id,
                        "suffix": f"%{suffix}%",
                    },
                )
                await session.execute(
                    text(
                        "DELETE FROM platform.idempotency_records "
                        "WHERE idempotency_key LIKE :suffix"
                    ),
                    {"suffix": f"%{suffix}%"},
                )
                packet_lookup = "(SELECT id FROM packet.packets WHERE public_id=:packet_id)"
                await session.execute(
                    text(f"DELETE FROM packet.claims WHERE packet_id={packet_lookup}"),
                    {"packet_id": packet_id},
                )
                await session.execute(
                    text(
                        "DELETE FROM ingestion.criterion_evidence_mappings "
                        f"WHERE packet_id={packet_lookup}"
                    ),
                    {"packet_id": packet_id},
                )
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
