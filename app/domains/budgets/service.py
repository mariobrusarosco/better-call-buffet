from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple, cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.error_handlers import ValidationError
from app.domains.budgets import freezing, projection
from app.domains.budgets.models import Budget
from app.domains.budgets.repository import BudgetRepository
from app.domains.budgets.rules import (
    Limit,
    Tree,
    limits_in_force,
    months_between,
    total_limit,
)
from app.domains.budgets.schemas import (
    BudgetCarryMonth,
    BudgetCommitted,
    BudgetCommittedCategory,
    BudgetLimitPayload,
    BudgetLimitResponse,
    BudgetMonthResponse,
    BudgetTreeCategory,
    BudgetTreeGroup,
    T_MonthStatus,
)
from app.domains.categories.service import CategoryService
from app.domains.spending.service import SpendingService, parse_month


class BudgetService:
    def __init__(self, db: Session):
        self.db = db
        self.repository = BudgetRepository(db)

    def get_month(self, user_id: UUID, month: str) -> BudgetMonthResponse:
        target_month = parse_month(month)
        freezing.freeze_ended_months(self.db, user_id)
        self.db.commit()

        first = self.repository.first_month(user_id)
        rows = freezing.to_rows(self.repository.list_rows(user_id))
        snapshots = {cast(date, s.month): s for s in self.repository.snapshots(user_id)}
        live = freezing.live_tree(self.repository, user_id)

        def month_budget(m: date) -> Tuple[Tree, List[Limit]]:
            snapshot = snapshots.get(m)
            if snapshot is not None:
                saved_limits = cast(List[Dict[str, Any]], snapshot.limits)
                return (
                    Tree.from_json(cast(Dict[str, Any], snapshot.tree)),
                    [Limit.from_json(item) for item in saved_limits],
                )
            return live, limits_in_force(rows, m)

        tree, limits = month_budget(target_month)
        if first is None or target_month < first:
            limits = []
        total = total_limit(tree, limits)

        carry: Optional[Decimal] = None
        carry_months: List[BudgetCarryMonth] = []
        without_limits: List[str] = []
        if first is not None and target_month >= first:
            spending = SpendingService(self.db)
            for m in months_between(first, target_month)[:-1]:
                month_tree, month_limits = month_budget(m)
                limit = total_limit(month_tree, month_limits)
                spent = spending.get_month(user_id, _label(m)).total_expenses
                if limit is None:
                    without_limits.append(_label(m))
                carry_months.append(
                    BudgetCarryMonth(
                        month=_label(m),
                        status=self._status(m, first),
                        total_limit=limit,
                        spent=spent,
                        result=None if limit is None else limit - spent,
                    )
                )
            if not without_limits:
                carry = sum(
                    (cm.result for cm in carry_months if cm.result is not None),
                    Decimal(0),
                )

        return BudgetMonthResponse(
            month=_label(target_month),
            status=self._status(target_month, first),
            first_month=_label(first) if first else None,
            groups=[
                BudgetTreeGroup(
                    id=UUID(gid),
                    name=tree.group_names[gid],
                    parent_id=UUID(parent) if parent else None,
                )
                for gid, parent in tree.group_parents.items()
            ],
            categories=[
                BudgetTreeCategory(
                    id=UUID(cid),
                    name=tree.category_names[cid],
                    group_id=UUID(group) if group else None,
                )
                for cid, group in tree.category_groups.items()
            ],
            limits=[self._limit_response(limit) for limit in limits],
            total_limit=total,
            total_is_set=any(limit.target == "total" for limit in limits),
            carry=carry,
            carry_months=carry_months,
            months_without_limits=without_limits,
            committed=self._committed(user_id, target_month),
        )

    def _committed(self, user_id: UUID, month: date) -> Optional[BudgetCommitted]:
        if month < freezing.current_month():
            return None
        owed = projection.committed(self.db, user_id, month)
        installments = [
            BudgetCommittedCategory(category_id=category_id, amount=amount)
            for category_id, amount in owed.installments.items()
        ]
        return BudgetCommitted(
            installments=installments,
            subscriptions=owed.subscriptions,
            total=sum((item.amount for item in installments), owed.subscriptions),
        )

    def set_limit(
        self, user_id: UUID, payload: BudgetLimitPayload
    ) -> BudgetMonthResponse:
        """Write or replace the limit for (target, month, scope)."""
        month = parse_month(payload.month)
        if month < freezing.current_month():
            raise ValidationError(
                message="Months that ended keep the limits they had",
                error_code="BUDGET_MONTH_FROZEN",
            )
        target = self._check_target(user_id, payload)
        freezing.freeze_ended_months(self.db, user_id)

        row = self.repository.find_row(
            user_id, target, payload.category_id, payload.group_id, month, payload.scope
        )
        if row is None:
            row = Budget(
                user_id=user_id,
                target=target,
                category_id=payload.category_id,
                group_id=payload.group_id,
                month=month,
                scope=payload.scope,
            )
            self.db.add(row)
        row.amount = payload.amount  # type: ignore[assignment]
        self.db.commit()
        return self.get_month(user_id, payload.month)

    def _check_target(self, user_id: UUID, payload: BudgetLimitPayload) -> str:
        """Which kind of limit it is. Only expense categories and groups take one."""
        if payload.category_id and payload.group_id:
            raise ValidationError(
                message="A limit is for a category or a group, not both",
                error_code="BUDGET_ONE_TARGET",
            )
        categories = CategoryService(self.db)
        if payload.category_id:
            kind = categories.get_category(payload.category_id, user_id).kind
            target = "category"
        elif payload.group_id:
            kind = categories.get_group(payload.group_id, user_id).kind
            target = "group"
        else:
            return "total"
        if kind != "expense":
            raise ValidationError(
                message="Only expense categories and groups have limits",
                error_code="BUDGET_EXPENSE_ONLY",
            )
        return target

    @staticmethod
    def _status(month: date, first: Optional[date]) -> T_MonthStatus:
        if first is None or month < first:
            return "before_budgets"
        current = freezing.current_month()
        if month < current:
            return "frozen"
        return "open" if month == current else "future"

    @staticmethod
    def _limit_response(limit: Limit) -> BudgetLimitResponse:
        ids: Dict[str, Optional[str]] = {"category_id": None, "group_id": None}
        if limit.target in ("category", "group"):
            ids[f"{limit.target}_id"] = limit.key
        return BudgetLimitResponse(
            target=limit.target,  # type: ignore[arg-type]
            category_id=ids["category_id"],  # type: ignore[arg-type]
            group_id=ids["group_id"],  # type: ignore[arg-type]
            released_name=limit.released_name,
            amount=limit.amount,
            scope=limit.scope,  # type: ignore[arg-type]
            since=_label(limit.since),
        )


def _label(month: date) -> str:
    return month.strftime("%Y-%m")
