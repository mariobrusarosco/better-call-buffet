from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session
from app.domains.spending.schemas import SpendingResponse
from app.domains.spending.service import SpendingService

router = APIRouter()


@router.get("", response_model=SpendingResponse)
def get_spending(
    month: str = Query(..., description="Competência month, e.g. 2026-11"),
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    """Expenses and income for one month, per category and person."""
    return SpendingService(db).get_month(user_id, month)
