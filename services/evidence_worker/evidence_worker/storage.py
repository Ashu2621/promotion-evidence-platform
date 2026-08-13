from urllib.parse import urlparse

from minio import Minio
from promotion_gateway.config import Settings


class WorkerObjectStorage:
    def __init__(self, settings: Settings) -> None:
        endpoint = urlparse(settings.minio_endpoint)
        if endpoint.scheme not in {"http", "https"} or not endpoint.netloc:
            raise ValueError("MINIO_ENDPOINT must be an HTTP(S) URL")
        self._client = Minio(
            endpoint.netloc,
            access_key=settings.minio_access_key.get_secret_value(),
            secret_key=settings.minio_secret_key.get_secret_value(),
            secure=endpoint.scheme == "https",
        )
        self._bucket = settings.minio_bucket

    def get(self, object_key: str) -> bytes:
        response = self._client.get_object(self._bucket, object_key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()
