import asyncio
import hashlib
import io
from collections.abc import Iterator
from urllib.parse import urlparse

import anyio
from minio import Minio
from urllib3 import PoolManager, Retry, Timeout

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
            http_client=PoolManager(
                timeout=Timeout(connect=2.0, read=15.0),
                retries=Retry(total=2, backoff_factor=0.2),
            ),
        )
        self._bucket = settings.minio_bucket
        self._auto_create_bucket = settings.minio_auto_create_bucket
        self._ready = False
        self._ready_lock = asyncio.Lock()

    def _bucket_is_ready(self) -> bool:
        return self._ready

    async def _ensure_bucket(self) -> None:
        if self._bucket_is_ready():
            return
        async with self._ready_lock:
            if self._bucket_is_ready():
                return
            exists = await anyio.to_thread.run_sync(self._client.bucket_exists, self._bucket)
            if not exists:
                if not self._auto_create_bucket:
                    raise RuntimeError("The configured object-storage bucket does not exist")
                await anyio.to_thread.run_sync(self._client.make_bucket, self._bucket)
            self._ready = True

    async def ready(self) -> None:
        exists = await anyio.to_thread.run_sync(self._client.bucket_exists, self._bucket)
        if not exists:
            raise RuntimeError("The configured object-storage bucket does not exist")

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

    async def stream_verified(self, object_key: str, expected_sha256: bytes) -> Iterator[bytes]:
        await self._ensure_bucket()

        def chunks() -> Iterator[bytes]:
            response = self._client.get_object(self._bucket, object_key)
            digest = hashlib.sha256()
            try:
                for chunk in response.stream(amt=64 * 1024):
                    digest.update(chunk)
                    yield chunk
                if not digest.digest() == expected_sha256:
                    raise RuntimeError("Stored object failed its integrity check")
            finally:
                response.close()
                response.release_conn()

        return chunks()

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
