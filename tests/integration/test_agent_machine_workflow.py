import uuid

import httpx
import pytest
from promotion_gateway.app import create_app
from promotion_gateway.config import get_settings


@pytest.mark.integration
@pytest.mark.asyncio
async def test_machine_drives_durable_agent_flow_through_explicit_gate() -> None:
    suffix = uuid.uuid4().hex[:12]
    packet_id = "pkt_-NP4oOJKe4qmd2dmyfhWYA"
    app = create_app()
    app.dependency_overrides[get_settings] = get_settings
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
        started = await client.post(
            f"/api/v1/packets/{packet_id}/agent/runs",
            headers={"Idempotency-Key": f"agent-start-{suffix}"},
            json={
                "rule_pack": {
                    "id": f"rules_{suffix}",
                    "version": 1,
                    "title": "Machine workflow acceptance",
                    "rules": [
                        {
                            "id": f"rule_{suffix}",
                            "title": "Measured impact required",
                            "kind": "required_term",
                            "pattern": "(?i)reduced|improved",
                            "severity": "blocking",
                        }
                    ],
                    "style_guide": "Use only source-grounded claims.",
                }
            },
        )
        assert started.status_code == 202, started.text
        body = started.json()
        assert body["status"] == "AWAITING_REVIEW"
        assert body["interrupt"]["kind"] == "item_review"
        assert body["stage_timings_ms"]
        run_id = str(body["id"])
        proposals = body["proposals"]

        await client.post("/api/v1/auth/demo/session", json={"persona": "reviewer"})
        reviewed = await client.post(
            f"/api/v1/packets/{packet_id}/agent/runs/{run_id}/reviews",
            headers={"Idempotency-Key": f"agent-review-{suffix}"},
            json={
                "acknowledged_findings": True,
                "decisions": [
                    {
                        "proposal_id": proposal["id"],
                        "approved": index == 0,
                        "feedback": None if index == 0 else "Not selected for final packet.",
                    }
                    for index, proposal in enumerate(proposals)
                ],
            },
        )
        assert reviewed.status_code == 200, reviewed.text
        final = reviewed.json()
        assert final["status"] == "COMPLETE"
        assert len(final["committed_claims"]) == (1 if proposals else 0)
        assert all(claim["citations"] for claim in final["committed_claims"])

        restored = await client.get(
            f"/api/v1/packets/{packet_id}/agent/runs/{run_id}"
        )
        assert restored.status_code == 200
        assert restored.json()["result_hash"] == final["result_hash"]
        history = await client.get(
            f"/api/v1/packets/{packet_id}/agent/runs/{run_id}/history"
        )
        assert history.status_code == 200
        assert [event["event_type"] for event in history.json()["events"]] == [
            "AGENT_RUN_STARTED",
            "AGENT_ITEMS_REVIEWED",
        ]
