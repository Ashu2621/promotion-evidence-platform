import warnings
from dataclasses import dataclass
from uuid import UUID

from evidence_worker.embeddings import local_hash_embedding
from qdrant_client import QdrantClient, models

from promotion_gateway.config import Settings

_clients: dict[tuple[str, str, str, int, str], "TenantSafeVectorSearch"] = {}


@dataclass(frozen=True, slots=True)
class SearchHit:
    chunk_public_id: str
    score: float


class TenantSafeVectorSearch:
    def __init__(self, settings: Settings) -> None:
        if settings.app_env == "production" and settings.qdrant_url.startswith("http://"):
            raise ValueError("Production Qdrant must use HTTPS")
        api_key = settings.qdrant_api_key.get_secret_value().strip() or None
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message="Api key is used with an insecure connection.",
                category=UserWarning,
            )
            self._client = QdrantClient(
                url=settings.qdrant_url,
                api_key=api_key,
                timeout=10,
                check_compatibility=False,
            )
        self._collection = settings.qdrant_evidence_collection
        self._dimensions = settings.evidence_embedding_dimensions

    def ready(self) -> None:
        self._client.get_collections()

    def close(self) -> None:
        self._client.close()

    def search(
        self,
        *,
        tenant_id: UUID,
        packet_public_id: str,
        query: str,
        limit: int,
    ) -> list[SearchHit]:
        if not self._client.collection_exists(self._collection):
            return []
        response = self._client.query_points(
            collection_name=self._collection,
            query=local_hash_embedding(query, self._dimensions),
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="tenant_id",
                        match=models.MatchValue(value=str(tenant_id)),
                    ),
                    models.FieldCondition(
                        key="packet_public_id",
                        match=models.MatchValue(value=packet_public_id),
                    ),
                ]
            ),
            limit=limit,
            with_payload=True,
            with_vectors=False,
        )
        hits: list[SearchHit] = []
        for point in response.points:
            chunk_id = (point.payload or {}).get("chunk_id")
            if isinstance(chunk_id, str):
                hits.append(SearchHit(chunk_public_id=chunk_id, score=float(point.score)))
        return hits


def get_vector_search(settings: Settings) -> TenantSafeVectorSearch:
    key = (
        settings.qdrant_url,
        settings.qdrant_api_key.get_secret_value(),
        settings.qdrant_evidence_collection,
        settings.evidence_embedding_dimensions,
        settings.app_env,
    )
    searcher = _clients.get(key)
    if searcher is None:
        searcher = TenantSafeVectorSearch(settings)
        _clients[key] = searcher
    return searcher


def close_vector_search_clients() -> None:
    for client in _clients.values():
        client.close()
    _clients.clear()
