import warnings

from promotion_gateway.config import Settings
from qdrant_client import QdrantClient, models

from evidence_worker.embeddings import local_hash_embedding
from evidence_worker.models import ArtifactJob, ChunkDraft


class EvidenceVectorStore:
    def __init__(self, settings: Settings) -> None:
        api_key = settings.qdrant_api_key.get_secret_value().strip() or None
        if settings.app_env == "production" and settings.qdrant_url.startswith("http://"):
            raise ValueError("Production Qdrant must use HTTPS")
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

    def _ensure_collection(self) -> None:
        if self._client.collection_exists(self._collection):
            return
        self._client.create_collection(
            collection_name=self._collection,
            vectors_config=models.VectorParams(
                size=self._dimensions,
                distance=models.Distance.COSINE,
            ),
            on_disk_payload=True,
        )

    def upsert(self, job: ArtifactJob, chunks: list[ChunkDraft]) -> None:
        self._ensure_collection()
        points = [
            models.PointStruct(
                id=str(chunk.qdrant_point_id),
                vector=local_hash_embedding(chunk.content, self._dimensions),
                payload={
                    "tenant_id": str(job.tenant_id),
                    "packet_id": str(job.packet_id),
                    "packet_public_id": job.packet_public_id,
                    "artifact_id": str(job.artifact_id),
                    "artifact_public_id": job.artifact_public_id,
                    "artifact_version_id": str(job.artifact_version_id),
                    "artifact_version_public_id": job.artifact_version_public_id,
                    "chunk_id": chunk.public_id,
                    "ordinal": chunk.ordinal,
                    "source_locator": chunk.source_locator,
                },
            )
            for chunk in chunks
        ]
        if points:
            self._client.upsert(
                collection_name=self._collection,
                points=points,
                wait=True,
            )

    def count_artifact_version(self, artifact_version_id: str) -> int:
        self._ensure_collection()
        result = self._client.count(
            collection_name=self._collection,
            count_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="artifact_version_public_id",
                        match=models.MatchValue(value=artifact_version_id),
                    )
                ]
            ),
            exact=True,
        )
        return result.count

    def delete_artifact_version(self, artifact_version_id: str) -> None:
        if not self._client.collection_exists(self._collection):
            return
        self._client.delete(
            collection_name=self._collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="artifact_version_public_id",
                            match=models.MatchValue(value=artifact_version_id),
                        )
                    ]
                )
            ),
            wait=True,
        )
