import uuid
from datetime import datetime

from sqlalchemy import (
    DECIMAL,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.connection_and_session import Base

TARGETS = ("category", "group", "total", "released")
SCOPES = ("from_month", "only_month")


class Budget(Base):
    """One limit, set for a month. "from_month" keeps applying in the months
    after it; "only_month" applies to its month only. A null amount means no
    limit, which is how a limit is removed.

    `released`: its category or group was deleted, and the amount went back
    to the total. `released_from_id` and `released_name` keep which one it
    was."""

    __tablename__ = "budgets"
    __table_args__ = (
        CheckConstraint(
            "target IN ('category', 'group', 'total', 'released')",
            name="ck_budgets_target",
        ),
        CheckConstraint(
            "scope IN ('from_month', 'only_month')", name="ck_budgets_scope"
        ),
        CheckConstraint("amount IS NULL OR amount >= 0", name="ck_budgets_amount"),
        CheckConstraint(
            "EXTRACT(DAY FROM month) = 1", name="ck_budgets_month_first_day"
        ),
        # Loose on purpose: deleting a category sets category_id to null
        CheckConstraint(
            "(category_id IS NULL OR target = 'category') "
            "AND (group_id IS NULL OR target = 'group')",
            name="ck_budgets_one_target",
        ),
        # One row per target, month and scope. Released rows can repeat.
        Index(
            "uq_budgets_target_month_scope",
            "user_id",
            "target",
            text(
                "coalesce(category_id, group_id, "
                "'00000000-0000-0000-0000-000000000000'::uuid)"
            ),
            text("coalesce(person_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            "month",
            "scope",
            unique=True,
            postgresql_where=text("target <> 'released'"),
        ),
        Index("ix_budgets_user_id", "user_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    target = Column(String(10), nullable=False)
    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    group_id = Column(
        UUID(as_uuid=True),
        ForeignKey("category_groups.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Reserved for budgets per person; always null for now
    person_id = Column(
        UUID(as_uuid=True), ForeignKey("people.id", ondelete="CASCADE"), nullable=True
    )
    released_from_id = Column(UUID(as_uuid=True), nullable=True)
    released_name = Column(String(100), nullable=True)
    month = Column(Date, nullable=False)
    scope = Column(String(10), nullable=False)
    amount = Column(DECIMAL(15, 2), nullable=True)  # type: ignore[var-annotated]
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class BudgetMonthSnapshot(Base):
    """A month that ended: the expense tree and the limits it had, kept as
    they were. Only its spending stays live."""

    __tablename__ = "budget_month_snapshots"
    __table_args__ = (
        UniqueConstraint("user_id", "month", name="uq_budget_month_snapshots_month"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    month = Column(Date, nullable=False)
    # {"groups": [{id, name, parent_id}], "categories": [{id, name, group_id}]}
    tree = Column(JSONB, nullable=False)
    # The limits in force that month, as `rules.Limit` dicts
    limits = Column(JSONB, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
