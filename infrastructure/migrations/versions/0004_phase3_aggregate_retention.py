"""Allow aggregate-root retention cleanup while preserving direct append-only guards.

Revision ID: 0004_phase3
Revises: 0003_phase3
Create Date: 2026-08-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_phase3"
down_revision: str | None = "0003_phase3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION review.reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='DELETE' AND pg_trigger_depth() > 1 THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'append-only review record cannot be modified';
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION review.reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'append-only review record cannot be modified';
        END;
        $$;
        """
    )
