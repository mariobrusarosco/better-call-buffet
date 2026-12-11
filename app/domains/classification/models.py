from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, String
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
