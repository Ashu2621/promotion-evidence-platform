import hashlib
import json
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from confluent_kafka import Consumer, KafkaError, KafkaException, Producer
from promotion_gateway.config import Settings, get_settings
from psycopg.rows import dict_row

_TOPIC_PATTERN = re.compile(r"^[a-zA-Z0-9._-]{3,249}$")


def _database_dsn(settings: Settings) -> str:
    return settings.database_url.get_secret_value().replace(
        "postgresql+psycopg://",
        "postgresql://",
        1,
    )


def _event_envelope(row: Mapping[str, Any]) -> dict[str, Any]:
    created_at = row["created_at"]
    if not isinstance(created_at, datetime):
        raise ValueError("outbox event timestamp is invalid")
    return {
        "id": str(row["id"]),
        "schema_version": int(row["schema_version"]),
        "event_type": str(row["event_type"]),
        "aggregate": {
            "type": str(row["aggregate_type"]),
            "id": str(row["aggregate_id"]),
        },
        "tenant_id": str(row["tenant_id"]),
        "correlation_id": str(row["correlation_id"]),
        "occurred_at": created_at.isoformat(),
        "payload": row["payload"],
    }


class OutboxPublisher:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._dsn = _database_dsn(self._settings)
        producer_config = self._settings.kafka_client_config | {
                "client.id": "promotion-evidence-outbox-v1",
                "enable.idempotence": True,
                "acks": "all",
                "compression.type": "zstd",
                "message.timeout.ms": 10_000,
            }
        self._producer = Producer(producer_config)

    def publish_batch(self, limit: int = 100) -> int:
        results: dict[UUID, str | None] = {}
        with psycopg.connect(self._dsn, row_factory=dict_row) as connection:
            rows = connection.execute(
                """
                SELECT id, tenant_id, aggregate_type, aggregate_id, event_type,
                       schema_version, payload, correlation_id, created_at, topic
                FROM platform.outbox
                WHERE published_at IS NULL AND next_attempt_at <= clock_timestamp()
                ORDER BY created_at, id
                FOR UPDATE SKIP LOCKED
                LIMIT %s
                """,
                (limit,),
            ).fetchall()
            for row in rows:
                event_id = row["id"]
                topic = str(row["topic"])
                if not _TOPIC_PATTERN.fullmatch(topic):
                    results[event_id] = "INVALID_TOPIC"
                    continue
                encoded = json.dumps(
                    _event_envelope(row),
                    separators=(",", ":"),
                    sort_keys=True,
                ).encode("utf-8")

                def delivered(error: Any, _message: Any, *, delivery_id: UUID = event_id) -> None:
                    results[delivery_id] = None if error is None else type(error).__name__

                self._producer.produce(
                    topic=topic,
                    key=str(row["aggregate_id"]).encode("utf-8"),
                    value=encoded,
                    headers={
                        "event_id": str(event_id),
                        "event_type": str(row["event_type"]),
                    },
                    on_delivery=delivered,
                )
                self._producer.poll(0)
            outstanding = self._producer.flush(10)
            if outstanding:
                for row in rows:
                    results.setdefault(row["id"], "DELIVERY_TIMEOUT")
            published = 0
            for row in rows:
                error = results.get(row["id"], "DELIVERY_UNKNOWN")
                if error is None:
                    connection.execute(
                        """
                        UPDATE platform.outbox
                        SET published_at=clock_timestamp(), attempts=attempts+1,
                            last_error=NULL
                        WHERE id=%s
                        """,
                        (row["id"],),
                    )
                    published += 1
                else:
                    connection.execute(
                        """
                        UPDATE platform.outbox
                        SET attempts=attempts+1, last_error=%s,
                            next_attempt_at=clock_timestamp() + interval '15 seconds'
                        WHERE id=%s
                        """,
                        (str(error)[:200], row["id"]),
                    )
            return published


class LifecycleInboxConsumer:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._dsn = _database_dsn(self._settings)
        self._consumer_name = self._settings.kafka_consumer_group
        consumer_config = self._settings.kafka_client_config | {
                "group.id": self._consumer_name,
                "auto.offset.reset": "earliest",
                "enable.auto.commit": False,
                "isolation.level": "read_committed",
            }
        self._consumer = Consumer(consumer_config)
        self._consumer.subscribe([self._settings.kafka_evidence_topic])

    def close(self) -> None:
        self._consumer.close()

    def consume_one(self, timeout_seconds: float = 5.0) -> bool:
        message = self._consumer.poll(timeout_seconds)
        if message is None:
            return False
        kafka_error = message.error()
        if kafka_error is not None:
            if kafka_error.code() == KafkaError._PARTITION_EOF:
                return False
            raise KafkaException(kafka_error)
        message_value = message.value()
        if message_value is None:
            raise ValueError("Kafka lifecycle event has no value")
        encoded = bytes(message_value)
        event = json.loads(encoded)
        event_id = UUID(str(event["id"]))
        payload_hash = hashlib.sha256(encoded).digest()
        with psycopg.connect(self._dsn) as connection:
            inserted = connection.execute(
                """
                INSERT INTO platform.inbox (
                    consumer_name, event_id, event_type, payload_hash
                ) VALUES (%s, %s, %s, %s)
                ON CONFLICT (consumer_name, event_id) DO NOTHING
                RETURNING event_id
                """,
                (
                    self._consumer_name,
                    event_id,
                    str(event["event_type"]),
                    payload_hash,
                ),
            ).fetchone()
            if inserted is not None:
                aggregate = event["aggregate"]
                connection.execute(
                    """
                    INSERT INTO platform.event_log (
                        event_id, tenant_id, aggregate_type, aggregate_id,
                        event_type, schema_version, payload, occurred_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (event_id) DO NOTHING
                    """,
                    (
                        event_id,
                        UUID(str(event["tenant_id"])),
                        str(aggregate["type"]),
                        str(aggregate["id"]),
                        str(event["event_type"]),
                        int(event["schema_version"]),
                        json.dumps(event["payload"], separators=(",", ":")),
                        datetime.fromisoformat(str(event["occurred_at"])),
                    ),
                )
                connection.execute(
                    """
                    UPDATE platform.inbox
                    SET status='PROCESSED', processed_at=clock_timestamp()
                    WHERE consumer_name=%s AND event_id=%s
                    """,
                    (self._consumer_name, event_id),
                )
            else:
                stored_hash = connection.execute(
                    """
                    SELECT payload_hash FROM platform.inbox
                    WHERE consumer_name=%s AND event_id=%s
                    """,
                    (self._consumer_name, event_id),
                ).fetchone()
                if stored_hash is None or bytes(stored_hash[0]) != payload_hash:
                    raise ValueError("Kafka event ID was replayed with different content")
        self._consumer.commit(message=message, asynchronous=False)
        return True
