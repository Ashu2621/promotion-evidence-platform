import hashlib
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from promotion_gateway.errors import ApiError


def request_digest(value: Any) -> bytes:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).digest()


@dataclass(frozen=True, slots=True)
class Reservation:
    acquired: bool
    status_code: int | None = None
    response_body: dict[str, Any] | None = None


class IdempotencyRepository:
    async def reserve(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        operation: str,
        key: str,
        digest: bytes,
    ) -> Reservation:
        async with session.begin():
            # Opportunistically sweep a bounded batch on every reservation. The
            # indexed expiry column now both reclaims crashed PENDING work and
            # bounds completed replay storage without a separate privileged job.
            await session.execute(
                text(
                    """
                    DELETE FROM platform.idempotency_records
                    WHERE id IN (
                        SELECT id FROM platform.idempotency_records
                        WHERE expires_at <= clock_timestamp()
                        ORDER BY expires_at LIMIT 1000
                    )
                    """
                ),
            )
            inserted = await session.execute(
                text(
                    """
                    INSERT INTO platform.idempotency_records
                        (tenant_id, actor_id, operation, idempotency_key, request_hash)
                    VALUES (:tenant_id, :actor_id, :operation, :key, :digest)
                    ON CONFLICT (tenant_id, actor_id, operation, idempotency_key) DO NOTHING
                    RETURNING id
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "actor_id": actor_id,
                    "operation": operation,
                    "key": key,
                    "digest": digest,
                },
            )
            if inserted.scalar_one_or_none() is not None:
                return Reservation(acquired=True)
            existing = (
                await session.execute(
                    text(
                        """
                        SELECT request_hash, state, response_status, response_body
                        FROM platform.idempotency_records
                        WHERE tenant_id = :tenant_id AND actor_id = :actor_id
                          AND operation = :operation AND idempotency_key = :key
                        """
                    ),
                    {
                        "tenant_id": tenant_id,
                        "actor_id": actor_id,
                        "operation": operation,
                        "key": key,
                    },
                )
            ).mappings().one()
            if bytes(existing["request_hash"]) != digest:
                raise ApiError(
                    status_code=409,
                    code="IDEMPOTENCY_KEY_REUSED",
                    message="The idempotency key was already used with a different request.",
                )
            if existing["state"] == "PENDING":
                raise ApiError(
                    status_code=409,
                    code="REQUEST_IN_PROGRESS",
                    message="The original request is still in progress.",
                    retryable=True,
                    suggested_action="retry_with_same_key",
                )
            body = existing["response_body"]
            if not isinstance(body, dict):
                raise ApiError(
                    status_code=500,
                    code="INVALID_IDEMPOTENCY_RECORD",
                    message="The stored response could not be replayed safely.",
                )
            return Reservation(
                acquired=False,
                status_code=int(existing["response_status"]),
                response_body=body,
            )

    async def complete(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        operation: str,
        key: str,
        status_code: int,
        response_body: dict[str, Any],
    ) -> None:
        result = await session.execute(
            text(
                """
                UPDATE platform.idempotency_records
                SET state = 'COMPLETED', response_status = :status_code,
                    response_body = CAST(:response_body AS jsonb)
                WHERE tenant_id = :tenant_id AND actor_id = :actor_id
                  AND operation = :operation AND idempotency_key = :key
                  AND state = 'PENDING'
                RETURNING id
                """
            ),
            {
                "tenant_id": tenant_id,
                "actor_id": actor_id,
                "operation": operation,
                "key": key,
                "status_code": status_code,
                "response_body": json.dumps(response_body, separators=(",", ":")),
            },
        )
        if result.scalar_one_or_none() is None:
            raise RuntimeError("Idempotency reservation was not completed exactly once")

    async def release(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        operation: str,
        key: str,
    ) -> None:
        async with session.begin():
            await session.execute(
                text(
                    """
                    DELETE FROM platform.idempotency_records
                    WHERE tenant_id = :tenant_id AND actor_id = :actor_id
                      AND operation = :operation AND idempotency_key = :key
                      AND state = 'PENDING'
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "actor_id": actor_id,
                    "operation": operation,
                    "key": key,
                },
            )
