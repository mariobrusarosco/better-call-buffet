"""subscriptions keep the month their next charge counts in

Subscriptions saved before this keep it empty.

Revision ID: 444acc833d0c
Revises: abe7eac2f836
Create Date: 2026-12-15

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "444acc833d0c"
down_revision: Union[str, None] = "abe7eac2f836"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "subscriptions",
        sa.Column("next_competence_month", sa.Date(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("subscriptions", "next_competence_month")
