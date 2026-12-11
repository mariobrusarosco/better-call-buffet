"""Store a credit card's due date as a day of the month.

The column used to be a DateTime, but clients send a day number (1-31), which
Postgres stored as that many seconds after 1970-01-01 (day 5 -> 00:00:05).

Revision ID: b3f1d2c4a5e6
Revises: 7e4c8a9b2011
"""

import sqlalchemy as sa
from alembic import op

revision = "b3f1d2c4a5e6"
down_revision = "7e4c8a9b2011"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("credit_cards", sa.Column("due_day", sa.Integer(), nullable=True))
    # Recover the day from both encodings: seconds after the epoch (what the API
    # actually stored) and real dates (take their day of the month).
    op.execute(
        """
        UPDATE credit_cards SET due_day = CASE
            WHEN due_date < TIMESTAMP '1970-01-02'
                 AND EXTRACT(EPOCH FROM due_date)::int BETWEEN 1 AND 31
                THEN EXTRACT(EPOCH FROM due_date)::int
            WHEN due_date >= TIMESTAMP '1970-01-02'
                THEN EXTRACT(DAY FROM due_date)::int
            ELSE NULL
        END
        WHERE due_date IS NOT NULL
        """
    )
    op.drop_index("ix_credit_cards_due_date", table_name="credit_cards")
    op.drop_column("credit_cards", "due_date")
    op.create_index("ix_credit_cards_due_day", "credit_cards", ["due_day"])
    op.create_check_constraint(
        "due_day_range",
        "credit_cards",
        "due_day IS NULL OR (due_day >= 1 AND due_day <= 31)",
    )


def downgrade():
    op.drop_constraint("due_day_range", "credit_cards", type_="check")
    op.drop_index("ix_credit_cards_due_day", table_name="credit_cards")
    op.add_column("credit_cards", sa.Column("due_date", sa.DateTime(), nullable=True))
    # Restore the previous encoding (day N -> N seconds after the epoch)
    op.execute(
        """
        UPDATE credit_cards
        SET due_date = TIMESTAMP '1970-01-01' + due_day * INTERVAL '1 second'
        WHERE due_day IS NOT NULL
        """
    )
    op.create_index("ix_credit_cards_due_date", "credit_cards", ["due_date"])
    op.drop_column("credit_cards", "due_day")
