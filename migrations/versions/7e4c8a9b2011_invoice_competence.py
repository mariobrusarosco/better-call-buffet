"""Invoice provenance and editable reporting month.

Revision ID: 7e4c8a9b2011
Revises: e12fa96c9760
"""

import sqlalchemy as sa
from alembic import op

revision = "7e4c8a9b2011"
down_revision = "e12fa96c9760"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("invoices", sa.Column("competence_month", sa.Date(), nullable=True))
    op.add_column("invoices", sa.Column("source_hash", sa.String(64), nullable=True))
    op.create_index(
        "uq_invoices_source",
        "invoices",
        ["user_id", "credit_card_id", "source_hash"],
        unique=True,
    )
    op.add_column(
        "transactions", sa.Column("competence_month", sa.Date(), nullable=True)
    )
    op.add_column("transactions", sa.Column("invoice_id", sa.UUID(), nullable=True))
    op.add_column("transactions", sa.Column("invoice_row", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "transactions_invoice_id_fkey",
        "transactions",
        "invoices",
        ["invoice_id"],
        ["id"],
    )
    op.create_index(
        "idx_transactions_card_competence",
        "transactions",
        ["credit_card_id", "competence_month"],
    )
    op.create_index(
        "uq_transactions_invoice_row",
        "transactions",
        ["invoice_id", "invoice_row"],
        unique=True,
        postgresql_where=sa.text("is_deleted = false AND invoice_row IS NOT NULL"),
    )
    # Only derive invoice months from already typed dates. Do not guess historical membership.
    op.execute(
        "UPDATE invoices SET competence_month=date_trunc('month',due_date)::date WHERE due_date IS NOT NULL"
    )


def downgrade():
    op.drop_index("uq_transactions_invoice_row", table_name="transactions")
    op.drop_index("idx_transactions_card_competence", table_name="transactions")
    op.drop_constraint(
        "transactions_invoice_id_fkey", "transactions", type_="foreignkey"
    )
    op.drop_column("transactions", "invoice_row")
    op.drop_column("transactions", "invoice_id")
    op.drop_column("transactions", "competence_month")
    op.drop_index("uq_invoices_source", table_name="invoices")
    op.drop_column("invoices", "source_hash")
    op.drop_column("invoices", "competence_month")
