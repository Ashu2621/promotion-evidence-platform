"""Phase 6 pre-provisioned production identity mapping.

Revision ID: 0008_phase6
Revises: 0007_phase5
Create Date: 2026-08-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_phase6"
down_revision: str | None = "0007_phase5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE identity.users
            ADD COLUMN oidc_issuer text,
            ADD COLUMN oidc_subject text;

        ALTER TABLE identity.users
            ADD CONSTRAINT users_oidc_pair_check CHECK (
                (oidc_issuer IS NULL AND oidc_subject IS NULL)
                OR (
                    oidc_issuer ~ '^https://[^[:space:]]+$'
                    AND char_length(oidc_subject) BETWEEN 1 AND 255
                )
            );

        CREATE UNIQUE INDEX users_oidc_identity_idx
            ON identity.users (oidc_issuer, oidc_subject)
            WHERE oidc_issuer IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS identity.users_oidc_identity_idx;
        ALTER TABLE identity.users DROP CONSTRAINT IF EXISTS users_oidc_pair_check;
        ALTER TABLE identity.users DROP COLUMN IF EXISTS oidc_subject;
        ALTER TABLE identity.users DROP COLUMN IF EXISTS oidc_issuer;
        """
    )
