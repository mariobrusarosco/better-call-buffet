from datetime import date
from decimal import Decimal

import pytest

from app.domains.investments.service import Point
from app.domains.net_worth.service import is_stale, last_observed_on, month_ends

# ---- Month ends -----------------------------------------------------------------


def test_month_ends_cover_every_month_of_the_range():
    assert month_ends(date(2023, 1, 15), date(2023, 3, 31)) == [
        date(2023, 1, 31),
        date(2023, 2, 28),
        date(2023, 3, 31),
    ]


def test_the_last_month_stops_at_the_end_of_the_range():
    assert month_ends(date(2023, 1, 1), date(2023, 2, 10)) == [
        date(2023, 1, 31),
        date(2023, 2, 10),
    ]


def test_a_range_inside_one_month_has_a_single_end():
    assert month_ends(date(2023, 1, 5), date(2023, 1, 10)) == [date(2023, 1, 10)]


def test_month_ends_cross_the_year_and_know_leap_years():
    assert month_ends(date(2023, 12, 1), date(2024, 2, 29)) == [
        date(2023, 12, 31),
        date(2024, 1, 31),
        date(2024, 2, 29),
    ]


# ---- Freshness ------------------------------------------------------------------


def test_last_observed_on_ignores_balances_after_the_date():
    points = [
        Point(date(2022, 12, 31), Decimal("1000.00")),
        Point(date(2023, 1, 31), Decimal("1100.00")),
        Point(date(2023, 2, 28), Decimal("1200.00")),
    ]

    assert last_observed_on(points, date(2023, 2, 27)) == date(2023, 1, 31)


def test_nothing_was_observed_before_the_first_balance():
    points = [Point(date(2023, 1, 31), Decimal("1100.00"))]

    assert last_observed_on(points, date(2023, 1, 30)) is None


@pytest.mark.parametrize(
    "as_of, expected",
    [(date(2023, 3, 7), False), (date(2023, 3, 8), True)],
    ids=["35 days", "36 days"],
)
def test_a_line_goes_stale_after_35_days(as_of, expected):
    assert is_stale(date(2023, 1, 31), as_of) is expected


def test_a_line_nobody_ever_observed_is_stale():
    assert is_stale(None, date(2023, 1, 31)) is True
