import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import Column, DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID

from app.db.connection_and_session import Base


# text-embedding-3-small
EMBEDDING_DIMENSIONS = 1536


class TransactionEmbedding(Base):
    """A saved transaction's description as an embedding, to find the user's
    transactions most like a new import row (ADR 016).

    One per transaction. `text` is what was embedded: when the description
    changes, the embedding is made again.
    """

    __tablename__ = "transaction_embeddings"
    __table_args__ = (Index("ix_transaction_embeddings_user_id", "user_id"),)

    transaction_id = Column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    text = Column(String(500), nullable=False)
    model = Column(String(100), nullable=False)
    embedding = Column(Vector(EMBEDDING_DIMENSIONS), nullable=False)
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
