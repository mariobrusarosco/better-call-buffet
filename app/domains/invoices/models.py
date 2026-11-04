import uuid
from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.connection_and_session import Base


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        Index(
            "uq_invoices_source",
            "user_id",
            "credit_card_id",
            "source_hash",
            unique=True,
        ),
        Index("ix_invoices_user_id", "user_id"),  # Index for faster user lookups
        Index("ix_invoices_broker_id", "broker_id"),  # Index for broker filtering
        Index(
            "ix_invoices_credit_card_id", "credit_card_id"
        ),  # Index for credit card filtering
        Index("ix_invoices_created_at", "created_at"),  # Index for date filtering
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    credit_card_id = Column(
        UUID(as_uuid=True), ForeignKey("credit_cards.id"), nullable=False
    )
    broker_id = Column(UUID(as_uuid=True), ForeignKey("brokers.id"), nullable=False)
    raw_invoice = Column(JSON, nullable=False)  # Stores the I_CreditCardRawInvoice data
    is_deleted = Column(Boolean, default=False, nullable=False)
    is_paid = Column(Boolean, default=False, nullable=False)
    period_start = Column(DateTime, nullable=True)
    period_end = Column(DateTime, nullable=True)
    due_date = Column(DateTime, nullable=True)
    total_amount = Column(Float, nullable=True)
    competence_month: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    source_hash = Column(String(64), nullable=True)

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )
