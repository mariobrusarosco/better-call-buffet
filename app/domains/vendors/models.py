import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    column,
    false,
    func,
    select,
    table,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import column_property, relationship

from app.db.connection_and_session import Base

# Name-only handles on the tables that reference vendors. Importing their models
# here would create a circular import (they already point back at "Vendor").
_VENDOR_REFERENCES = [
    table(name, column("vendor_id"))
    for name in ("transactions", "subscriptions", "installment_plans")
]


def _count_vendor_references(referencing_table, vendor_id: Column):
    return (
        select(func.count())
        .select_from(referencing_table)
        .where(referencing_table.c.vendor_id == vendor_id)
        .scalar_subquery()
    )


class Vendor(Base):
    __tablename__ = "vendors"
    __table_args__ = (
        Index("ix_vendors_user_id", "user_id"),
        Index("ix_vendors_name_user_id", "name", "user_id", unique=True),
    )

    # Primary Key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    # Core Vendor Data
    name = Column(String, nullable=False)
    logo_url = Column(String, nullable=True)
    website = Column(String, nullable=True)
    # The category the user says this vendor's rows go to. Imports suggest it
    # before anything else.
    usual_category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Fill this vendor's rows with its usual category without asking. They are
    # still shown on import, as auto-filled.
    autopilot = Column(Boolean, nullable=False, default=False, server_default=false())
    # Foreign Keys
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )
    # Transactions, subscriptions and installment plans pointing at this vendor.
    # Computed by the database, never stored. Deferred so it only runs when a
    # query asks for it with undefer().
    usage_count = column_property(
        _count_vendor_references(_VENDOR_REFERENCES[0], id)
        + _count_vendor_references(_VENDOR_REFERENCES[1], id)
        + _count_vendor_references(_VENDOR_REFERENCES[2], id),
        deferred=True,
    )

    # Relationships
    user = relationship("User", foreign_keys=[user_id])


class VendorAlias(Base):
    """A cleaned bank text that means this vendor ("uber do brasi" is Uber).

    Learned when the user saves an import row with a vendor; per user, since
    the same text can be a different vendor for someone else.
    """

    __tablename__ = "vendor_aliases"
    __table_args__ = (
        UniqueConstraint("user_id", "alias", name="uq_vendor_aliases_user_alias"),
        Index("ix_vendor_aliases_vendor_id", "vendor_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    vendor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("vendors.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Folded text, as classification.text.fold() makes it
    alias = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
