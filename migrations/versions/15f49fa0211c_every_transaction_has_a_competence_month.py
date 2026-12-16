"""every transaction has a competence month

Rows saved without one get their date's month, the month Spending already
counted them in, so no total changes. Then the column becomes required.

Revision ID: 15f49fa0211c
Revises: c5e92a7f1d34
Create Date: 2026-12-15

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "15f49fa0211c"
down_revision: Union[str, None] = "c5e92a7f1d34"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "UPDATE transactions "
        "SET competence_month = CAST(date_trunc('month', date) AS date) "
        "WHERE competence_month IS NULL"
    )
    op.alter_column(
        "transactions", "competence_month", existing_type=sa.Date(), nullable=False
    )


def downgrade() -> None:
    # The backfilled months stay: they equal what Spending computed for those rows.
    op.alter_column(
        "transactions", "competence_month", existing_type=sa.Date(), nullable=True
    )
