from datetime import date
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel

from app.domains.net_worth.constants import (
    BridgeLineKey,
    NetWorthGroupKey,
    NetWorthScope,
)


class NetWorthLine(BaseModel):
    """One holding at a date. `last_observed_on` is the day of its latest saved
    balance up to that date, so `is_stale` tells how far to trust `amount`."""

    id: UUID
    name: str
    currency: str
    amount: Decimal
    last_observed_on: Optional[date] = None
    is_stale: bool


class NetWorthGroup(BaseModel):
    key: NetWorthGroupKey
    total: Decimal
    lines: List[NetWorthLine]


class NetWorthSide(BaseModel):
    total: Decimal
    groups: List[NetWorthGroup]


class NetWorthResponse(BaseModel):
    """The balance sheet at the end of `as_of`. `scope` says what it covers.
    `other_currencies` holds lines that aren't in any total."""

    as_of: date
    scope: NetWorthScope
    currency: str
    net_worth: Decimal
    assets: NetWorthSide
    liabilities: NetWorthSide
    other_currencies: List[NetWorthLine]


class NetWorthHistoryPoint(BaseModel):
    """A month's closing figures. `date` is the month's last day, or the last
    day covered when the month is cut short."""

    month: str  # YYYY-MM
    date: date
    assets: Decimal
    liabilities: Decimal
    net_worth: Decimal


class NetWorthHistoryMeta(BaseModel):
    total: int
    scope: NetWorthScope
    currency: str


class NetWorthHistoryResponse(BaseModel):
    data: List[NetWorthHistoryPoint]
    meta: NetWorthHistoryMeta


class NetWorthBridgeLine(BaseModel):
    """Positive when it raises net worth."""

    key: BridgeLineKey
    amount: Decimal


class NetWorthBridgeResponse(BaseModel):
    """What changed between two dates: `started_with` plus every line equals
    `ended_with`. A list, so a wider scope adds lines, not fields."""

    date_from: date
    date_to: date
    scope: NetWorthScope
    currency: str
    started_with: Decimal
    ended_with: Decimal
    change: Decimal
    lines: List[NetWorthBridgeLine]
