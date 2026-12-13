"""A ready-made set of categories for a new account, already mapped to types.

Groups hold categories; each category lists the families or types that go to
it. Types left out (marketplace, refunds, money from a person) are ambiguous on
purpose: they are decided per row.
"""

from dataclasses import dataclass
from typing import Literal, Tuple

Kind = Literal["expense", "income"]


@dataclass(frozen=True)
class StarterCategory:
    name: str
    taxonomy_keys: Tuple[str, ...]


@dataclass(frozen=True)
class StarterGroup:
    name: str
    kind: Kind
    categories: Tuple[StarterCategory, ...]


def _c(name: str, *keys: str) -> StarterCategory:
    return StarterCategory(name=name, taxonomy_keys=keys)


STARTER_SET: Tuple[StarterGroup, ...] = (
    StarterGroup(
        "Home",
        "expense",
        (
            _c("Rent", "rent"),
            _c("Condo", "condo_fee"),
            _c("Bills", "bills"),
            _c("Home upkeep", "home"),
        ),
    ),
    StarterGroup(
        "Food",
        "expense",
        (
            _c("Restaurants", "food_drink"),
            _c("Delivery", "delivery"),
            _c("Groceries", "groceries"),
        ),
    ),
    StarterGroup(
        "Transport",
        "expense",
        (
            _c("Rides", "ride_hailing", "taxi"),
            _c("Public transit", "public_transit"),
            _c("Car", "transport"),
        ),
    ),
    StarterGroup(
        "Health",
        "expense",
        (
            _c("Pharmacy", "pharmacy"),
            _c("Health plan", "health_plan"),
            _c("Doctors & exams", "health"),
            _c("Gym", "gym_fitness"),
        ),
    ),
    StarterGroup(
        "Shopping",
        "expense",
        (
            _c("Clothes", "clothing"),
            _c("Electronics", "electronics"),
            _c("Shopping", "shopping"),
            _c("Personal care", "personal_care"),
        ),
    ),
    StarterGroup(
        "Fun",
        "expense",
        (
            _c("Subscriptions", "subscriptions"),
            _c("Going out", "entertainment"),
            _c("Travel", "travel"),
        ),
    ),
    StarterGroup(
        "Life",
        "expense",
        (
            _c("Education", "education"),
            _c("Pets", "pets"),
            _c("Gifts & donations", "gifts_donations"),
        ),
    ),
    StarterGroup(
        "Fees & taxes",
        "expense",
        (
            _c("Fees & interest", "bank_fees", "interest_charges"),
            _c("Taxes", "taxes"),
            _c("Insurance", "insurance"),
        ),
    ),
    StarterGroup(
        "Earnings",
        "income",
        (
            _c("Salary", "salary"),
            _c("Extra income", "freelance"),
            _c("Yield", "interest_income"),
            _c("Cashback", "cashback"),
        ),
    ),
)
