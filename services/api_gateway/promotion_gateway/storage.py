import asyncio
import io
from urllib.parse import urlparse

import anyio
from minio import Minio

from promotion_gateway.config import Settings, get_settings


class ObjectStorage:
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
        self._ready = False
        self._ready_lock = asyncio.Lock()

    async def _ensure_bucket(self) -> None:
        if self._ready:
            return
        async with self._ready_lock:
            exists = await anyio.to_thread.run_sync(self._client.bucket_exists, self._bucket)
            if not exists:
                await anyio.to_thread.run_sync(self._client.make_bucket, self._bucket)
            self._ready = True

    async def put(self, *, object_key: str, content: bytes, content_type: str) -> None:
        await self._ensure_bucket()

        def upload() -> None:
            self._client.put_object(
                self._bucket,
                object_key,
                io.BytesIO(content),
                len(content),
                content_type=content_type,
            )

        await anyio.to_thread.run_sync(upload)

    async def remove(self, object_key: str) -> None:
        await self._ensure_bucket()
        await anyio.to_thread.run_sync(self._client.remove_object, self._bucket, object_key)

    async def get(self, object_key: str) -> bytes:
        await self._ensure_bucket()

        def download() -> bytes:
            response = self._client.get_object(self._bucket, object_key)
            try:
                return response.read()
            finally:
                response.close()
                response.release_conn()

        return await anyio.to_thread.run_sync(download)

    async def exists(self, object_key: str) -> bool:
        await self._ensure_bucket()
        try:
            await anyio.to_thread.run_sync(self._client.stat_object, self._bucket, object_key)
        except Exception as exc:
            if getattr(exc, "code", None) in {"NoSuchKey", "NoSuchObject"}:
                return False
            raise
        return True


_storage: ObjectStorage | None = None


def get_object_storage() -> ObjectStorage:
    global _storage
    if _storage is None:
        _storage = ObjectStorage(get_settings())
    return _storage
