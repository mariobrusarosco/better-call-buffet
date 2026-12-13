"""drop legacy transaction tags

The one-time mapping of old tags to categories and people is removed, so the
tag names migration 3ac35745fe1a saved for it are deleted with their table.

The downgrade recreates the table empty: the deleted tag names don't come
back.

Revision ID: ff9fd6d6a223
Revises: 3ca9204ddc53
Create Date: 2026-12-13 20:57:37.642342

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ff9fd6d6a223"
down_revision: Union[str, None] = "3ca9204ddc53"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_table("legacy_transaction_tags")


def downgrade() -> None:
    op.create_table(
        "legacy_transaction_tags",
        sa.Column("transaction_id", sa.UUID(), nullable=False),
        sa.Column("tag_name", sa.String(length=100), nullable=False),
        sa.ForeignKeyConstraint(
            ["transaction_id"], ["transactions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("transaction_id", "tag_name"),
    )
