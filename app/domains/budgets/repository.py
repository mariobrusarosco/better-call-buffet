from datetime import date
from typing import List, Optional, cast
from uuid import UUID

from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domains.budgets.models import Budget, BudgetMonthSnapshot
from app.domains.categories.models import Category, CategoryGroup


class BudgetRepository:
    def __init__(self, db: Session):
        self.db = db

    def list_rows(self, user_id: UUID) -> List[Budget]:
        return self.db.query(Budget).filter(Budget.user_id == user_id).all()

    def first_month(self, user_id: UUID) -> Optional[date]:
        """The first month any limit was set for."""
        return cast(
            Optional[date],
            self.db.query(func.min(Budget.month))
            .filter(Budget.user_id == user_id, Budget.amount.isnot(None))
            .scalar(),
        )

    def find_row(
        self,
        user_id: UUID,
        target: str,
        category_id: Optional[UUID],
        group_id: Optional[UUID],
        month: date,
        scope: str,
    ) -> Optional[Budget]:
        return (
            self.db.query(Budget)
            .filter(
                Budget.user_id == user_id,
                Budget.target == target,
                (
                    Budget.category_id == category_id
                    if category_id
                    else Budget.category_id.is_(None)
                ),
                Budget.group_id == group_id if group_id else Budget.group_id.is_(None),
                Budget.person_id.is_(None),
                Budget.month == month,
                Budget.scope == scope,
            )
            .first()
        )

    def release(
        self,
        user_id: UUID,
        name: str,
        category_id: Optional[UUID] = None,
        group_id: Optional[UUID] = None,
    ) -> None:
        """A deleted category's or group's limits go back to the total."""
        column = Budget.category_id if category_id else Budget.group_id
        target_id = category_id or group_id
        self.db.execute(
            update(Budget)
            .where(Budget.user_id == user_id, column == target_id)
            .values(
                target="released",
                category_id=None,
                group_id=None,
                released_from_id=target_id,
                released_name=name,
            )
        )

    # ---- the expense tree ----

    def expense_groups(self, user_id: UUID) -> List[CategoryGroup]:
        return (
            self.db.query(CategoryGroup)
            .filter(CategoryGroup.user_id == user_id, CategoryGroup.kind == "expense")
            .all()
        )

    def expense_categories(self, user_id: UUID) -> List[Category]:
        return (
            self.db.query(Category)
            .filter(Category.user_id == user_id, Category.kind == "expense")
            .all()
        )

    # ---- snapshots ----

    def snapshots(self, user_id: UUID) -> List[BudgetMonthSnapshot]:
        return (
            self.db.query(BudgetMonthSnapshot)
            .filter(BudgetMonthSnapshot.user_id == user_id)
            .all()
        )

    def add_snapshot(
        self, user_id: UUID, month: date, tree: dict, limits: list
    ) -> None:
        """Kept once: a month frozen by another request first stays as it was."""
        self.db.execute(
            insert(BudgetMonthSnapshot)
            .values(user_id=user_id, month=month, tree=tree, limits=limits)
            .on_conflict_do_nothing(constraint="uq_budget_month_snapshots_month")
        )
