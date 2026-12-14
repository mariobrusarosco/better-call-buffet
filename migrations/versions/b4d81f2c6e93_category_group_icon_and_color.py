"""category group icon and color

A group can now have an icon and a color, the same keys a category uses. Both
are optional: a group with neither keeps showing a folder.

Revision ID: b4d81f2c6e93
Revises: a7c3e91d5b20
Create Date: 2026-12-14

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b4d81f2c6e93"
down_revision: Union[str, None] = "a7c3e91d5b20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "category_groups", sa.Column("icon", sa.String(length=50), nullable=True)
    )
    op.add_column(
        "category_groups", sa.Column("color", sa.String(length=50), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("category_groups", "color")
    op.drop_column("category_groups", "icon")
