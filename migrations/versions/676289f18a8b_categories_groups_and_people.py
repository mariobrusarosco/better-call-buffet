"""categories groups and people

Each transaction gets one category (what it is) and one person (who it is
for). Categories are flat and can sit in one user-built group; groups can
hold groups. A transaction with no person counts as the user's "Me", which
the app creates on first use. Old tag names stay in legacy_transaction_tags
until the user maps them to categories and people.

Revision ID: 676289f18a8b
Revises: 3ac35745fe1a
Create Date: 2026-12-09 22:23:03.826238

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "676289f18a8b"
down_revision: Union[str, None] = "3ac35745fe1a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "category_groups",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("normalized_name", sa.String(length=100), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("parent_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('expense', 'income')", name="ck_category_groups_kind"
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["category_groups.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "normalized_name", name="uq_category_groups_user_name"
        ),
    )
    op.create_index(
        "ix_category_groups_user_id", "category_groups", ["user_id"], unique=False
    )
    op.create_table(
        "people",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("normalized_name", sa.String(length=100), nullable=False),
        sa.Column("is_me", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "normalized_name", name="uq_people_user_name"),
    )
    op.create_index(
        "uq_people_user_me",
        "people",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_me"),
    )
    op.create_table(
        "categories",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("normalized_name", sa.String(length=100), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("group_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("kind IN ('expense', 'income')", name="ck_categories_kind"),
        sa.ForeignKeyConstraint(
            ["group_id"], ["category_groups.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "normalized_name", name="uq_categories_user_name"
        ),
    )
    op.create_index("ix_categories_user_id", "categories", ["user_id"], unique=False)
    op.add_column("transactions", sa.Column("category_id", sa.UUID(), nullable=True))
    op.add_column("transactions", sa.Column("person_id", sa.UUID(), nullable=True))
    op.create_index(
        "idx_transactions_category_id", "transactions", ["category_id"], unique=False
    )
    op.create_index(
        "idx_transactions_person_id", "transactions", ["person_id"], unique=False
    )
    op.create_foreign_key(
        "fk_transactions_category_id",
        "transactions",
        "categories",
        ["category_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_transactions_person_id",
        "transactions",
        "people",
        ["person_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("fk_transactions_person_id", "transactions", type_="foreignkey")
    op.drop_constraint(
        "fk_transactions_category_id", "transactions", type_="foreignkey"
    )
    op.drop_index("idx_transactions_person_id", table_name="transactions")
    op.drop_index("idx_transactions_category_id", table_name="transactions")
    op.drop_column("transactions", "person_id")
    op.drop_column("transactions", "category_id")
    op.drop_index("ix_categories_user_id", table_name="categories")
    op.drop_table("categories")
    op.drop_index(
        "uq_people_user_me", table_name="people", postgresql_where=sa.text("is_me")
    )
    op.drop_table("people")
    op.drop_index("ix_category_groups_user_id", table_name="category_groups")
    op.drop_table("category_groups")
