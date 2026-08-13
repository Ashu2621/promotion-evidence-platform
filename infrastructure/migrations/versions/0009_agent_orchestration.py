"""Durable agent-run metadata and immutable event history.

Revision ID: 0009_agent
Revises: 0008_phase6
Create Date: 2026-08-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_agent"
down_revision: str | None = "0008_phase6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE SCHEMA IF NOT EXISTS agent;

        CREATE TABLE agent.runs (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^run_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            checkpoint_thread_id text NOT NULL UNIQUE CHECK (
                char_length(checkpoint_thread_id) BETWEEN 8 AND 180
            ),
            source_packet_version integer NOT NULL CHECK (source_packet_version >= 1),
            status text NOT NULL CHECK (status IN (
                'STARTING','RUNNING','BRANCH_REQUIRED','AWAITING_REVIEW',
                'COMMITTING','COMPLETE','ESCALATED','FAILED'
            )),
            rule_pack jsonb NOT NULL CHECK (jsonb_typeof(rule_pack)='object'),
            changed_document_ids jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (
                jsonb_typeof(changed_document_ids)='array'
            ),
            previous_run_id uuid REFERENCES agent.runs(id),
            result_hash text CHECK (
                result_hash IS NULL OR result_hash='' OR result_hash ~ '^[a-f0-9]{64}$'
            ),
            metrics jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(metrics)='object'),
            created_by uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            completed_at timestamptz,
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, created_by) REFERENCES identity.users(tenant_id, id),
            UNIQUE (tenant_id, packet_id, id)
        );
        CREATE INDEX agent_runs_packet_idx
            ON agent.runs (tenant_id, packet_id, created_at DESC);

        CREATE TABLE agent.run_events (
            sequence_id bigserial PRIMARY KEY,
            event_id uuid NOT NULL UNIQUE,
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            run_id uuid NOT NULL,
            actor_id uuid NOT NULL,
            event_type text NOT NULL CHECK (event_type ~ '^[A-Z][A-Z0-9_]{2,80}$'),
            payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object'),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id, run_id)
                REFERENCES agent.runs(tenant_id, packet_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, actor_id) REFERENCES identity.users(tenant_id, id)
        );
        CREATE INDEX agent_run_events_idx
            ON agent.run_events (tenant_id, run_id, sequence_id);
        CREATE TRIGGER agent_run_events_append_only
            BEFORE UPDATE OR DELETE ON agent.run_events
            FOR EACH ROW EXECUTE FUNCTION review.reject_mutation();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS agent_run_events_append_only ON agent.run_events;
        DROP TABLE IF EXISTS agent.run_events;
        DROP TABLE IF EXISTS agent.runs;
        DROP SCHEMA IF EXISTS agent;
        """
    )

