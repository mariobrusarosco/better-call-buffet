import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    DECIMAL,
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.connection_and_session import Base


class InstallmentPlanStatus(enum.Enum):
    active = "active"
    finished = "finished"
    cancelled = "cancelled"


class InstallmentStatus(enum.Enum):
    pending = "pending"
    linked = "linked"


class InstallmentPlan(Base):
    __tablename__ = "installment_plans"
    __table_args__ = (
        Index("ix_installment_plans_user_id", "user_id"),
        Index("ix_installment_plans_credit_card_id", "credit_card_id"),
        Index("ix_installment_plans_vendor_id", "vendor_id"),
        Index("ix_installment_plans_category_id", "category_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)

    # Core Data
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    total_amount = Column(DECIMAL(15, 2), nullable=False)
    installment_count = Column(Integer, nullable=False)
    start_date = Column(Date, nullable=False)  # Date of the purchase
    # The month installment 1 counts in (competência); each next one counts a
    # month later. Empty on plans saved before months were kept.
    first_competence_month = Column(Date, nullable=True)
    status = Column(
        Enum(InstallmentPlanStatus),
        default=InstallmentPlanStatus.active,
        nullable=False,
    )

    # Links
    vendor_id = Column(UUID(as_uuid=True), ForeignKey("vendors.id"), nullable=True)
    credit_card_id = Column(
        UUID(as_uuid=True), ForeignKey("credit_cards.id"), nullable=True
    )
    # The expense category its installments count in, for budgets. Empty on
    # plans saved before plans had one, or once their category is deleted.
    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    vendor = relationship("Vendor", foreign_keys=[vendor_id])
    credit_card = relationship("CreditCard", foreign_keys=[credit_card_id])
    installments = relationship(
        "Installment", back_populates="plan", cascade="all, delete-orphan"
    )


class Installment(Base):
    __tablename__ = "installments"
    __table_args__ = (
        Index("ix_installments_plan_id", "plan_id"),
        Index("ix_installments_due_date", "due_date"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    plan_id = Column(
        UUID(as_uuid=True), ForeignKey("installment_plans.id"), nullable=False
    )

    # Core Data
    number = Column(Integer, nullable=False)  # e.g. 1, 2, 3...
    amount = Column(DECIMAL(15, 2), nullable=False)
    due_date = Column(Date, nullable=False)
    # The month it counts in (competência). Empty on plans saved before
    # months were kept.
    competence_month = Column(Date, nullable=True)
    status = Column(
        Enum(InstallmentStatus), default=InstallmentStatus.pending, nullable=False
    )

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Relationships
    plan = relationship("InstallmentPlan", back_populates="installments")
    transaction = relationship(
        "Transaction", back_populates="installment", uselist=False
    )

    @property
    def paid_by(self):
        """The transaction that paid this installment, unless it was deleted."""
        transaction = self.transaction
        if transaction is None or transaction.is_deleted:
            return None
        return transaction
