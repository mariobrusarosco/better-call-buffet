"""drop tags and cashflow views

Tags and the cashflow views built on them are removed from the app (ADR 015),
so their tables are dropped and the rows in them are deleted. Tables that
reference others are dropped first.

The downgrade recreates the tables empty, as revisions c1a9f34d2e10,
aa6c7cf01e3d, 33615cbf92fd and e12fa96c9760 left them; the deleted rows
cannot be restored.

Revision ID: 3ac35745fe1a
Revises: 7e4c8a9b2011
Create Date: 2026-12-09 00:18:33.275683

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "3ac35745fe1a"
down_revision: Union[str, None] = "7e4c8a9b2011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index(
        "ix_cashflow_view_group_tags_tag_group", table_name="cashflow_view_group_tags"
    )
    op.drop_table("cashflow_view_group_tags")
    op.drop_index(
        "ix_cashflow_view_groups_parent_id", table_name="cashflow_view_groups"
    )
    op.drop_index(
        "ix_cashflow_view_groups_view_position", table_name="cashflow_view_groups"
    )
    op.drop_table("cashflow_view_groups")
    op.drop_index("ix_cashflow_views_user_id", table_name="cashflow_views")
    op.drop_table("cashflow_views")

    op.drop_index("ix_transaction_tags_tag_transaction", table_name="transaction_tags")
    op.drop_table("transaction_tags")
    op.drop_index(
        "ix_subscription_tags_tag_subscription", table_name="subscription_tags"
    )
    op.drop_table("subscription_tags")
    op.drop_index(
        "ix_installment_plan_tags_tag_plan", table_name="installment_plan_tags"
    )
    op.drop_table("installment_plan_tags")
    op.drop_index("ix_tags_user_active", table_name="tags")
    op.drop_table("tags")


def downgrade() -> None:
    op.create_table(
        "tags",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("normalized_name", sa.String(length=100), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("icon", sa.String(length=50), nullable=True),
        sa.Column("bg_color", sa.String(length=50), nullable=True),
        sa.Column("icon_color", sa.String(length=50), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "normalized_name", name="uq_tags_user_normalized_name"
        ),
    )
    op.create_index(
        "ix_tags_user_active", "tags", ["user_id", "is_active"], unique=False
    )

    op.create_table(
        "transaction_tags",
        sa.Column("transaction_id", sa.UUID(), nullable=False),
        sa.Column("tag_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["transaction_id"], ["transactions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["tag_id"], ["tags.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("transaction_id", "tag_id"),
    )
    op.create_index(
        "ix_transaction_tags_tag_transaction",
        "transaction_tags",
        ["tag_id", "transaction_id"],
        unique=False,
    )

    op.create_table(
        "subscription_tags",
        sa.Column("subscription_id", sa.UUID(), nullable=False),
        sa.Column("tag_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["subscriptions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["tag_id"], ["tags.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("subscription_id", "tag_id"),
    )
    op.create_index(
        "ix_subscription_tags_tag_subscription",
        "subscription_tags",
        ["tag_id", "subscription_id"],
        unique=False,
    )

    op.create_table(
        "installment_plan_tags",
        sa.Column("installment_plan_id", sa.UUID(), nullable=False),
        sa.Column("tag_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["installment_plan_id"], ["installment_plans.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["tag_id"], ["tags.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("installment_plan_id", "tag_id"),
    )
    op.create_index(
        "ix_installment_plan_tags_tag_plan",
        "installment_plan_tags",
        ["tag_id", "installment_plan_id"],
        unique=False,
    )

    op.create_table(
        "cashflow_views",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_cashflow_views_user_id", "cashflow_views", ["user_id"], unique=False
    )

    op.create_table(
        "cashflow_view_groups",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("view_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("parent_id", sa.UUID(), nullable=True),
        sa.Column("match", sa.String(length=3), nullable=True),
        sa.CheckConstraint(
            "match IS NULL OR match IN ('any', 'all')",
            name="ck_cashflow_view_groups_match",
        ),
        sa.ForeignKeyConstraint(["view_id"], ["cashflow_views.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["cashflow_view_groups.id"],
            name="fk_cashflow_view_groups_parent_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_cashflow_view_groups_view_position",
        "cashflow_view_groups",
        ["view_id", "position"],
        unique=False,
    )
    op.create_index(
        "ix_cashflow_view_groups_parent_id",
        "cashflow_view_groups",
        ["parent_id"],
        unique=False,
    )

    op.create_table(
        "cashflow_view_group_tags",
        sa.Column("group_id", sa.UUID(), nullable=False),
        sa.Column("tag_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["group_id"], ["cashflow_view_groups.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["tag_id"], ["tags.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("group_id", "tag_id"),
    )
    op.create_index(
        "ix_cashflow_view_group_tags_tag_group",
        "cashflow_view_group_tags",
        ["tag_id", "group_id"],
        unique=False,
    )
