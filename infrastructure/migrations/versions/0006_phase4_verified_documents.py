"""Phase 4 controlled documents and verified exports.

Revision ID: 0006_phase4
Revises: 0005_phase3
Create Date: 2026-08-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_phase4"
down_revision: str | None = "0005_phase3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE packet.document_versions (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^doc_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            version_number integer NOT NULL CHECK (version_number >= 1),
            title text NOT NULL CHECK (char_length(title) BETWEEN 3 AND 180),
            content_html text NOT NULL CHECK (char_length(content_html) BETWEEN 20 AND 2000000),
            content_sha256 bytea NOT NULL CHECK (octet_length(content_sha256)=32),
            source_packet_version integer NOT NULL CHECK (source_packet_version >= 1),
            status text NOT NULL DEFAULT 'IN_REVIEW' CHECK (
                status IN ('IN_REVIEW','APPROVED','SUPERSEDED')
            ),
            provider_mode text NOT NULL DEFAULT 'LOCAL' CHECK (
                provider_mode IN ('LOCAL','SUPERDOCS')
            ),
            provider_session_id text,
            provider_job_id text,
            created_by uuid NOT NULL,
            approved_by uuid,
            approved_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, created_by) REFERENCES identity.users(tenant_id, id),
            FOREIGN KEY (tenant_id, approved_by) REFERENCES identity.users(tenant_id, id),
            UNIQUE (tenant_id, packet_id, id),
            UNIQUE (packet_id, version_number),
            CHECK (
                (status <> 'APPROVED' AND approved_by IS NULL AND approved_at IS NULL)
                OR (status = 'APPROVED' AND approved_by IS NOT NULL AND approved_at IS NOT NULL)
            )
        );
        CREATE INDEX document_versions_packet_idx
            ON packet.document_versions (tenant_id, packet_id, version_number DESC);

        CREATE TABLE packet.document_claims (
            document_id uuid NOT NULL REFERENCES packet.document_versions(id) ON DELETE CASCADE,
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            claim_id uuid NOT NULL,
            ordinal integer NOT NULL CHECK (ordinal >= 1),
            criterion_title text NOT NULL,
            claim_snapshot text NOT NULL CHECK (char_length(claim_snapshot) BETWEEN 10 AND 1200),
            claim_sha256 bytea NOT NULL CHECK (octet_length(claim_sha256)=32),
            citation_marker text NOT NULL CHECK (citation_marker ~ '^\\[C[0-9]+\\]$'),
            citation_quote_snapshot text NOT NULL CHECK (
                char_length(citation_quote_snapshot) BETWEEN 1 AND 8000
            ),
            citation_quote_sha256 bytea NOT NULL CHECK (octet_length(citation_quote_sha256)=32),
            source_locator jsonb NOT NULL,
            artifact_filename text NOT NULL,
            PRIMARY KEY (document_id, claim_id),
            FOREIGN KEY (tenant_id, packet_id, document_id)
                REFERENCES packet.document_versions(tenant_id, packet_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, packet_id, claim_id)
                REFERENCES packet.claims(tenant_id, packet_id, id),
            UNIQUE (document_id, ordinal),
            UNIQUE (document_id, citation_marker)
        );

        CREATE TABLE review.document_proposals (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^dpr_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            document_id uuid NOT NULL,
            claim_id uuid NOT NULL,
            ordinal integer NOT NULL CHECK (ordinal >= 1),
            operation text NOT NULL DEFAULT 'INSERT' CHECK (operation='INSERT'),
            section_key text NOT NULL CHECK (section_key ~ '^[a-z][a-z0-9_]{2,63}$'),
            proposed_text text NOT NULL CHECK (char_length(proposed_text) BETWEEN 10 AND 1200),
            citation_marker text NOT NULL CHECK (citation_marker ~ '^\\[C[0-9]+\\]$'),
            status text NOT NULL DEFAULT 'PENDING' CHECK (
                status IN ('PENDING','APPROVED','REJECTED','SUPERSEDED')
            ),
            version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, packet_id, document_id)
                REFERENCES packet.document_versions(tenant_id, packet_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, packet_id, claim_id)
                REFERENCES packet.claims(tenant_id, packet_id, id),
            UNIQUE (tenant_id, packet_id, id),
            UNIQUE (document_id, claim_id),
            UNIQUE (document_id, ordinal)
        );
        CREATE INDEX document_proposals_queue_idx
            ON review.document_proposals (tenant_id, packet_id, status, ordinal);

        CREATE TABLE review.document_decisions (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^ddc_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            proposal_id uuid NOT NULL,
            actor_id uuid NOT NULL,
            decision text NOT NULL CHECK (decision IN ('APPROVE','REJECT')),
            proposal_version integer NOT NULL CHECK (proposal_version >= 1),
            reason text CHECK (reason IS NULL OR char_length(reason) BETWEEN 3 AND 1000),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id, proposal_id)
                REFERENCES review.document_proposals(tenant_id, packet_id, id)
                ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, actor_id) REFERENCES identity.users(tenant_id, id),
            UNIQUE (proposal_id, proposal_version)
        );
        CREATE TRIGGER document_decisions_append_only
            BEFORE UPDATE OR DELETE ON review.document_decisions
            FOR EACH ROW EXECUTE FUNCTION review.reject_mutation();

        CREATE TABLE packet.document_exports (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^exp_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            document_id uuid NOT NULL,
            format text NOT NULL CHECK (format IN ('DOCX','PDF')),
            status text NOT NULL CHECK (status IN ('GENERATING','VERIFYING','VERIFIED','FAILED')),
            object_key text UNIQUE,
            filename text,
            media_type text,
            size_bytes bigint CHECK (size_bytes IS NULL OR size_bytes > 0),
            sha256 bytea CHECK (sha256 IS NULL OR octet_length(sha256)=32),
            verification_manifest jsonb NOT NULL DEFAULT '{}'::jsonb,
            error_code text,
            created_by uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            completed_at timestamptz,
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, packet_id, document_id)
                REFERENCES packet.document_versions(tenant_id, packet_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, created_by) REFERENCES identity.users(tenant_id, id),
            UNIQUE (tenant_id, packet_id, id),
            CHECK (
                (status IN ('GENERATING','VERIFYING') AND object_key IS NULL)
                OR (status='FAILED' AND error_code IS NOT NULL)
                OR (
                    status='VERIFIED' AND object_key IS NOT NULL AND filename IS NOT NULL
                    AND media_type IS NOT NULL AND size_bytes IS NOT NULL AND sha256 IS NOT NULL
                    AND completed_at IS NOT NULL
                )
            )
        );
        CREATE INDEX document_exports_packet_idx
            ON packet.document_exports (tenant_id, packet_id, created_at DESC);

        CREATE FUNCTION packet.require_approved_document_export() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM packet.document_versions d
                WHERE d.id=NEW.document_id AND d.tenant_id=NEW.tenant_id
                  AND d.packet_id=NEW.packet_id AND d.status='APPROVED'
            ) OR EXISTS (
                SELECT 1 FROM review.document_proposals p
                WHERE p.document_id=NEW.document_id AND p.status<>'APPROVED'
            ) THEN
                RAISE EXCEPTION 'export requires an approved document and proposals';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER approved_document_export_gate
            BEFORE INSERT ON packet.document_exports
            FOR EACH ROW EXECUTE FUNCTION packet.require_approved_document_export();

        CREATE FUNCTION packet.require_approved_document() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.status='APPROVED' AND OLD.status IS DISTINCT FROM 'APPROVED' THEN
                IF NOT EXISTS (
                    SELECT 1 FROM review.document_proposals p
                    WHERE p.document_id=NEW.id
                ) OR EXISTS (
                    SELECT 1 FROM review.document_proposals p
                    WHERE p.document_id=NEW.id AND p.status<>'APPROVED'
                ) OR EXISTS (
                    SELECT 1 FROM packet.document_claims dc
                    JOIN packet.claims c ON c.id=dc.claim_id
                    WHERE dc.document_id=NEW.id AND c.status<>'APPROVED'
                ) THEN
                    RAISE EXCEPTION 'approved document requires approved proposals and claims';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER approved_document_gate
            BEFORE UPDATE OF status ON packet.document_versions
            FOR EACH ROW EXECUTE FUNCTION packet.require_approved_document();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS approved_document_gate ON packet.document_versions;
        DROP FUNCTION IF EXISTS packet.require_approved_document();
        DROP TRIGGER IF EXISTS approved_document_export_gate ON packet.document_exports;
        DROP FUNCTION IF EXISTS packet.require_approved_document_export();
        DROP TABLE IF EXISTS packet.document_exports;
        DROP TRIGGER IF EXISTS document_decisions_append_only ON review.document_decisions;
        DROP TABLE IF EXISTS review.document_decisions;
        DROP TABLE IF EXISTS review.document_proposals;
        DROP TABLE IF EXISTS packet.document_claims;
        DROP TABLE IF EXISTS packet.document_versions;
        """
    )
