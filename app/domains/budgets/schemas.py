from decimal import Decimal
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

T_Target = Literal["category", "group", "total", "released"]
T_Scope = Literal["from_month", "only_month"]
# before_budgets: earlier than the first month with a limit
# frozen: ended, shown with the tree and limits it had
# open: the current month; future: a later one
T_MonthStatus = Literal["before_budgets", "frozen", "open", "future"]


class BudgetLimitPayload(BaseModel):
    """Set or clear one limit. No category and no group: the monthly total."""

    category_id: Optional[UUID] = None
    group_id: Optional[UUID] = None
    month: str = Field(description="YYYY-MM, the current month or a later one")
    scope: T_Scope
    # null clears the limit
    amount: Optional[Decimal] = Field(..., ge=0, max_digits=15, decimal_places=2)


class BudgetLimitResponse(BaseModel):
    """A limit in force in the month."""

    target: T_Target
    category_id: Optional[UUID] = None
    group_id: Optional[UUID] = None
    # Released: the category or group it came from, now deleted
    released_name: Optional[str] = None
    amount: Decimal
    scope: T_Scope
    since: str  # YYYY-MM, the month it was set for


class BudgetTreeGroup(BaseModel):
    id: UUID
    name: str
    parent_id: Optional[UUID] = None


class BudgetTreeCategory(BaseModel):
    id: UUID
    name: str
    group_id: Optional[UUID] = None


class BudgetCarryMonth(BaseModel):
    """One month behind the carry: its total limit less what it spent."""

    month: str  # YYYY-MM
    status: T_MonthStatus
    total_limit: Optional[Decimal] = None  # None: no limits that month
    spent: Decimal
    result: Optional[Decimal] = None


class BudgetCommittedCategory(BaseModel):
    """Installments still pending in the month, for one plan category."""

    category_id: Optional[UUID] = None  # None: plans with no category
    amount: Decimal


class BudgetCommitted(BaseModel):
    """What the month already owes, beyond what it spent."""

    installments: List[BudgetCommittedCategory]
    subscriptions: Decimal
    total: Decimal


class BudgetMonthResponse(BaseModel):
    month: str  # YYYY-MM
    status: T_MonthStatus
    first_month: Optional[str] = None  # YYYY-MM, the first month with a limit
    # The expense tree the month uses: its own for a frozen month, today's otherwise
    groups: List[BudgetTreeGroup]
    categories: List[BudgetTreeCategory]
    limits: List[BudgetLimitResponse]
    # The total set for the month, else the sum through the tree; None: no limits
    total_limit: Optional[Decimal] = None
    total_is_set: bool
    # What the months since the first budget left over (negative: overspent).
    # None before the first budget, or while a month behind has no limits.
    carry: Optional[Decimal] = None
    carry_months: List[BudgetCarryMonth]
    months_without_limits: List[str]
    # Installments and subscription charges still to come; None for a month
    # that ended
    committed: Optional[BudgetCommitted] = None
