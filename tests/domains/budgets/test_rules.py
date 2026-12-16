"""The budget rules on their own: which limit applies, and the month's total."""

from datetime import date
from decimal import Decimal

from app.domains.budgets.rules import (
    Limit,
    Row,
    Tree,
    limits_in_force,
    months_between,
    total_limit,
)

NOV, DEC, JAN, FEB = (
    date(2026, 11, 1),
    date(2026, 12, 1),
    date(2027, 1, 1),
    date(2027, 2, 1),
)


def row(month, amount, scope="from_month", target="category", key="food"):
    return Row(
        target=target,
        key=key,
        month=month,
        scope=scope,
        amount=None if amount is None else Decimal(amount),
    )


def amounts(rows, month):
    return {
        (item.target, item.key): item.amount for item in limits_in_force(rows, month)
    }


def test_from_month_keeps_applying_until_a_later_one():
    rows = [row(NOV, "500"), row(JAN, "700")]

    assert amounts(rows, NOV) == {("category", "food"): Decimal("500")}
    assert amounts(rows, DEC) == {("category", "food"): Decimal("500")}
    assert amounts(rows, FEB) == {("category", "food"): Decimal("700")}


def test_nothing_applies_before_the_first_row():
    assert amounts([row(DEC, "500")], NOV) == {}


def test_only_month_wins_in_its_month_and_nowhere_else():
    rows = [row(NOV, "500"), row(DEC, "900", scope="only_month")]

    assert amounts(rows, DEC) == {("category", "food"): Decimal("900")}
    assert amounts(rows, JAN) == {("category", "food"): Decimal("500")}


def test_a_null_amount_removes_the_limit():
    rows = [row(NOV, "500"), row(JAN, None)]

    assert amounts(rows, DEC) == {("category", "food"): Decimal("500")}
    assert amounts(rows, JAN) == {}
    # Only this month without a limit
    rows = [row(NOV, "500"), row(DEC, None, scope="only_month")]
    assert amounts(rows, DEC) == {}
    assert amounts(rows, JAN) == {("category", "food"): Decimal("500")}


def test_a_limit_remembers_when_it_was_set():
    [limit] = limits_in_force([row(NOV, "500")], JAN)

    assert (limit.scope, limit.since) == ("from_month", NOV)


def tree():
    """Food (Groceries, Restaurants) and Home (Utilities (Power), Rent),
    plus Cars outside any group."""
    t = Tree()
    for gid, parent in [("food", None), ("home", None), ("utilities", "home")]:
        t.group_parents[gid] = parent
        t.group_names[gid] = gid.title()
    for cid, group in [
        ("groceries", "food"),
        ("restaurants", "food"),
        ("power", "utilities"),
        ("rent", "home"),
        ("cars", None),
    ]:
        t.category_groups[cid] = group
        t.category_names[cid] = cid.title()
    return t


def limit(target, key, amount):
    return Limit(target, key, Decimal(amount), "from_month", NOV)


def test_no_limits_means_no_total():
    assert total_limit(tree(), []) is None


def test_a_group_without_a_limit_counts_the_limits_below_it():
    limits = [
        limit("category", "groceries", "800"),
        limit("category", "restaurants", "300"),
        limit("category", "power", "200"),
        limit("category", "cars", "150"),
    ]

    # Food 1100 + Home (Utilities 200) + Cars 150
    assert total_limit(tree(), limits) == Decimal("1450")


def test_a_group_limit_caps_everything_below_it():
    limits = [
        limit("group", "food", "1000"),
        limit("category", "groceries", "800"),
        limit("category", "restaurants", "300"),
        limit("group", "home", "2000"),
        limit("category", "power", "200"),
    ]

    # Food's own 1000, not 1100; Home's own 2000
    assert total_limit(tree(), limits) == Decimal("3000")


def test_the_total_set_for_the_month_wins():
    limits = [limit("total", None, "5000"), limit("category", "cars", "150")]

    assert total_limit(tree(), limits) == Decimal("5000")


def test_a_deleted_categorys_limit_goes_back_to_the_total():
    limits = [
        limit("category", "groceries", "800"),
        Limit("released", "old-id", Decimal("300"), "from_month", NOV, "Gym"),
    ]

    assert total_limit(tree(), limits) == Decimal("1100")
    # Even when it's the only one left
    assert total_limit(tree(), limits[1:]) == Decimal("300")


def test_the_tree_survives_a_snapshot():
    assert Tree.from_json(tree().to_json()) == tree()
    original = limit("category", "cars", "150.50")
    assert Limit.from_json(original.to_json()) == original


def test_months_between_crosses_the_year():
    assert months_between(NOV, FEB) == [NOV, DEC, JAN, FEB]
    assert months_between(DEC, DEC) == [DEC]
