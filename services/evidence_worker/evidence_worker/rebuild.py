import warnings
from dataclasses import dataclass
from uuid import UUID

import psycopg
from promotion_gateway.config import Settings
from qdrant_client import QdrantClient, models

from evidence_worker.embeddings import local_hash_embedding


@dataclass(frozen=True, slots=True)
class RebuildReport:
    collection: str
    canonical_chunks: int
    indexed_points: int


def _database_dsn(settings: Settings) -> str:
    return settings.database_url.get_secret_value().replace(
        "postgresql+psycopg://", "postgresql://", 1
    )


def rebuild_vector_index(
    settings: Settings,
    *,
    collection: str | None = None,
    replace: bool = False,
) -> RebuildReport:
    target = collection or settings.qdrant_evidence_collection
    if not target or len(target) > 200:
        raise ValueError("Qdrant collection name is invalid")
    api_key = settings.qdrant_api_key.get_secret_value().strip() or None
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="Api key is used with an insecure connection.",
            category=UserWarning,
        )
        client = QdrantClient(
            url=settings.qdrant_url,
            api_key=api_key,
            timeout=30,
            check_compatibility=False,
        )
    exists = client.collection_exists(target)
    if exists and not replace:
        raise ValueError("target collection exists; pass replace=True explicitly")

    with psycopg.connect(_database_dsn(settings)) as connection:
        rows = connection.execute(
            """
            SELECT c.qdrant_point_id,c.public_id,c.ordinal,c.content,c.source_locator,
                   c.tenant_id,c.packet_id,p.public_id AS packet_public_id,
                   av.artifact_id,a.public_id AS artifact_public_id,
                   c.artifact_version_id,av.public_id AS artifact_version_public_id
            FROM ingestion.evidence_chunks c
            JOIN ingestion.artifact_versions av ON av.id=c.artifact_version_id
            JOIN ingestion.artifacts a ON a.id=av.artifact_id
            JOIN packet.packets p ON p.id=c.packet_id
            WHERE av.processing_status='READY'
            ORDER BY c.tenant_id,c.packet_id,c.artifact_version_id,c.ordinal
            """
        ).fetchall()

    if exists:
        client.delete_collection(target)
    client.create_collection(
        collection_name=target,
        vectors_config=models.VectorParams(
            size=settings.evidence_embedding_dimensions,
            distance=models.Distance.COSINE,
        ),
        on_disk_payload=True,
    )
    batch: list[models.PointStruct] = []
    for row in rows:
        (
            point_id,
            chunk_id,
            ordinal,
            content,
            source_locator,
            tenant_id,
            packet_id,
            packet_public_id,
            artifact_id,
            artifact_public_id,
            artifact_version_id,
            artifact_version_public_id,
        ) = row
        batch.append(
            models.PointStruct(
                id=str(UUID(str(point_id))),
                vector=local_hash_embedding(
                    str(content), settings.evidence_embedding_dimensions
                ),
                payload={
                    "tenant_id": str(tenant_id),
                    "packet_id": str(packet_id),
                    "packet_public_id": str(packet_public_id),
                    "artifact_id": str(artifact_id),
                    "artifact_public_id": str(artifact_public_id),
                    "artifact_version_id": str(artifact_version_id),
                    "artifact_version_public_id": str(artifact_version_public_id),
                    "chunk_id": str(chunk_id),
                    "ordinal": int(ordinal),
                    "source_locator": dict(source_locator),
                },
            )
        )
        if len(batch) >= 256:
            client.upsert(collection_name=target, points=batch, wait=True)
            batch.clear()
    if batch:
        client.upsert(collection_name=target, points=batch, wait=True)
    count = client.count(collection_name=target, exact=True).count
    if count != len(rows):
        raise RuntimeError(
            f"Qdrant rebuild count mismatch: expected {len(rows)}, found {count}"
        )
    return RebuildReport(
        collection=target,
        canonical_chunks=len(rows),
        indexed_points=count,
    )
