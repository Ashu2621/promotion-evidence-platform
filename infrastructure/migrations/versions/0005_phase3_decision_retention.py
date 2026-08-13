"""Cascade decision retention with its aggregate review item.

Revision ID: 0005_phase3
Revises: 0004_phase3
Create Date: 2026-08-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_phase3"
down_revision: str | None = "0004_phase3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE review.decisions
            DROP CONSTRAINT decisions_tenant_id_packet_id_review_item_id_fkey,
            ADD CONSTRAINT decisions_tenant_id_packet_id_review_item_id_fkey
                FOREIGN KEY (tenant_id, packet_id, review_item_id)
                REFERENCES review.review_items(tenant_id, packet_id, id)
                ON DELETE CASCADE;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE review.decisions
            DROP CONSTRAINT decisions_tenant_id_packet_id_review_item_id_fkey,
            ADD CONSTRAINT decisions_tenant_id_packet_id_review_item_id_fkey
                FOREIGN KEY (tenant_id, packet_id, review_item_id)
                REFERENCES review.review_items(tenant_id, packet_id, id);
        """
    )
