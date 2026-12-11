from datetime import date
from decimal import Decimal
from typing import List, NamedTuple, Optional, Sequence, cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.error_handlers import ValidationError
from app.core.utils.date import add_months
from app.domains.accounts.models import Account
from app.domains.accounts.repository import AccountRepository
from app.domains.accounts.schemas import AccountType
from app.domains.investments.repository import InvestmentRepository, Movement
from app.domains.investments.service import (
    ONE_DAY,
    ZERO,
    Point,
    balance_at_end_of,
    growth_by_month,
    to_point,
)
from app.domains.net_worth.constants import (
    BASE_CURRENCY,
    STALE_AFTER_DAYS,
    BridgeLineKey,
    NetWorthGroupKey,
    NetWorthScope,
)
from app.domains.net_worth.schemas import (
    NetWorthBridgeLine,
    NetWorthBridgeResponse,
    NetWorthGroup,
    NetWorthHistoryMeta,
    NetWorthHistoryPoint,
    NetWorthHistoryResponse,
    NetWorthLine,
    NetWorthResponse,
    NetWorthSide,
)

SCOPE = NetWorthScope.INVESTMENTS


class Holding(NamedTuple):
    """An account with everything needed to value it at any date."""

    account: Account
    points: List[Point]
    movements: List[Movement]


# ---- Pure calculations --------------------------------------------------------


def month_ends(date_from: date, date_to: date) -> List[date]:
    """The last day of every month in the range. The last one stops at
    `date_to`, so a month cut short ends there."""
    ends = []
    month = date_from.replace(day=1)
    while month <= date_to:
        next_month = add_months(month, 1)
        ends.append(min(next_month - ONE_DAY, date_to))
        month = next_month
    return ends


def last_observed_on(points: Sequence[Point], as_of: date) -> Optional[date]:
    """The day of the latest saved balance up to `as_of`."""
    return max((point.date for point in points if point.date <= as_of), default=None)


def is_stale(observed_on: Optional[date], as_of: date) -> bool:
    if observed_on is None:
        return True
    return (as_of - observed_on).days > STALE_AFTER_DAYS


def value_at(holdings: Sequence[Holding], day: date) -> Decimal:
    """What the holdings were worth at the end of `day`."""
    return sum(
        (balance_at_end_of(day, h.points, h.movements) for h in holdings),
        ZERO,
    )


def deposited_during(date_from: date, date_to: date, holding: Holding) -> Decimal:
    """What went in minus what came out."""
    return sum(
        (amount for day, amount in holding.movements if date_from <= day <= date_to),
        ZERO,
    )


def grew_during(date_from: date, date_to: date, holding: Holding) -> Decimal:
    """What the market added, read from the closings inside the range."""
    months = growth_by_month(date_from, date_to, holding.points, holding.movements)
    return sum((month.growth for month in months.values()), ZERO)


def opened_during(date_from: date, date_to: date, holding: Holding) -> Decimal:
    """The opening balance, when the account started inside the range. That
    money entered tracking; it isn't a gain."""
    points = holding.points
    if points and date_from <= points[0].date <= date_to:
        return points[0].balance
    return ZERO


def to_line(holding: Holding, as_of: date) -> NetWorthLine:
    observed_on = last_observed_on(holding.points, as_of)
    return NetWorthLine(
        id=cast(UUID, holding.account.id),
        name=cast(str, holding.account.name),
        currency=cast(str, holding.account.currency),
        amount=balance_at_end_of(as_of, holding.points, holding.movements),
        last_observed_on=observed_on,
        is_stale=is_stale(observed_on, as_of),
    )


def reject_future(day: date, name: str) -> None:
    if day > date.today():
        raise ValidationError(
            message=f"{name} can't be in the future",
            error_code="DATE_IN_FUTURE",
        )


def range_end(date_from: date, date_to: date) -> date:
    """The end of a valid range, cut at today: days that haven't happened have
    nothing to report."""
    if date_from > date_to:
        raise ValidationError(
            message="date_from can't be after date_to",
            error_code="INVALID_DATE_RANGE",
        )
    reject_future(date_from, "date_from")
    return min(date_to, date.today())


# ---- Service ------------------------------------------------------------------


class NetWorthService:
    """Reads other domains' data and stores nothing, so correcting a
    transaction or backfilling a closing also corrects past months. The first
    release covers investment accounts only (ADR 012, section 8)."""

    def __init__(self, db: Session):
        self.account_repository = AccountRepository(db)
        self.investment_repository = InvestmentRepository(db)

    def get_balance_sheet(self, user_id: UUID, as_of: date) -> NetWorthResponse:
        """Each account holding something at the end of `as_of`, largest
        first. Accounts in another currency are listed apart."""
        reject_future(as_of, "as_of")

        lines = [to_line(holding, as_of) for holding in self._holdings(user_id)]
        lines = [line for line in lines if line.amount != 0]
        lines.sort(key=lambda line: line.amount, reverse=True)
        counted = [line for line in lines if line.currency == BASE_CURRENCY]
        total = sum((line.amount for line in counted), ZERO)
        groups = [
            NetWorthGroup(key=NetWorthGroupKey.INVESTMENTS, total=total, lines=counted)
        ]
        return NetWorthResponse(
            as_of=as_of,
            scope=SCOPE,
            currency=BASE_CURRENCY,
            net_worth=total,
            assets=NetWorthSide(total=total, groups=groups if counted else []),
            liabilities=NetWorthSide(total=ZERO, groups=[]),
            other_currencies=[line for line in lines if line.currency != BASE_CURRENCY],
        )

    def get_history(
        self, user_id: UUID, date_from: date, date_to: date
    ) -> NetWorthHistoryResponse:
        """One point per month in the range."""
        date_to = range_end(date_from, date_to)
        holdings = self._counted_holdings(user_id)

        points = []
        for day in month_ends(date_from, date_to):
            total = value_at(holdings, day)
            points.append(
                NetWorthHistoryPoint(
                    month=day.strftime("%Y-%m"),
                    date=day,
                    assets=total,
                    liabilities=ZERO,
                    net_worth=total,
                )
            )
        return NetWorthHistoryResponse(
            data=points,
            meta=NetWorthHistoryMeta(
                total=len(points), scope=SCOPE, currency=BASE_CURRENCY
            ),
        )

    def get_bridge(
        self, user_id: UUID, date_from: date, date_to: date
    ) -> NetWorthBridgeResponse:
        """What changed between the end of the day before `date_from` and the
        end of `date_to`. `unexplained` is whatever the other lines don't
        cover, so the lines always add up to the change."""
        date_to = range_end(date_from, date_to)
        holdings = self._counted_holdings(user_id)

        started_with = value_at(holdings, date_from - ONE_DAY)
        ended_with = value_at(holdings, date_to)
        change = ended_with - started_with
        deposits = sum(
            (deposited_during(date_from, date_to, h) for h in holdings), ZERO
        )
        growth = sum((grew_during(date_from, date_to, h) for h in holdings), ZERO)
        opened = sum((opened_during(date_from, date_to, h) for h in holdings), ZERO)

        return NetWorthBridgeResponse(
            date_from=date_from,
            date_to=date_to,
            scope=SCOPE,
            currency=BASE_CURRENCY,
            started_with=started_with,
            ended_with=ended_with,
            change=change,
            lines=[
                NetWorthBridgeLine(key=BridgeLineKey.DEPOSITS, amount=deposits),
                NetWorthBridgeLine(key=BridgeLineKey.MARKET_GROWTH, amount=growth),
                NetWorthBridgeLine(key=BridgeLineKey.OPENING_BALANCES, amount=opened),
                NetWorthBridgeLine(
                    key=BridgeLineKey.UNEXPLAINED,
                    amount=change - deposits - growth - opened,
                ),
            ],
        )

    def _holdings(self, user_id: UUID) -> List[Holding]:
        """Every investment account that isn't deleted. Inactive ones count:
        closing an account must not rewrite the months it was open."""
        accounts = [
            account
            for is_active in (True, False)
            for account in self.account_repository.get_by_user_and_status(
                user_id, is_active=is_active, account_type=AccountType.INVESTMENT
            )
        ]
        account_ids = [cast(UUID, account.id) for account in accounts]
        points = self.investment_repository.get_points_by_account(account_ids)
        movements = self.investment_repository.get_movements_by_account(
            account_ids, user_id
        )
        return [
            Holding(
                account,
                [to_point(point) for point in points.get(account_id, [])],
                movements.get(account_id, []),
            )
            for account_id, account in zip(account_ids, accounts)
        ]

    def _counted_holdings(self, user_id: UUID) -> List[Holding]:
        """The holdings that go into totals."""
        return [
            holding
            for holding in self._holdings(user_id)
            if holding.account.currency == BASE_CURRENCY
        ]
