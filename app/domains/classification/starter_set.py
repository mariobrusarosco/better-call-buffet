"""A ready-made set of categories for a new account, in groups."""

from dataclasses import dataclass
from typing import Literal, Tuple

Kind = Literal["expense", "income"]


@dataclass(frozen=True)
class StarterCategory:
    name: str


@dataclass(frozen=True)
class StarterGroup:
    name: str
    kind: Kind
    categories: Tuple[StarterCategory, ...]


def _c(name: str) -> StarterCategory:
    return StarterCategory(name=name)


STARTER_SET: Tuple[StarterGroup, ...] = (
    StarterGroup(
        "Home",
        "expense",
        (
            _c("Rent"),
            _c("Condo"),
            _c("Bills"),
            _c("Home upkeep"),
        ),
    ),
    StarterGroup(
        "Food",
        "expense",
        (
            _c("Restaurants"),
            _c("Delivery"),
            _c("Groceries"),
        ),
    ),
    StarterGroup(
        "Transport",
        "expense",
        (
            _c("Rides"),
            _c("Public transit"),
            _c("Car"),
        ),
    ),
    StarterGroup(
        "Health",
        "expense",
        (
            _c("Pharmacy"),
            _c("Health plan"),
            _c("Doctors & exams"),
            _c("Gym"),
        ),
    ),
    StarterGroup(
        "Shopping",
        "expense",
        (
            _c("Clothes"),
            _c("Electronics"),
            _c("Shopping"),
            _c("Personal care"),
        ),
    ),
    StarterGroup(
        "Fun",
        "expense",
        (
            _c("Subscriptions"),
            _c("Going out"),
            _c("Travel"),
        ),
    ),
    StarterGroup(
        "Life",
        "expense",
        (
            _c("Education"),
            _c("Pets"),
            _c("Gifts & donations"),
        ),
    ),
    StarterGroup(
        "Fees & taxes",
        "expense",
        (
            _c("Fees & interest"),
            _c("Taxes"),
            _c("Insurance"),
        ),
    ),
    StarterGroup(
        "Earnings",
        "income",
        (
            _c("Salary"),
            _c("Extra income"),
            _c("Yield"),
            _c("Cashback"),
        ),
    ),
)
