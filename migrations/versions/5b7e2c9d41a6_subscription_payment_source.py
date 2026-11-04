"""subscription payment source: an account or a credit card

A subscription is charged to an account or to a credit card, never both. Both
columns are nullable: subscriptions saved before this have no source (the
frontend asked for an account, but the API never stored it).

Revision ID: 5b7e2c9d41a6
Revises: 33615cbf92fd
Create Date: 2026-10-25

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "5b7e2c9d41a6"
down_revision: Union[str, None] = "33615cbf92fd"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("subscriptions", sa.Column("account_id", sa.UUID(), nullable=True))
    op.add_column(
        "subscriptions", sa.Column("credit_card_id", sa.UUID(), nullable=True)
    )
    op.create_foreign_key(
        "subscriptions_account_id_fkey",
        "subscriptions",
        "accounts",
        ["account_id"],
        ["id"],
    )
    op.create_foreign_key(
        "subscriptions_credit_card_id_fkey",
        "subscriptions",
        "credit_cards",
        ["credit_card_id"],
        ["id"],
    )
    op.create_check_constraint(
        "ck_subscriptions_single_payment_source",
        "subscriptions",
        "account_id IS NULL OR credit_card_id IS NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_subscriptions_single_payment_source", "subscriptions", type_="check"
    )
    op.drop_constraint(
        "subscriptions_credit_card_id_fkey", "subscriptions", type_="foreignkey"
    )
    op.drop_constraint(
        "subscriptions_account_id_fkey", "subscriptions", type_="foreignkey"
    )
    op.drop_column("subscriptions", "credit_card_id")
    op.drop_column("subscriptions", "account_id")
