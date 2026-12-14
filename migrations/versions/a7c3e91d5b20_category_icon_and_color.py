"""category icon and color

A category can now have an icon and a color. Each holds a key from a list the
frontend owns: a Lucide icon name such as "shopping-cart" or a palette color
such as "amber". Both are optional, so existing categories keep their look.

Revision ID: a7c3e91d5b20
Revises: 19473b88edc3
Create Date: 2026-12-14

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e91d5b20"
down_revision: Union[str, None] = "19473b88edc3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("categories", sa.Column("icon", sa.String(length=50), nullable=True))
    op.add_column("categories", sa.Column("color", sa.String(length=50), nullable=True))


def downgrade() -> None:
    op.drop_column("categories", "color")
    op.drop_column("categories", "icon")
