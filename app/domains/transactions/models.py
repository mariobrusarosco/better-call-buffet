import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    DECIMAL,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.connection_and_session import Base


class Transaction(Base):
    __tablename__ = "transactions"

    # Primary Key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    # ==================== SIMPLE APPROACH FIELDS (Currently Active) ====================
    amount = Column(DECIMAL(15, 2), nullable=False)
    description = Column(String, nullable=False)
    date = Column(DateTime, nullable=False)
    competence_month = Column(Date, nullable=True)
    invoice_id = Column(UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=True)
    invoice_row = Column(Integer, nullable=True)
    # The bank statement row it was imported from, like invoice_id/invoice_row
    statement_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "statements.id", name="fk_transactions_statement_id", ondelete="SET NULL"
        ),
        nullable=True,
    )
    statement_row = Column(Integer, nullable=True)
    movement_type = Column(String, nullable=False)
    account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=True)
    credit_card_id = Column(
        UUID(as_uuid=True), ForeignKey("credit_cards.id"), nullable=True
    )
    ignored = Column(Boolean, default=False, server_default="false", nullable=False)
    broker_id = Column(UUID(as_uuid=True), ForeignKey("brokers.id"), nullable=False)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    is_paid = Column(Boolean, default=True)  # Changed default to True for consistency
    is_deleted = Column(Boolean, default=False)  # Soft delete flag
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # New Fields for Vendors & Subscriptions
    vendor_id = Column(UUID(as_uuid=True), ForeignKey("vendors.id"), nullable=True)
    subscription_id = Column(
        UUID(as_uuid=True), ForeignKey("subscriptions.id"), nullable=True
    )
    # New Fields for Installments
    installment_id = Column(
        UUID(as_uuid=True), ForeignKey("installments.id"), nullable=True
    )
    # Classification: what the transaction is, and who it is for
    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "categories.id", ondelete="SET NULL", name="fk_transactions_category_id"
        ),
        nullable=True,
    )
    person_id = Column(
        UUID(as_uuid=True),
        ForeignKey("people.id", ondelete="SET NULL", name="fk_transactions_person_id"),
        nullable=True,
    )

    # Relationships
    account = relationship("Account", foreign_keys=[account_id])
    credit_card = relationship("CreditCard", foreign_keys=[credit_card_id])
    vendor = relationship("Vendor", foreign_keys=[vendor_id])
    subscription = relationship("Subscription", foreign_keys=[subscription_id])
    installment = relationship(
        "Installment", foreign_keys=[installment_id], back_populates="transaction"
    )
    # ===================================================================================

    # ============ COMPLEX APPROACH FIELDS (Reserved for Future Evolution) =============
    # NOTE: These fields are from the old "clean-slate-balance-architecture" plan
    # Currently UNUSED but kept for potential migration to pre-calculation approach
    # See: /docs/plans/balance-timeline-simple-to-scale.md Phase 6

    # Pre-calculated balance impact (unused - we calculate on-the-fly from amount + movement_type)
    balance_impact = Column(DECIMAL(15, 2), nullable=True)
    # Transfer support fields (unused - keeping simple for now)
    from_account_id = Column(
        UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=True
    )
    to_account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=True)
    # ===================================================================================
    # Payment Linking
    related_transaction_id = Column(
        UUID(as_uuid=True), ForeignKey("transactions.id"), nullable=True
    )

    # Database Constraints (matching our migration)
    __table_args__ = (
        # XOR constraint: exactly one target type
        CheckConstraint(
            """(
                CASE WHEN account_id IS NOT NULL THEN 1 ELSE 0 END +
                CASE WHEN credit_card_id IS NOT NULL THEN 1 ELSE 0 END +
                CASE WHEN (from_account_id IS NOT NULL AND to_account_id IS NOT NULL) THEN 1 ELSE 0 END
            ) = 1""",
            name="single_transaction_target",
        ),
        # Prevent self-transfers
        CheckConstraint(
            "from_account_id IS NULL OR to_account_id IS NULL OR from_account_id != to_account_id",
            name="no_self_transfer",
        ),
        # Indexes
        Index("idx_transactions_account_date", "account_id", "date"),
        Index("idx_transactions_account_date_amount", "account_id", "date", "amount"),
        Index("idx_transactions_vendor_id", "vendor_id"),
        Index("idx_transactions_subscription_id", "subscription_id"),
        Index("idx_transactions_installment_id", "installment_id"),
        Index("idx_transactions_category_id", "category_id"),
        Index("idx_transactions_person_id", "person_id"),
        Index("idx_transactions_card_competence", "credit_card_id", "competence_month"),
        Index(
            "uq_transactions_invoice_row",
            "invoice_id",
            "invoice_row",
            unique=True,
            postgresql_where=text("is_deleted = false AND invoice_row IS NOT NULL"),
        ),
        Index(
            "uq_transactions_statement_row",
            "statement_id",
            "statement_row",
            unique=True,
            postgresql_where=text("is_deleted = false AND statement_row IS NOT NULL"),
        ),
    )

    # Relationships - temporarily removed to avoid circular import issues
    # TODO: Add back relationships after ensuring all models are properly registered
    # account = relationship("Account", foreign_keys="Transaction.account_id")
    # credit_card = relationship("CreditCard", foreign_keys="Transaction.credit_card_id")
    # broker = relationship("Broker", foreign_keys="Transaction.broker_id")
    # from_account = relationship("Account", foreign_keys="Transaction.from_account_id")
    # to_account = relationship("Account", foreign_keys="Transaction.to_account_id")
    # related_transaction = relationship("Transaction", remote_side="Transaction.id")


class LegacyTransactionTag(Base):
    """A tag name a transaction had before tags were removed (ADR 015).

    Kept for the one-time mapping of old tags to categories and people. The
    table is dropped once that mapping is done.
    """

    __tablename__ = "legacy_transaction_tags"

    transaction_id = Column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    tag_name = Column(String(100), primary_key=True)
