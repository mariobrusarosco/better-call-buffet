"""tag icon and colors

A tag can now have an icon, a chip background color and an icon line color.
Each holds a key from a list the frontend owns: a Lucide icon name such as
"shopping-cart" or a palette color such as "amber". All three are optional,
so existing tags keep their current look.

Revision ID: e12fa96c9760
Revises: 5b7e2c9d41a6
Create Date: 2026-10-30

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e12fa96c9760"
down_revision: Union[str, None] = "5b7e2c9d41a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tags", sa.Column("icon", sa.String(length=50), nullable=True))
    op.add_column("tags", sa.Column("bg_color", sa.String(length=50), nullable=True))
    op.add_column("tags", sa.Column("icon_color", sa.String(length=50), nullable=True))


def downgrade() -> None:
    op.drop_column("tags", "icon_color")
    op.drop_column("tags", "bg_color")
    op.drop_column("tags", "icon")
