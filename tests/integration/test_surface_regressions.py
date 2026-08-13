import httpx
import pytest
from promotion_gateway.app import create_app


@pytest.mark.integration
@pytest.mark.asyncio
async def test_packet_search_accepts_literal_wildcards_and_backslash() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
        for query in ("%", "_", "\\", "packet"):
            response = await client.get(
                "/api/v1/packets", params={"limit": 3, "query": query}
            )
            assert response.status_code == 200, response.text
            assert "items" in response.json()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_packet_aggregates_and_evidence_cursor_match_canonical_views() -> None:
    packet_id = "pkt_-NP4oOJKe4qmd2dmyfhWYA"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        await client.post("/api/v1/auth/demo/session", json={"persona": "employee"})
        packet = (await client.get(f"/api/v1/packets/{packet_id}")).json()
        coverage = (await client.get(f"/api/v1/packets/{packet_id}/coverage")).json()
        reviews = (await client.get(f"/api/v1/packets/{packet_id}/reviews")).json()
        status = (await client.get(f"/api/v1/packets/{packet_id}/status")).json()

        assert packet["coverage"] == coverage["summary"]
        assert packet["pending_reviews"] == sum(
            item["status"] == "PENDING" for item in reviews["items"]
        )
        assert status["coverage"] == coverage["summary"]
        assert status["pending_reviews"] == packet["pending_reviews"]

        first = await client.get(
            f"/api/v1/packets/{packet_id}/evidence/chunks", params={"limit": 1}
        )
        assert first.status_code == 200, first.text
        first_body = first.json()
        if first_body["has_more"]:
            assert first_body["next_cursor"]
            second = await client.get(
                f"/api/v1/packets/{packet_id}/evidence/chunks",
                params={"limit": 1, "cursor": first_body["next_cursor"]},
            )
            assert second.status_code == 200, second.text
            assert second.json()["items"][0]["id"] != first_body["items"][0]["id"]
