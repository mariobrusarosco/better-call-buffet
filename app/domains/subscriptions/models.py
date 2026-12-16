import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    DECIMAL,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.connection_and_session import Base


class BillingCycle(enum.Enum):
    weekly = "weekly"
    monthly = "monthly"
    quarterly = "quarterly"
    yearly = "yearly"


class Subscription(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        Index("ix_subscriptions_user_id", "user_id"),
        Index("ix_subscriptions_vendor_id", "vendor_id"),
        CheckConstraint(
            "account_id IS NULL OR credit_card_id IS NULL",
            name="ck_subscriptions_single_payment_source",
        ),
    )

    # Primary Key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    # Core Subscription Data
    name = Column(
        String, nullable=False
    )  # User's name for this sub (e.g. "Netflix Family")
    amount = Column(DECIMAL(10, 2), nullable=False)
    billing_cycle = Column(
        Enum(BillingCycle), nullable=False, default=BillingCycle.monthly
    )
    next_due_date = Column(Date, nullable=False)
    # The month the next charge counts in (competência). Empty on
    # subscriptions saved before months were kept.
    next_competence_month = Column(Date, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)

    # Foreign Keys
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    vendor_id = Column(UUID(as_uuid=True), ForeignKey("vendors.id"), nullable=True)
    # Where it's charged: an account or a credit card, never both. Both are
    # empty on subscriptions saved before this existed.
    account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=True)
    credit_card_id = Column(
        UUID(as_uuid=True), ForeignKey("credit_cards.id"), nullable=True
    )

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    vendor = relationship("Vendor", foreign_keys=[vendor_id])
    transactions = relationship("Transaction", back_populates="subscription")
