"""Budgets end to end: setting limits, the carry, and frozen months."""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_current_user_id
from app.core.error_handlers import NotFoundError, ValidationError
from app.db.connection_and_session import get_db_session
from app.domains.budgets.schemas import BudgetLimitPayload
from app.domains.budgets.service import BudgetService
from app.domains.categories.schemas import CategoryCreate, CategoryUpdate, GroupCreate
from app.domains.categories.service import CategoryService
from app.main import app
from tests.domains.sample_world import close_session, make_world, open_session

NOV, DEC, JAN = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)


@pytest.fixture
def db():
    connection, outer, session = open_session()
    try:
        yield session
    finally:
        close_session(connection, outer, session)


@pytest.fixture
def world(db):
    return make_world(db, "budgets-integration@example.test")


@pytest.fixture
def today(monkeypatch):
    """Sets which month is open; every month before it has ended."""

    def set_month(month):
        monkeypatch.setattr("app.domains.budgets.freezing.current_month", lambda: month)

    set_month(DEC)
    return set_month


def category(db, world, name, kind="expense", group=None):
    return CategoryService(db).create_category(
        CategoryCreate(name=name, kind=kind, group_id=group.id if group else None),
        world.user.id,
    )


def group(db, world, name):
    return CategoryService(db).create_group(
        GroupCreate(name=name, kind="expense"), world.user.id
    )


def put(db, world, month, amount, scope="from_month", **target):
    return BudgetService(db).set_limit(
        world.user.id,
        BudgetLimitPayload(
            month=month,
            scope=scope,
            amount=None if amount is None else Decimal(amount),
            **{f"{key}_id": value.id for key, value in target.items()},
        ),
    )


def get(db, world, month):
    return BudgetService(db).get_month(world.user.id, month)


def test_a_limit_is_set_and_read_back(db, world, today):
    food = group(db, world, "Food")
    groceries = category(db, world, "Groceries", group=food)
    world.add(100, category_id=groceries.id, day=date(2026, 12, 5))

    december = put(db, world, "2026-12", "800", category=groceries)

    assert december.status == "open"
    assert december.first_month == "2026-12"
    assert [
        (item.target, item.category_id, item.amount, item.since)
        for item in december.limits
    ] == [("category", groceries.id, Decimal("800.00"), "2026-12")]
    assert (december.total_limit, december.total_is_set) == (Decimal("800.00"), False)
    assert (december.carry, december.carry_months) == (Decimal(0), [])
    assert {c.name for c in december.categories} == {"Groceries"}
    assert [(g.name, g.parent_id) for g in december.groups] == [("Food", None)]

    january = get(db, world, "2027-01")

    assert january.status == "future"
    assert [item.since for item in january.limits] == ["2026-12"]
    # December, still open, so far: 800 - 100
    assert january.carry == Decimal("700.00")
    [behind] = january.carry_months
    assert (behind.month, behind.status, behind.spent) == (
        "2026-12",
        "open",
        Decimal("100.00"),
    )


def test_writing_again_replaces_the_limit_and_only_month_stays_in_its_month(
    db, world, today
):
    cars = category(db, world, "Cars")

    put(db, world, "2026-12", "800", category=cars)
    put(db, world, "2026-12", "900", category=cars)
    put(db, world, "2027-01", "1200", scope="only_month", category=cars)
    put(db, world, "2027-03", None, category=cars)

    def cars_limit(month):
        return [item.amount for item in get(db, world, month).limits]

    assert cars_limit("2026-12") == [Decimal("900.00")]
    assert cars_limit("2027-01") == [Decimal("1200.00")]
    assert cars_limit("2027-02") == [Decimal("900.00")]
    assert cars_limit("2027-03") == []


def test_limits_are_refused_for_ended_months_income_and_two_targets(db, world, today):
    salary = category(db, world, "Salary", kind="income")
    cars = category(db, world, "Cars")
    food = group(db, world, "Food")

    with pytest.raises(ValidationError) as ended:
        put(db, world, "2026-11", "100", category=cars)
    with pytest.raises(ValidationError) as income:
        put(db, world, "2026-12", "100", category=salary)
    with pytest.raises(ValidationError) as both:
        put(db, world, "2026-12", "100", category=cars, group=food)
    other = make_world(db, "budgets-someone-else@example.test")
    with pytest.raises(NotFoundError):
        BudgetService(db).set_limit(
            other.user.id,
            BudgetLimitPayload(
                month="2026-12", scope="from_month", amount=1, category_id=cars.id
            ),
        )

    assert ended.value.error_code == "BUDGET_MONTH_FROZEN"
    assert income.value.error_code == "BUDGET_EXPENSE_ONLY"
    assert both.value.error_code == "BUDGET_ONE_TARGET"


def test_the_carry_goes_both_ways_and_counts_refunds(db, world, today):
    restaurants = category(db, world, "Restaurants")
    today(NOV)
    put(db, world, "2026-11", "1000")  # the monthly total
    # November: 1200 spent, 200 over
    world.add(1200, category_id=restaurants.id, day=date(2026, 11, 10))
    # December: 700 spent, 100 refunded: 400 left over
    world.add(700, category_id=restaurants.id, day=date(2026, 12, 3))
    world.add(
        100, movement_type="income", category_id=restaurants.id, day=date(2026, 12, 9)
    )

    today(JAN)
    january = get(db, world, "2027-01")

    assert [(m.month, m.status, m.result) for m in january.carry_months] == [
        ("2026-11", "frozen", Decimal("-200.00")),
        ("2026-12", "frozen", Decimal("400.00")),
    ]
    assert january.carry == Decimal("200.00")
    assert (january.total_limit, january.total_is_set) == (Decimal("1000.00"), True)


def test_an_ended_month_keeps_its_tree_and_limits_but_not_its_spending(
    db, world, today
):
    food = group(db, world, "Food")
    restaurants = category(db, world, "Restaurants", group=food)
    cars = category(db, world, "Cars")
    today(NOV)
    put(db, world, "2026-11", "500", category=restaurants)
    put(db, world, "2026-11", "300", category=cars)

    # December: Cars is deleted and Restaurants leaves Food
    today(DEC)
    categories = CategoryService(db)
    categories.delete_category(cars.id, world.user.id)
    categories.update_category(
        restaurants.id, CategoryUpdate(group_id=None), world.user.id
    )
    # A late import still lands in November
    world.add(50, category_id=restaurants.id, day=date(2026, 11, 20))

    november = get(db, world, "2026-11")
    assert november.status == "frozen"
    assert {c.name: c.group_id for c in november.categories} == {
        "Restaurants": food.id,
        "Cars": None,
    }
    assert {item.category_id: item.amount for item in november.limits} == {
        restaurants.id: Decimal("500"),
        cars.id: Decimal("300"),
    }
    assert november.total_limit == Decimal("800")

    december = get(db, world, "2026-12")
    assert {c.name: c.group_id for c in december.categories} == {"Restaurants": None}
    # Cars' 300 went back to the total
    assert {
        (item.target, item.released_name, item.amount) for item in december.limits
    } == {
        ("category", None, Decimal("500.00")),
        ("released", "Cars", Decimal("300.00")),
    }
    assert december.total_limit == Decimal("800.00")
    # November's spending is live: 800 - 50
    assert december.carry == Decimal("750")


def test_a_month_with_no_limits_holds_back_the_carry(db, world, today):
    today(NOV)
    put(db, world, "2026-11", "1000")
    put(db, world, "2026-12", None)  # December on: no total

    today(JAN)
    january = get(db, world, "2027-01")

    assert january.months_without_limits == ["2026-12"]
    assert january.carry is None
    assert january.total_limit is None


def test_a_month_before_the_first_budget_has_none(db, world, today):
    put(db, world, "2026-12", "1000")

    november = get(db, world, "2026-11")

    assert november.status == "before_budgets"
    assert (november.limits, november.total_limit, november.carry) == ([], None, None)


def test_the_api_sets_and_reads_a_month(db, world, today):
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user_id] = lambda: world.user.id
    try:
        client = TestClient(app)
        saved = client.put(
            "/api/v1/budgets",
            json={"month": "2026-12", "scope": "from_month", "amount": "2500.00"},
        )
        negative = client.put(
            "/api/v1/budgets",
            json={"month": "2026-12", "scope": "from_month", "amount": -1},
        )
        read = client.get("/api/v1/budgets", params={"month": "2026-12"})
    finally:
        app.dependency_overrides.clear()

    assert saved.status_code == 200, saved.text
    assert negative.status_code == 422
    assert read.json()["total_limit"] == "2500.00"
    assert read.json()["total_is_set"] is True
