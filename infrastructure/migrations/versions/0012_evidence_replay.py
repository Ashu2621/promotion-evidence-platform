"""Tamper-evident agent event history for Evidence Replay.

Revision ID: 0012_proof
Revises: 0011_chat
Create Date: 2026-08-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012_proof"
down_revision: str | None = "0011_chat"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS agent_run_events_append_only ON agent.run_events;

        ALTER TABLE agent.run_events
            ADD COLUMN previous_hash bytea,
            ADD COLUMN record_hash bytea;

        DO $$
        DECLARE
            run_key record;
            event_row record;
            prior bytea;
            calculated bytea;
        BEGIN
            FOR run_key IN
                SELECT DISTINCT tenant_id, run_id FROM agent.run_events
            LOOP
                prior := NULL;
                FOR event_row IN
                    SELECT sequence_id,event_id,actor_id,event_type,payload
                    FROM agent.run_events
                    WHERE tenant_id=run_key.tenant_id AND run_id=run_key.run_id
                    ORDER BY sequence_id
                LOOP
                    calculated := digest(
                        coalesce(encode(prior, 'hex'), '') || '|' ||
                        event_row.event_id::text || '|' || event_row.actor_id::text || '|' ||
                        event_row.event_type || '|' || event_row.payload::text,
                        'sha256'
                    );
                    UPDATE agent.run_events
                    SET previous_hash=prior,record_hash=calculated
                    WHERE sequence_id=event_row.sequence_id;
                    prior := calculated;
                END LOOP;
            END LOOP;
        END;
        $$;

        ALTER TABLE agent.run_events
            ALTER COLUMN record_hash SET NOT NULL,
            ADD CONSTRAINT agent_run_events_previous_hash_length CHECK (
                previous_hash IS NULL OR octet_length(previous_hash)=32
            ),
            ADD CONSTRAINT agent_run_events_record_hash_length CHECK (
                octet_length(record_hash)=32
            );

        CREATE FUNCTION agent.prepare_run_event() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE
            prior bytea;
        BEGIN
            PERFORM pg_advisory_xact_lock(hashtextextended(
                NEW.tenant_id::text || ':' || NEW.run_id::text, 0
            ));
            SELECT record_hash INTO prior
            FROM agent.run_events
            WHERE tenant_id=NEW.tenant_id AND run_id=NEW.run_id
            ORDER BY sequence_id DESC LIMIT 1;
            NEW.previous_hash := prior;
            NEW.record_hash := digest(
                coalesce(encode(prior, 'hex'), '') || '|' || NEW.event_id::text || '|' ||
                NEW.actor_id::text || '|' || NEW.event_type || '|' || NEW.payload::text,
                'sha256'
            );
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER agent_run_event_hash_before_insert
            BEFORE INSERT ON agent.run_events
            FOR EACH ROW EXECUTE FUNCTION agent.prepare_run_event();
        CREATE TRIGGER agent_run_events_append_only
            BEFORE UPDATE OR DELETE ON agent.run_events
            FOR EACH ROW EXECUTE FUNCTION review.reject_mutation();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS agent_run_events_append_only ON agent.run_events;
        DROP TRIGGER IF EXISTS agent_run_event_hash_before_insert ON agent.run_events;
        DROP FUNCTION IF EXISTS agent.prepare_run_event();
        ALTER TABLE agent.run_events
            DROP CONSTRAINT IF EXISTS agent_run_events_record_hash_length,
            DROP CONSTRAINT IF EXISTS agent_run_events_previous_hash_length,
            DROP COLUMN IF EXISTS record_hash,
            DROP COLUMN IF EXISTS previous_hash;
        CREATE TRIGGER agent_run_events_append_only
            BEFORE UPDATE OR DELETE ON agent.run_events
            FOR EACH ROW EXECUTE FUNCTION review.reject_mutation();
        """
    )
