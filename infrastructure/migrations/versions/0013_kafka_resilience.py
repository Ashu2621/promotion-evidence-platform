"""Durable Kafka poison-message and outbox dead-letter handling.

Revision ID: 0013_kafka
Revises: 0012_proof
Create Date: 2026-08-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013_kafka"
down_revision: str | None = "0012_proof"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE platform.outbox
            ADD COLUMN dead_lettered_at timestamptz;

        DROP INDEX IF EXISTS platform.outbox_dispatch_idx;
        CREATE INDEX outbox_dispatch_idx
            ON platform.outbox (next_attempt_at, created_at)
            WHERE published_at IS NULL AND dead_lettered_at IS NULL;

        CREATE TABLE platform.kafka_dead_letters (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            consumer_name text NOT NULL,
            topic text NOT NULL,
            partition integer NOT NULL,
            message_offset bigint NOT NULL,
            message_key bytea,
            payload bytea NOT NULL,
            error_type text NOT NULL,
            error_message text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (consumer_name, topic, partition, message_offset)
        );
        CREATE INDEX kafka_dead_letters_created_idx
            ON platform.kafka_dead_letters (created_at DESC);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS platform.kafka_dead_letters;
        DROP INDEX IF EXISTS platform.outbox_dispatch_idx;
        CREATE INDEX outbox_dispatch_idx
            ON platform.outbox (next_attempt_at, created_at)
            WHERE published_at IS NULL;
        ALTER TABLE platform.outbox DROP COLUMN IF EXISTS dead_lettered_at;
        """
    )
