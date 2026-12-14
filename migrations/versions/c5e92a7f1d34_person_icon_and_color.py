"""person icon and color

A person (who a transaction is for) can now have an icon and a color, the same
keys a category uses. Both are optional: a person with neither keeps the plain
person icon.

Revision ID: c5e92a7f1d34
Revises: b4d81f2c6e93
Create Date: 2026-12-14

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5e92a7f1d34"
down_revision: Union[str, None] = "b4d81f2c6e93"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("people", sa.Column("icon", sa.String(length=50), nullable=True))
    op.add_column("people", sa.Column("color", sa.String(length=50), nullable=True))


def downgrade() -> None:
    op.drop_column("people", "color")
    op.drop_column("people", "icon")
