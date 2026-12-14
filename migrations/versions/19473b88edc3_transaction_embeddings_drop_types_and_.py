"""transaction embeddings; drop types and the reading cache

Import suggestions now find the user's most similar saved transactions by
embedding (pgvector) and give them to the AI with each row (ADR 016). The type
list, its per-user mappings and the shared cache of readings are gone.

Needs the pgvector extension on the database server.

Revision ID: 19473b88edc3
Revises: ff9fd6d6a223
Create Date: 2026-12-14 13:51:51.950938

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

# revision identifiers, used by Alembic.
revision: str = "19473b88edc3"
down_revision: Union[str, None] = "ff9fd6d6a223"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "transaction_embeddings",
        sa.Column("transaction_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("text", sa.String(length=500), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["transaction_id"], ["transactions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("transaction_id"),
    )
    op.create_index(
        "ix_transaction_embeddings_user_id", "transaction_embeddings", ["user_id"]
    )
    op.drop_index(
        "ix_category_type_mappings_category_id", table_name="category_type_mappings"
    )
    op.drop_table("category_type_mappings")
    op.drop_table("row_knowledge")


def downgrade() -> None:
    # The tables come back empty: mappings and readings are not restored
    op.create_table(
        "row_knowledge",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("clean_text", sa.String(length=255), nullable=False),
        sa.Column("vendor_name", sa.String(length=100), nullable=True),
        sa.Column("type_key", sa.String(length=50), nullable=True),
        sa.Column("taxonomy_version", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_table(
        "category_type_mappings",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("taxonomy_key", sa.String(length=50), nullable=False),
        sa.Column("category_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "taxonomy_key"),
    )
    op.create_index(
        "ix_category_type_mappings_category_id",
        "category_type_mappings",
        ["category_id"],
        unique=False,
    )
    op.drop_index(
        "ix_transaction_embeddings_user_id", table_name="transaction_embeddings"
    )
    op.drop_table("transaction_embeddings")
