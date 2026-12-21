from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session
from app.domains.budgets.schemas import BudgetLimitPayload, BudgetMonthResponse
from app.domains.budgets.service import BudgetService

router = APIRouter()


@router.get("", response_model=BudgetMonthResponse)
def get_budget_month(
    month: str = Query(..., description="Competência month, e.g. 2026-12"),
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    """A month's limits, its total and what carries into it. Spending stays
    on /spending."""
    return BudgetService(db).get_month(user_id, month)


@router.put("", response_model=BudgetMonthResponse)
def set_budget_limit(
    payload: BudgetLimitPayload,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    """Set or clear one limit, for its month only or from it on. Returns the
    month."""
    return BudgetService(db).set_limit(user_id, payload)
