"""Phase 3 reviewed coverage and citation-backed claims.

Revision ID: 0003_phase3
Revises: 0002_phase2
Create Date: 2026-08-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_phase3"
down_revision: str | None = "0002_phase2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE SCHEMA IF NOT EXISTS review;

        CREATE TABLE catalog.rubric_criteria (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^crit_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            rubric_version_id uuid NOT NULL,
            criterion_key text NOT NULL CHECK (criterion_key ~ '^[a-z][a-z0-9_]{2,63}$'),
            title text NOT NULL CHECK (char_length(title) BETWEEN 3 AND 120),
            description text NOT NULL CHECK (char_length(description) BETWEEN 3 AND 1000),
            keywords text[] NOT NULL CHECK (cardinality(keywords) BETWEEN 1 AND 30),
            minimum_approved_evidence integer NOT NULL DEFAULT 1
                CHECK (minimum_approved_evidence BETWEEN 1 AND 10),
            sort_order integer NOT NULL CHECK (sort_order >= 0),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, rubric_version_id)
                REFERENCES catalog.rubric_versions(tenant_id, id) ON DELETE CASCADE,
            UNIQUE (tenant_id, id),
            UNIQUE (rubric_version_id, criterion_key),
            UNIQUE (rubric_version_id, sort_order)
        );

        ALTER TABLE ingestion.evidence_chunks
            ADD CONSTRAINT evidence_chunks_tenant_packet_id_unique
                UNIQUE (tenant_id, packet_id, id);

        CREATE TABLE packet.criteria_analysis_jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^caj_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            state text NOT NULL DEFAULT 'QUEUED' CHECK (state IN (
                'QUEUED','RUNNING','READY','FAILED'
            )),
            source_packet_version integer NOT NULL CHECK (source_packet_version >= 1),
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 10),
            dispatched_at timestamptz,
            lease_expires_at timestamptz,
            last_error_code text,
            next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            completed_at timestamptz,
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            UNIQUE (packet_id)
        );
        CREATE INDEX criteria_analysis_dispatch_idx
            ON packet.criteria_analysis_jobs (next_attempt_at, created_at)
            WHERE state='QUEUED';

        CREATE TABLE ingestion.criterion_evidence_mappings (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^map_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            criterion_id uuid NOT NULL,
            chunk_id uuid NOT NULL,
            score numeric(6,5) NOT NULL CHECK (score BETWEEN 0 AND 1),
            stance text NOT NULL CHECK (stance IN ('SUPPORTING','CONFLICTING')),
            rationale text NOT NULL CHECK (char_length(rationale) BETWEEN 3 AND 500),
            status text NOT NULL DEFAULT 'PROPOSED' CHECK (
                status IN ('PROPOSED','APPROVED','REJECTED','SUPERSEDED')
            ),
            analysis_generation integer NOT NULL CHECK (analysis_generation >= 1),
            reviewed_by uuid,
            reviewed_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, criterion_id)
                REFERENCES catalog.rubric_criteria(tenant_id, id),
            FOREIGN KEY (tenant_id, packet_id, chunk_id)
                REFERENCES ingestion.evidence_chunks(tenant_id, packet_id, id)
                    ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, reviewed_by)
                REFERENCES identity.users(tenant_id, id),
            UNIQUE (tenant_id, packet_id, id),
            UNIQUE (criterion_id, chunk_id)
        );
        CREATE INDEX criterion_mappings_coverage_idx
            ON ingestion.criterion_evidence_mappings (
                tenant_id, packet_id, criterion_id, status, stance
            );

        CREATE TABLE packet.claims (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^clm_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            criterion_id uuid NOT NULL,
            source_mapping_id uuid NOT NULL,
            content text NOT NULL CHECK (char_length(content) BETWEEN 10 AND 1200),
            status text NOT NULL DEFAULT 'PROPOSED' CHECK (
                status IN ('PROPOSED','APPROVED','REJECTED','SUPERSEDED')
            ),
            version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, criterion_id)
                REFERENCES catalog.rubric_criteria(tenant_id, id),
            FOREIGN KEY (tenant_id, packet_id, source_mapping_id)
                REFERENCES ingestion.criterion_evidence_mappings(tenant_id, packet_id, id),
            UNIQUE (tenant_id, packet_id, id),
            UNIQUE (source_mapping_id)
        );

        CREATE TABLE packet.claim_citations (
            id uuid PRIMARY KEY,
            claim_id uuid NOT NULL REFERENCES packet.claims(id) ON DELETE CASCADE,
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            chunk_id uuid NOT NULL,
            quote text NOT NULL CHECK (char_length(quote) BETWEEN 1 AND 8000),
            source_locator jsonb NOT NULL,
            quote_sha256 bytea NOT NULL CHECK (octet_length(quote_sha256) = 32),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id, claim_id)
                REFERENCES packet.claims(tenant_id, packet_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, packet_id, chunk_id)
                REFERENCES ingestion.evidence_chunks(tenant_id, packet_id, id),
            UNIQUE (claim_id, chunk_id)
        );

        CREATE TABLE review.review_items (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^rev_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            item_type text NOT NULL CHECK (item_type IN ('EVIDENCE_MAPPING','CLAIM')),
            mapping_id uuid,
            claim_id uuid,
            status text NOT NULL DEFAULT 'PENDING' CHECK (
                status IN ('PENDING','APPROVED','REJECTED','SUPERSEDED')
            ),
            version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, packet_id, mapping_id)
                REFERENCES ingestion.criterion_evidence_mappings(tenant_id, packet_id, id)
                    ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, packet_id, claim_id)
                REFERENCES packet.claims(tenant_id, packet_id, id) ON DELETE CASCADE,
            CHECK (
                (item_type='EVIDENCE_MAPPING' AND mapping_id IS NOT NULL AND claim_id IS NULL)
                OR (item_type='CLAIM' AND claim_id IS NOT NULL AND mapping_id IS NULL)
            ),
            UNIQUE (mapping_id),
            UNIQUE (claim_id),
            UNIQUE (tenant_id, packet_id, id)
        );
        CREATE INDEX review_items_queue_idx
            ON review.review_items (tenant_id, packet_id, status, created_at);

        CREATE TABLE review.decisions (
            id uuid PRIMARY KEY,
            public_id text NOT NULL UNIQUE CHECK (public_id ~ '^dec_[A-Za-z0-9_-]{6,64}$'),
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            review_item_id uuid NOT NULL,
            actor_id uuid NOT NULL,
            decision text NOT NULL CHECK (decision IN ('APPROVE','REJECT')),
            item_version integer NOT NULL CHECK (item_version >= 1),
            reason text CHECK (reason IS NULL OR char_length(reason) BETWEEN 3 AND 1000),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id, review_item_id)
                REFERENCES review.review_items(tenant_id, packet_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, actor_id) REFERENCES identity.users(tenant_id, id),
            UNIQUE (review_item_id, item_version)
        );

        CREATE TABLE review.audit_log (
            sequence_id bigserial PRIMARY KEY,
            event_id uuid NOT NULL UNIQUE,
            tenant_id uuid NOT NULL,
            packet_id uuid NOT NULL,
            actor_id uuid NOT NULL,
            action text NOT NULL,
            subject_type text NOT NULL,
            subject_id text NOT NULL,
            payload jsonb NOT NULL,
            previous_hash bytea,
            record_hash bytea NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (tenant_id, packet_id)
                REFERENCES packet.packets(tenant_id, id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, actor_id) REFERENCES identity.users(tenant_id, id),
            CHECK (previous_hash IS NULL OR octet_length(previous_hash) = 32),
            CHECK (octet_length(record_hash) = 32)
        );
        CREATE INDEX review_audit_packet_idx
            ON review.audit_log (tenant_id, packet_id, sequence_id);

        CREATE FUNCTION review.prepare_audit_record() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE
            prior bytea;
        BEGIN
            PERFORM pg_advisory_xact_lock(hashtextextended(
                NEW.tenant_id::text || ':' || NEW.packet_id::text, 0
            ));
            SELECT record_hash INTO prior
            FROM review.audit_log
            WHERE tenant_id=NEW.tenant_id AND packet_id=NEW.packet_id
            ORDER BY sequence_id DESC LIMIT 1;
            NEW.previous_hash := prior;
            NEW.record_hash := digest(
                coalesce(encode(prior, 'hex'), '') || '|' || NEW.event_id::text || '|' ||
                NEW.actor_id::text || '|' || NEW.action || '|' || NEW.subject_type || '|' ||
                NEW.subject_id || '|' || NEW.payload::text,
                'sha256'
            );
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER audit_hash_before_insert
            BEFORE INSERT ON review.audit_log
            FOR EACH ROW EXECUTE FUNCTION review.prepare_audit_record();

        CREATE FUNCTION review.reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'append-only review record cannot be modified';
        END;
        $$;
        CREATE TRIGGER decisions_append_only
            BEFORE UPDATE OR DELETE ON review.decisions
            FOR EACH ROW EXECUTE FUNCTION review.reject_mutation();
        CREATE TRIGGER audit_log_append_only
            BEFORE UPDATE OR DELETE ON review.audit_log
            FOR EACH ROW EXECUTE FUNCTION review.reject_mutation();

        CREATE FUNCTION packet.require_claim_citation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.status='APPROVED' AND OLD.status IS DISTINCT FROM 'APPROVED' THEN
                IF NOT EXISTS (
                    SELECT 1
                    FROM packet.claim_citations cc
                    JOIN ingestion.criterion_evidence_mappings m
                      ON m.id=NEW.source_mapping_id
                    WHERE cc.claim_id=NEW.id AND m.status='APPROVED'
                ) THEN
                    RAISE EXCEPTION 'approved claim requires an approved evidence citation';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER claim_citation_gate
            BEFORE UPDATE OF status ON packet.claims
            FOR EACH ROW EXECUTE FUNCTION packet.require_claim_citation();

        INSERT INTO packet.criteria_analysis_jobs (
            public_id, tenant_id, packet_id, source_packet_version
        )
        SELECT
            'caj_' || replace(gen_random_uuid()::text, '-', ''),
            p.tenant_id,
            p.id,
            p.version
        FROM packet.packets p
        WHERE EXISTS (
            SELECT 1 FROM ingestion.evidence_chunks c
            WHERE c.tenant_id=p.tenant_id AND c.packet_id=p.id AND c.indexed_at IS NOT NULL
        )
        ON CONFLICT (packet_id) DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS claim_citation_gate ON packet.claims;
        DROP FUNCTION IF EXISTS packet.require_claim_citation();
        DROP TRIGGER IF EXISTS audit_log_append_only ON review.audit_log;
        DROP TRIGGER IF EXISTS decisions_append_only ON review.decisions;
        DROP FUNCTION IF EXISTS review.reject_mutation();
        DROP TRIGGER IF EXISTS audit_hash_before_insert ON review.audit_log;
        DROP FUNCTION IF EXISTS review.prepare_audit_record();
        DROP TABLE IF EXISTS review.audit_log;
        DROP TABLE IF EXISTS review.decisions;
        DROP TABLE IF EXISTS review.review_items;
        DROP TABLE IF EXISTS packet.claim_citations;
        DROP TABLE IF EXISTS packet.claims;
        DROP TABLE IF EXISTS ingestion.criterion_evidence_mappings;
        DROP TABLE IF EXISTS packet.criteria_analysis_jobs;
        ALTER TABLE ingestion.evidence_chunks
            DROP CONSTRAINT IF EXISTS evidence_chunks_tenant_packet_id_unique;
        DROP TABLE IF EXISTS catalog.rubric_criteria;
        """
    )
