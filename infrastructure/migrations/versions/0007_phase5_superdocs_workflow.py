"""Phase 5 durable SuperDocs editing workflow.

Revision ID: 0007_phase5
Revises: 0006_phase4
Create Date: 2026-08-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007_phase5"
down_revision: str | None = "0006_phase4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE SCHEMA IF NOT EXISTS document;

        ALTER TABLE packet.document_versions
            ADD COLUMN source_document_id uuid REFERENCES packet.document_versions(id);

        CREATE TABLE document.superdocs_jobs (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^sdj_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            document_id uuid NOT NULL,
            provider_session_id text NOT NULL CHECK (
                char_length(provider_session_id) BETWEEN 6 AND 128
            ),
            provider_job_id text UNIQUE CHECK (
                provider_job_id IS NULL OR char_length(provider_job_id) BETWEEN 1 AND 200
            ),
            status text NOT NULL CHECK (status IN (
                'STARTING','PENDING','IN_PROGRESS','AWAITING_APPROVAL',
                'SUBMITTING_DECISION','SUBMITTING_CONTINUATION','CANCELLING',
                'COMPLETED','FAILED','CANCELLED','EXPIRED'
            )),
            version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            approval_round integer NOT NULL DEFAULT 0 CHECK (approval_round BETWEEN 0 AND 50),
            progress integer NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
            request_sha256 bytea NOT NULL CHECK (octet_length(request_sha256)=32),
            source_html_sha256 bytea NOT NULL CHECK (octet_length(source_html_sha256)=32),
            result_html_sha256 bytea CHECK (
                result_html_sha256 IS NULL OR octet_length(result_html_sha256)=32
            ),
            model_tier text NOT NULL CHECK (model_tier IN ('core','turbo','pro','max')),
            thinking_depth text NOT NULL CHECK (thinking_depth IN ('fast','balanced','deep')),
            pending_changes jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (
                jsonb_typeof(pending_changes)='array'
            ),
            continuation_prompt jsonb CHECK (
                continuation_prompt IS NULL OR jsonb_typeof(continuation_prompt)='object'
            ),
            progress_message text CHECK (
                progress_message IS NULL OR char_length(progress_message) <= 500
            ),
            last_error_code text CHECK (
                last_error_code IS NULL OR last_error_code ~ '^[A-Z][A-Z0-9_]{2,80}$'
            ),
            last_error_message text CHECK (
                last_error_message IS NULL OR char_length(last_error_message) <= 500
            ),
            error_retryable boolean NOT NULL DEFAULT false,
            expires_at timestamptz NOT NULL,
            created_by uuid NOT NULL,
            started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            last_polled_at timestamptz,
            completed_at timestamptz,
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, packet_id, document_id)
                REFERENCES packet.document_versions(tenant_id, packet_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, created_by) REFERENCES identity.users(tenant_id, id),
            UNIQUE (tenant_id, packet_id, id),
            CHECK (
                status='STARTING' OR provider_job_id IS NOT NULL OR status='FAILED'
            ),
            CHECK (
                (status IN ('COMPLETED','FAILED','CANCELLED','EXPIRED')
                    AND completed_at IS NOT NULL)
                OR (status NOT IN ('COMPLETED','FAILED','CANCELLED','EXPIRED')
                    AND completed_at IS NULL)
            )
        );
        CREATE INDEX superdocs_jobs_document_idx
            ON document.superdocs_jobs (tenant_id, packet_id, document_id, started_at DESC);
        CREATE UNIQUE INDEX superdocs_jobs_one_active_per_document_idx
            ON document.superdocs_jobs (document_id)
            WHERE status IN (
                'STARTING','PENDING','IN_PROGRESS','AWAITING_APPROVAL',
                'SUBMITTING_DECISION','SUBMITTING_CONTINUATION','CANCELLING'
            );

        CREATE TABLE review.superdocs_decisions (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^sdd_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            job_id uuid NOT NULL,
            approval_round integer NOT NULL CHECK (approval_round BETWEEN 1 AND 50),
            change_id text NOT NULL CHECK (char_length(change_id) BETWEEN 1 AND 200),
            actor_id uuid NOT NULL,
            decision text NOT NULL CHECK (decision IN ('APPROVE','REJECT')),
            change_snapshot jsonb NOT NULL CHECK (jsonb_typeof(change_snapshot)='object'),
            reason text CHECK (reason IS NULL OR char_length(reason) BETWEEN 3 AND 1000),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id, job_id)
                REFERENCES document.superdocs_jobs(tenant_id, packet_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, actor_id) REFERENCES identity.users(tenant_id, id),
            UNIQUE (job_id, approval_round, change_id)
        );
        CREATE TRIGGER superdocs_decisions_append_only
            BEFORE UPDATE OR DELETE ON review.superdocs_decisions
            FOR EACH ROW EXECUTE FUNCTION review.reject_mutation();

        CREATE TABLE review.superdocs_continuations (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^sdc_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            job_id uuid NOT NULL,
            approval_round integer NOT NULL CHECK (approval_round BETWEEN 0 AND 50),
            actor_id uuid NOT NULL,
            should_continue boolean NOT NULL,
            feedback text CHECK (feedback IS NULL OR char_length(feedback) BETWEEN 3 AND 1000),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id, job_id)
                REFERENCES document.superdocs_jobs(tenant_id, packet_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, actor_id) REFERENCES identity.users(tenant_id, id)
        );
        CREATE TRIGGER superdocs_continuations_append_only
            BEFORE UPDATE OR DELETE ON review.superdocs_continuations
            FOR EACH ROW EXECUTE FUNCTION review.reject_mutation();

        CREATE OR REPLACE FUNCTION packet.require_approved_document() RETURNS trigger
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
                ) OR EXISTS (
                    SELECT 1 FROM document.superdocs_jobs j
                    WHERE j.document_id=NEW.id AND j.status<>'COMPLETED'
                ) OR (
                    NEW.provider_mode='SUPERDOCS' AND NOT EXISTS (
                        SELECT 1 FROM document.superdocs_jobs j
                        WHERE j.document_id=NEW.id AND j.status='COMPLETED'
                    )
                ) THEN
                    RAISE EXCEPTION
                        'approved document requires completed reviews and provider jobs';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE FUNCTION packet.protect_approved_document_content() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status='APPROVED' AND (
                NEW.content_html IS DISTINCT FROM OLD.content_html
                OR NEW.content_sha256 IS DISTINCT FROM OLD.content_sha256
            ) THEN
                RAISE EXCEPTION 'approved document content is immutable';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER approved_document_content_immutable
            BEFORE UPDATE OF content_html, content_sha256 ON packet.document_versions
            FOR EACH ROW EXECUTE FUNCTION packet.protect_approved_document_content();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS approved_document_content_immutable
            ON packet.document_versions;
        DROP FUNCTION IF EXISTS packet.protect_approved_document_content();
        DROP TRIGGER IF EXISTS superdocs_continuations_append_only
            ON review.superdocs_continuations;
        DROP TABLE IF EXISTS review.superdocs_continuations;
        DROP TRIGGER IF EXISTS superdocs_decisions_append_only ON review.superdocs_decisions;
        DROP TABLE IF EXISTS review.superdocs_decisions;
        DROP TABLE IF EXISTS document.superdocs_jobs;
        ALTER TABLE packet.document_versions DROP COLUMN IF EXISTS source_document_id;

        CREATE OR REPLACE FUNCTION packet.require_approved_document() RETURNS trigger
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
        """
    )
