"""Phase 2 asynchronous evidence processing and projections.

Revision ID: 0002_phase2
Revises: 0001_phase1
Create Date: 2026-08-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_phase2"
down_revision: str | None = "0001_phase1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE ingestion.artifact_versions
            ADD COLUMN scan_result text,
            ADD COLUMN classification text,
            ADD COLUMN classification_confidence numeric(5,4),
            ADD COLUMN extracted_text_sha256 bytea,
            ADD COLUMN chunk_count integer NOT NULL DEFAULT 0 CHECK (chunk_count >= 0),
            ADD COLUMN processing_started_at timestamptz,
            ADD COLUMN processing_completed_at timestamptz,
            ADD CONSTRAINT artifact_version_classification_confidence_check
                CHECK (
                    classification_confidence IS NULL
                    OR classification_confidence BETWEEN 0 AND 1
                ),
            ADD CONSTRAINT artifact_version_extracted_hash_check
                CHECK (
                    extracted_text_sha256 IS NULL
                    OR octet_length(extracted_text_sha256) = 32
                ),
            ADD CONSTRAINT artifact_versions_tenant_packet_id_unique
                UNIQUE (tenant_id, packet_id, id);

        CREATE TABLE ingestion.processing_jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^job_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            artifact_version_id uuid NOT NULL,
            state text NOT NULL DEFAULT 'QUEUED' CHECK (state IN (
                'QUEUED','RUNNING','READY','MANUAL_REVIEW','FAILED','CANCELLED'
            )),
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 10),
            last_error_code text,
            last_error_message text,
            next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            dispatched_at timestamptz,
            lease_expires_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            started_at timestamptz,
            completed_at timestamptz,
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, packet_id, artifact_version_id)
                REFERENCES ingestion.artifact_versions(tenant_id, packet_id, id)
                    ON DELETE CASCADE,
            UNIQUE (artifact_version_id)
        );
        CREATE INDEX processing_jobs_dispatch_idx
            ON ingestion.processing_jobs (next_attempt_at, created_at)
            WHERE state = 'QUEUED';
        CREATE INDEX processing_jobs_packet_idx
            ON ingestion.processing_jobs (tenant_id, packet_id, updated_at DESC);

        INSERT INTO ingestion.processing_jobs (
            public_id, tenant_id, packet_id, artifact_version_id
        )
        SELECT
            'job_' || replace(gen_random_uuid()::text, '-', ''),
            tenant_id,
            packet_id,
            id
        FROM ingestion.artifact_versions
        WHERE processing_status IN ('QUARANTINED','FAILED')
        ON CONFLICT (artifact_version_id) DO NOTHING;

        CREATE TABLE ingestion.processing_attempts (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            job_id uuid NOT NULL REFERENCES ingestion.processing_jobs(id) ON DELETE CASCADE,
            attempt_number integer NOT NULL CHECK (attempt_number >= 1),
            status text NOT NULL CHECK (status IN (
                'RUNNING','READY','MANUAL_REVIEW','FAILED'
            )),
            error_code text,
            started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            completed_at timestamptz,
            UNIQUE (job_id, attempt_number)
        );

        CREATE TABLE ingestion.evidence_chunks (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^chk_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            artifact_version_id uuid NOT NULL,
            ordinal integer NOT NULL CHECK (ordinal >= 0),
            content text NOT NULL CHECK (char_length(content) BETWEEN 1 AND 8000),
            content_sha256 bytea NOT NULL CHECK (octet_length(content_sha256) = 32),
            source_locator jsonb NOT NULL,
            embedding_model text NOT NULL DEFAULT 'local-hash-v1',
            qdrant_point_id uuid NOT NULL UNIQUE,
            indexed_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, packet_id, artifact_version_id)
                REFERENCES ingestion.artifact_versions(tenant_id, packet_id, id)
                    ON DELETE CASCADE,
            UNIQUE (artifact_version_id, ordinal)
        );
        CREATE INDEX evidence_chunks_packet_idx
            ON ingestion.evidence_chunks (tenant_id, packet_id, artifact_version_id, ordinal);

        ALTER TABLE platform.outbox
            ADD COLUMN topic text NOT NULL DEFAULT 'promotion.evidence.lifecycle.v1',
            ADD COLUMN last_error text;

        CREATE TABLE platform.inbox (
            consumer_name text NOT NULL,
            event_id uuid NOT NULL,
            event_type text NOT NULL,
            payload_hash bytea NOT NULL CHECK (octet_length(payload_hash) = 32),
            status text NOT NULL DEFAULT 'RECEIVED' CHECK (status IN (
                'RECEIVED','PROCESSED','FAILED'
            )),
            received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            processed_at timestamptz,
            error_code text,
            PRIMARY KEY (consumer_name, event_id)
        );

        CREATE TABLE platform.event_log (
            event_id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES identity.tenants(id),
            aggregate_type text NOT NULL,
            aggregate_id text NOT NULL,
            event_type text NOT NULL,
            schema_version integer NOT NULL CHECK (schema_version >= 1),
            payload jsonb NOT NULL,
            occurred_at timestamptz NOT NULL,
            consumed_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX event_log_tenant_type_idx
            ON platform.event_log (tenant_id, event_type, occurred_at DESC);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS platform.event_log;
        DROP TABLE IF EXISTS platform.inbox;
        ALTER TABLE platform.outbox DROP COLUMN IF EXISTS last_error;
        ALTER TABLE platform.outbox DROP COLUMN IF EXISTS topic;
        DROP TABLE IF EXISTS ingestion.evidence_chunks;
        DROP TABLE IF EXISTS ingestion.processing_attempts;
        DROP TABLE IF EXISTS ingestion.processing_jobs;
        ALTER TABLE ingestion.artifact_versions
            DROP CONSTRAINT IF EXISTS artifact_versions_tenant_packet_id_unique,
            DROP CONSTRAINT IF EXISTS artifact_version_extracted_hash_check,
            DROP CONSTRAINT IF EXISTS artifact_version_classification_confidence_check,
            DROP COLUMN IF EXISTS processing_completed_at,
            DROP COLUMN IF EXISTS processing_started_at,
            DROP COLUMN IF EXISTS chunk_count,
            DROP COLUMN IF EXISTS extracted_text_sha256,
            DROP COLUMN IF EXISTS classification_confidence,
            DROP COLUMN IF EXISTS classification,
            DROP COLUMN IF EXISTS scan_result;
        """
    )
