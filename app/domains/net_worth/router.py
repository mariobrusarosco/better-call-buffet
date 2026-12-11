from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session
from app.domains.net_worth.schemas import (
    NetWorthBridgeResponse,
    NetWorthHistoryResponse,
    NetWorthResponse,
)
from app.domains.net_worth.service import NetWorthService

router = APIRouter()


def get_net_worth_service(db: Session = Depends(get_db_session)) -> NetWorthService:
    return NetWorthService(db)


@router.get("", response_model=NetWorthResponse)
def get_net_worth(
    as_of: Optional[date] = Query(None, description="Defaults to today"),
    user_id: UUID = Depends(get_current_user_id),
    service: NetWorthService = Depends(get_net_worth_service),
):
    """The balance sheet at the end of a day. `scope` says what it covers: for
    now, investment accounts only."""
    return service.get_balance_sheet(user_id, as_of or date.today())


@router.get("/history", response_model=NetWorthHistoryResponse)
def get_net_worth_history(
    date_from: date,
    date_to: date,
    user_id: UUID = Depends(get_current_user_id),
    service: NetWorthService = Depends(get_net_worth_service),
):
    """One point per month in the range, on the month's last day."""
    return service.get_history(user_id, date_from, date_to)


@router.get("/bridge", response_model=NetWorthBridgeResponse)
def get_net_worth_bridge(
    date_from: date,
    date_to: date,
    user_id: UUID = Depends(get_current_user_id),
    service: NetWorthService = Depends(get_net_worth_service),
):
    """What changed between two dates: what went in, what the market added,
    and anything left unexplained."""
    return service.get_bridge(user_id, date_from, date_to)
