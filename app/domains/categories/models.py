import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID

from app.db.connection_and_session import Base

KIND_CHECK = "kind IN ('expense', 'income')"


class CategoryGroup(Base):
    """A user-built group of categories. Groups can hold other groups."""

    __tablename__ = "category_groups"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "normalized_name", name="uq_category_groups_user_name"
        ),
        CheckConstraint(KIND_CHECK, name="ck_category_groups_kind"),
        Index("ix_category_groups_user_id", "user_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(100), nullable=False)
    normalized_name = Column(String(100), nullable=False)
    kind = Column(String(10), nullable=False)
    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("category_groups.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Same keys as a category's icon and color. Unset, the group shows a folder.
    icon = Column(String(50), nullable=True)
    color = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class Category(Base):
    """What a transaction is. Each category sits in at most one group."""

    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("user_id", "normalized_name", name="uq_categories_user_name"),
        CheckConstraint(KIND_CHECK, name="ck_categories_kind"),
        Index("ix_categories_user_id", "user_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(100), nullable=False)
    normalized_name = Column(String(100), nullable=False)
    kind = Column(String(10), nullable=False)
    group_id = Column(
        UUID(as_uuid=True),
        ForeignKey("category_groups.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Keys from lists the frontend owns: a Lucide icon name such as "shopping-cart"
    # and a palette color such as "amber". Either can be unset.
    icon = Column(String(50), nullable=True)
    color = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class Person(Base):
    """Who a transaction is for: Me, Mother, Kids... A simple list of names."""

    __tablename__ = "people"
    __table_args__ = (
        UniqueConstraint("user_id", "normalized_name", name="uq_people_user_name"),
        # One "Me" per user: the default person for new transactions.
        Index(
            "uq_people_user_me",
            "user_id",
            unique=True,
            postgresql_where=text("is_me"),
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(100), nullable=False)
    normalized_name = Column(String(100), nullable=False)
    is_me = Column(Boolean, nullable=False, default=False, server_default="false")
    # Same keys as a category's icon and color. Unset, the person shows a plain icon.
    icon = Column(String(50), nullable=True)
    color = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
