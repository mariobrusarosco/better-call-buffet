import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import UUID

from app.db.connection_and_session import Base


class CategoryTypeMapping(Base):
    """Which of the user's categories a type, or a whole family, goes to.

    A type's own mapping wins over its family's ("ride-hailing → Uber rides"
    over "Transport → Getting around").
    """

    __tablename__ = "category_type_mappings"
    __table_args__ = (Index("ix_category_type_mappings_category_id", "category_id"),)

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # A family or type key from taxonomy.py
    taxonomy_key = Column(String(50), primary_key=True)
    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class RowKnowledge(Base):
    """How a bank text reads, shared by every user.

    "uber do brasi" is Uber, ride-hailing, for anyone. No user id: only business
    rows are stored, never a row about a person. A reading made with another
    version of the type list is read again.
    """

    __tablename__ = "row_knowledge"

    # sha256 of the cleaned text
    key = Column(String(64), primary_key=True)
    clean_text = Column(String(255), nullable=False)
    vendor_name = Column(String(100), nullable=True)
    # null: the reader could not tell
    type_key = Column(String(50), nullable=True)
    taxonomy_version = Column(Integer, nullable=False)
    # Which model read it, to compare readings later
    model = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class ClassificationEvent(Base):
    """One saved import row: what was suggested and what the user kept.

    outcome: "accepted" (kept the suggestion), "changed" (picked another),
    "dismissed" (cleared it), "manual" (nothing was suggested).
    """

    __tablename__ = "classification_events"
    __table_args__ = (
        Index("ix_classification_events_user_vendor", "user_id", "vendor_id"),
        Index("ix_classification_events_user_created", "user_id", "created_at"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    transaction_id = Column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
    )
    # "invoice" or "statement", and its id
    import_kind = Column(String(20), nullable=False)
    import_id = Column(UUID(as_uuid=True), nullable=True)
    vendor_id = Column(
        UUID(as_uuid=True), ForeignKey("vendors.id", ondelete="SET NULL"), nullable=True
    )
    # Ids, not foreign keys: a deleted category keeps its history
    suggested_category_id = Column(UUID(as_uuid=True), nullable=True)
    final_category_id = Column(UUID(as_uuid=True), nullable=True)
    source = Column(String(20), nullable=True)
    confidence = Column(String(10), nullable=True)
    outcome = Column(String(10), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
