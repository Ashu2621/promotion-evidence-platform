"""Persist the user-visible SuperDocs conversation prompt.

Revision ID: 0011_chat
Revises: 0010_editor
Create Date: 2026-08-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_chat"
down_revision: str | None = "0010_editor"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE document.superdocs_jobs
            ADD COLUMN instruction text NOT NULL
                DEFAULT 'Legacy SuperDocs editing request.'
                CHECK (char_length(instruction) BETWEEN 10 AND 2000);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE document.superdocs_jobs DROP COLUMN IF EXISTS instruction;
        """
    )
