"""installments have a competence month

A plan keeps the month its first installment counts in, and each installment
the month it counts in. Plans saved before this keep both empty.

Revision ID: abe7eac2f836
Revises: 15f49fa0211c
Create Date: 2026-12-15

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "abe7eac2f836"
down_revision: Union[str, None] = "15f49fa0211c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "installment_plans",
        sa.Column("first_competence_month", sa.Date(), nullable=True),
    )
    op.add_column(
        "installments", sa.Column("competence_month", sa.Date(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("installments", "competence_month")
    op.drop_column("installment_plans", "first_competence_month")
