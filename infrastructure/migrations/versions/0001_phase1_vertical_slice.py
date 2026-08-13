"""Phase 1 packet and artifact vertical slice.

Revision ID: 0001_phase1
Revises: None
Create Date: 2026-08-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001_phase1"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE EXTENSION IF NOT EXISTS pgcrypto;
        CREATE EXTENSION IF NOT EXISTS citext;

        CREATE SCHEMA IF NOT EXISTS identity;
        CREATE SCHEMA IF NOT EXISTS catalog;
        CREATE SCHEMA IF NOT EXISTS packet;
        CREATE SCHEMA IF NOT EXISTS ingestion;
        CREATE SCHEMA IF NOT EXISTS platform;

        CREATE TABLE identity.tenants (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^ten_[A-Za-z0-9_-]{6,64}$'),
            name text NOT NULL CHECK (char_length(name) BETWEEN 3 AND 120),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );

        CREATE TABLE identity.users (
            id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES identity.tenants(id),
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^usr_[A-Za-z0-9_-]{6,64}$'),
            email citext NOT NULL,
            display_name text NOT NULL CHECK (char_length(display_name) BETWEEN 1 AND 120),
            persona text NOT NULL CHECK (persona IN ('employee', 'reviewer')),
            status text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'DISABLED')),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (tenant_id, email),
            UNIQUE (tenant_id, id)
        );

        CREATE TABLE identity.user_scopes (
            tenant_id uuid NOT NULL,
            user_id uuid NOT NULL,
            scope text NOT NULL CHECK (scope ~ '^[a-z]+:[a-z]+$'),
            PRIMARY KEY (tenant_id, user_id, scope),
            FOREIGN KEY (tenant_id, user_id)
                REFERENCES identity.users(tenant_id, id) ON DELETE CASCADE
        );

        CREATE TABLE catalog.rubric_versions (
            id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES identity.tenants(id),
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^rub_[A-Za-z0-9_-]{6,64}$'),
            name text NOT NULL,
            version integer NOT NULL CHECK (version >= 1),
            status text NOT NULL CHECK (status IN ('ACTIVE', 'RETIRED')),
            definition jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (tenant_id, id)
        );

        CREATE TABLE catalog.template_versions (
            id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES identity.tenants(id),
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^tpl_[A-Za-z0-9_-]{6,64}$'),
            name text NOT NULL,
            version integer NOT NULL CHECK (version >= 1),
            status text NOT NULL CHECK (status IN ('ACTIVE', 'RETIRED')),
            schema_version integer NOT NULL DEFAULT 1 CHECK (schema_version >= 1),
            capabilities jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (tenant_id, id)
        );

        CREATE TABLE packet.packets (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^pkt_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL REFERENCES identity.tenants(id),
            title text NOT NULL CHECK (char_length(title) BETWEEN 3 AND 120),
            target_role text NOT NULL CHECK (char_length(target_role) BETWEEN 1 AND 120),
            target_level text NOT NULL CHECK (char_length(target_level) BETWEEN 1 AND 40),
            rubric_version_id uuid NOT NULL,
            template_version_id uuid NOT NULL,
            status text NOT NULL DEFAULT 'DRAFT' CHECK (status IN (
                'DRAFT', 'EVIDENCE_PROCESSING', 'EVIDENCE_REVIEW', 'CLAIM_REVIEW',
                'DOCUMENT_REVIEW', 'EXPORTING', 'VERIFYING', 'MANUAL_REVIEW',
                'RECOVERY_REQUIRED', 'COMPLETE', 'ARCHIVED'
            )),
            created_by uuid NOT NULL,
            current_document_id uuid,
            version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            archived_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, created_by) REFERENCES identity.users(tenant_id, id),
            FOREIGN KEY (tenant_id, rubric_version_id)
                REFERENCES catalog.rubric_versions(tenant_id, id),
            FOREIGN KEY (tenant_id, template_version_id)
                REFERENCES catalog.template_versions(tenant_id, id),
            UNIQUE (tenant_id, id)
        );
        CREATE INDEX packets_tenant_updated_idx
            ON packet.packets (tenant_id, updated_at DESC, public_id DESC)
            WHERE archived_at IS NULL;
        CREATE INDEX packets_tenant_status_idx
            ON packet.packets (tenant_id, status, updated_at DESC);

        CREATE TABLE ingestion.artifacts (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^art_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            logical_name text NOT NULL CHECK (char_length(logical_name) BETWEEN 1 AND 255),
            declared_type text NOT NULL CHECK (
                declared_type IN ('PDF','DOCX','MARKDOWN','TEXT','KPI_CSV')
            ),
            status text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','RETIRED')),
            created_by uuid NOT NULL,
            version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            retired_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id) REFERENCES packet.packets(tenant_id, id),
            FOREIGN KEY (tenant_id, created_by) REFERENCES identity.users(tenant_id, id),
            UNIQUE (tenant_id, packet_id, id)
        );

        CREATE TABLE ingestion.artifact_versions (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^av_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            artifact_id uuid NOT NULL,
            version_number integer NOT NULL CHECK (version_number >= 1),
            object_key text NOT NULL UNIQUE,
            filename text NOT NULL CHECK (char_length(filename) BETWEEN 1 AND 255),
            media_type text NOT NULL CHECK (char_length(media_type) BETWEEN 1 AND 120),
            size_bytes bigint NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 26214400),
            sha256 bytea NOT NULL CHECK (octet_length(sha256) = 32),
            processing_status text NOT NULL CHECK (processing_status IN (
                'QUARANTINED','SCANNING','PARSING','INDEXING','READY',
                'DUPLICATE','REJECTED','FAILED','RETIRED'
            )),
            error_code text,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id, artifact_id)
                REFERENCES ingestion.artifacts(tenant_id, packet_id, id),
            UNIQUE (artifact_id, version_number),
            UNIQUE (tenant_id, packet_id, sha256)
        );
        CREATE INDEX artifact_versions_status_idx
            ON ingestion.artifact_versions (
                tenant_id, packet_id, processing_status, created_at DESC
            );

        CREATE TABLE platform.idempotency_records (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL,
            actor_id uuid NOT NULL,
            operation text NOT NULL CHECK (char_length(operation) BETWEEN 3 AND 100),
            idempotency_key text NOT NULL CHECK (char_length(idempotency_key) BETWEEN 16 AND 128),
            request_hash bytea NOT NULL CHECK (octet_length(request_hash) = 32),
            state text NOT NULL DEFAULT 'PENDING' CHECK (state IN ('PENDING','COMPLETED')),
            response_status integer CHECK (response_status BETWEEN 200 AND 599),
            response_body jsonb,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            expires_at timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '24 hours'),
            FOREIGN KEY (tenant_id, actor_id) REFERENCES identity.users(tenant_id, id),
            UNIQUE (tenant_id, actor_id, operation, idempotency_key)
        );
        ALTER TABLE platform.idempotency_records ADD CONSTRAINT idempotency_completion_check
            CHECK (
                (state = 'PENDING' AND response_status IS NULL AND response_body IS NULL)
                OR (
                    state = 'COMPLETED'
                    AND response_status IS NOT NULL
                    AND response_body IS NOT NULL
                )
            );
        CREATE INDEX idempotency_expiry_idx ON platform.idempotency_records (expires_at);

        CREATE TABLE platform.outbox (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES identity.tenants(id),
            aggregate_type text NOT NULL,
            aggregate_id text NOT NULL,
            event_type text NOT NULL,
            schema_version integer NOT NULL DEFAULT 1 CHECK (schema_version >= 1),
            payload jsonb NOT NULL,
            correlation_id text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            published_at timestamptz,
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX outbox_dispatch_idx
            ON platform.outbox (next_attempt_at, created_at) WHERE published_at IS NULL;

        REVOKE CREATE ON SCHEMA public FROM PUBLIC;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS platform.outbox;
        DROP TABLE IF EXISTS platform.idempotency_records;
        DROP TABLE IF EXISTS ingestion.artifact_versions;
        DROP TABLE IF EXISTS ingestion.artifacts;
        DROP TABLE IF EXISTS packet.packets;
        DROP TABLE IF EXISTS catalog.template_versions;
        DROP TABLE IF EXISTS catalog.rubric_versions;
        DROP TABLE IF EXISTS identity.user_scopes;
        DROP TABLE IF EXISTS identity.users;
        DROP TABLE IF EXISTS identity.tenants;
        """
    )
