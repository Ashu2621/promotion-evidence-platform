import uuid
import warnings

import anyio
import pytest
from evidence_worker.rebuild import rebuild_vector_index
from promotion_gateway.config import get_settings
from qdrant_client import QdrantClient


@pytest.mark.integration
@pytest.mark.asyncio
async def test_qdrant_rebuild_matches_canonical_ready_chunks() -> None:
    settings = get_settings()
    collection = f"rebuild_acceptance_{uuid.uuid4().hex}"
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="Api key is used with an insecure connection.",
            category=UserWarning,
        )
        client = QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key.get_secret_value().strip() or None,
            check_compatibility=False,
        )
    try:
        report = await anyio.to_thread.run_sync(
            lambda: rebuild_vector_index(settings, collection=collection)
        )
        assert report.collection == collection
        assert report.canonical_chunks > 0
        assert report.indexed_points == report.canonical_chunks
        with pytest.raises(ValueError, match="exists"):
            await anyio.to_thread.run_sync(
                lambda: rebuild_vector_index(settings, collection=collection)
            )
    finally:
        if client.collection_exists(collection):
            client.delete_collection(collection)
