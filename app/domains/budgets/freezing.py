"""Freezing: every month that ended keeps the tree and the limits it had.

There's no scheduler, so it happens lazily: before anything that could
change an ended month (a tree change, a limit written) and when budgets are
read. Doing it first matters: a tree change made before the freeze would
leak into the month that just ended.

Imports only models and rules, so the categories service can call it."""

from datetime import date
from typing import List
from uuid import UUID

from sqlalchemy.orm import Session

from app.domains.budgets.models import Budget
from app.domains.budgets.repository import BudgetRepository
from app.domains.budgets.rules import Row, Tree, limits_in_force, months_between


def current_month() -> date:
    """The open month. Every month before it has ended."""
    return date.today().replace(day=1)


def to_rows(budgets: List[Budget]) -> List[Row]:
    rows = []
    for budget in budgets:
        key = budget.category_id or budget.group_id or budget.released_from_id
        rows.append(
            Row(
                target=str(budget.target),
                key=str(key) if key else None,
                month=budget.month,  # type: ignore[arg-type]
                scope=str(budget.scope),
                amount=budget.amount,  # type: ignore[arg-type]
                released_name=budget.released_name,  # type: ignore[arg-type]
            )
        )
    return rows


def live_tree(repository: BudgetRepository, user_id: UUID) -> Tree:
    """Today's expense groups and categories."""
    tree = Tree()
    for group in repository.expense_groups(user_id):
        gid = str(group.id)
        tree.group_parents[gid] = str(group.parent_id) if group.parent_id else None
        tree.group_names[gid] = str(group.name)
    for category in repository.expense_categories(user_id):
        cid = str(category.id)
        tree.category_groups[cid] = (
            str(category.group_id) if category.group_id else None
        )
        tree.category_names[cid] = str(category.name)
    return tree


def freeze_ended_months(db: Session, user_id: UUID) -> None:
    """Snapshot every ended month since the first budget that has none yet.
    The caller commits."""
    repository = BudgetRepository(db)
    first = repository.first_month(user_id)
    last_ended = _month_before(current_month())
    if first is None or first > last_ended:
        return
    frozen = {snapshot.month for snapshot in repository.snapshots(user_id)}
    missing = [m for m in months_between(first, last_ended) if m not in frozen]
    if not missing:
        return
    tree = live_tree(repository, user_id).to_json()
    rows = to_rows(repository.list_rows(user_id))
    for month in missing:
        limits = [limit.to_json() for limit in limits_in_force(rows, month)]
        repository.add_snapshot(user_id, month, tree, limits)


def release(
    db: Session, user_id: UUID, name: str, category_id=None, group_id=None
) -> None:
    """Before a category or group is deleted: freeze the ended months, then
    give its limits back to the total. The caller commits."""
    freeze_ended_months(db, user_id)
    BudgetRepository(db).release(user_id, name, category_id, group_id)


def _month_before(month: date) -> date:
    if month.month == 1:
        return date(month.year - 1, 12, 1)
    return date(month.year, month.month - 1, 1)
