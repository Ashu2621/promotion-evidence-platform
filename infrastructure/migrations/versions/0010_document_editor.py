"""Durable identity-preserving document editor state.

Revision ID: 0010_editor
Revises: 0009_agent
Create Date: 2026-08-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010_editor"
down_revision: str | None = "0009_agent"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE packet.document_versions
            ADD COLUMN edit_version integer NOT NULL DEFAULT 1 CHECK (edit_version >= 1),
            ADD COLUMN touched_chunk_ids jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (
                jsonb_typeof(touched_chunk_ids)='array'
            );

        CREATE TABLE review.document_content_edits (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^dce_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            document_id uuid NOT NULL,
            actor_id uuid NOT NULL,
            base_edit_version integer NOT NULL CHECK (base_edit_version >= 1),
            result_edit_version integer NOT NULL CHECK (result_edit_version=base_edit_version+1),
            before_sha256 bytea NOT NULL CHECK (octet_length(before_sha256)=32),
            after_sha256 bytea NOT NULL CHECK (octet_length(after_sha256)=32),
            touched_chunk_ids jsonb NOT NULL CHECK (jsonb_typeof(touched_chunk_ids)='array'),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id, document_id)
                REFERENCES packet.document_versions(tenant_id, packet_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, actor_id) REFERENCES identity.users(tenant_id, id),
            UNIQUE (document_id, result_edit_version)
        );
        CREATE TRIGGER document_content_edits_append_only
            BEFORE UPDATE OR DELETE ON review.document_content_edits
            FOR EACH ROW EXECUTE FUNCTION review.reject_mutation();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS document_content_edits_append_only
            ON review.document_content_edits;
        DROP TABLE IF EXISTS review.document_content_edits;
        ALTER TABLE packet.document_versions
            DROP COLUMN IF EXISTS touched_chunk_ids,
            DROP COLUMN IF EXISTS edit_version;
        """
    )
