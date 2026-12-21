"""backfill finished status for paid installment plans

Revision ID: b9c424f46cf5
Revises: c5e92a7f1d34
Create Date: 2026-12-21 17:09:54.825197

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b9c424f46cf5"
down_revision: Union[str, None] = "c5e92a7f1d34"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Mark active installment plans as finished when every installment is linked."""
    op.execute(
        """
        UPDATE installment_plans
        SET status = 'finished',
            updated_at = NOW()
        WHERE status = 'active'
          AND EXISTS (
              SELECT 1
              FROM installments
              WHERE installments.plan_id = installment_plans.id
          )
          AND NOT EXISTS (
              SELECT 1
              FROM installments
              WHERE installments.plan_id = installment_plans.id
                AND installments.status <> 'linked'
          )
        """
    )


def downgrade() -> None:
    """Data backfill is not reverted automatically."""
    pass
