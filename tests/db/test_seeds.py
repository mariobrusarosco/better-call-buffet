"""The seed profiles, run for real inside a transaction that is rolled back."""

from datetime import date
from unittest.mock import patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.db.model_registration  # noqa: F401 - register every relationship
from app.db.connection_and_session import get_engine
from app.core.utils.date import add_months
from app.db.seeds import SeedError, seed_profile
from app.domains.accounts.models import Account
from app.domains.balance_points.service import BalancePointService
from app.domains.budgets.service import BudgetService
from app.domains.categories.models import Category, Person
from app.domains.credit_cards.models import CreditCard
from app.domains.installments.models import InstallmentPlan
from app.domains.subscriptions.models import Subscription
from app.domains.transactions.models import Transaction
from app.domains.users.models import User
from app.domains.users.service import UserService

TODAY = date(2026, 11, 28)


@pytest.fixture
def db_session():
    """A session inside a transaction that is always rolled back, so service
    commits never reach the database."""
    connection = get_engine().connect()
    outer_transaction = connection.begin()
    session = Session(bind=connection)
    try:
        yield session
    finally:
        session.close()
        if outer_transaction.is_active:
            outer_transaction.rollback()
        connection.close()


@pytest.fixture
def demo_user(db_session):
    """The demo profile's user, made here so the test owns it either way."""
    users = UserService(db_session)
    user = users.get_user_by_email("demo@example.com")
    if user is None:
        user = User(
            email="demo@example.com", full_name="Demo", hashed_password="not-used"
        )
        db_session.add(user)
        db_session.flush()
    return user


def count(db: Session, model, user_id) -> int:
    return db.scalar(
        select(func.count()).select_from(model).where(model.user_id == user_id)
    )


def test_demo_seeds_a_year_with_everything_due_linked(db_session, demo_user):
    seed_profile(db_session, "demo", reset=True, today=TODAY)
    user_id = demo_user.id

    assert count(db_session, Transaction, user_id) > 300
    newest = db_session.scalar(
        select(func.max(Transaction.date)).where(Transaction.user_id == user_id)
    )
    assert newest.date() <= TODAY

    subscriptions = db_session.scalars(
        select(Subscription).where(Subscription.user_id == user_id)
    ).all()
    assert len(subscriptions) == 7
    assert all(item.next_due_date > TODAY for item in subscriptions)

    plans = {
        plan.name: plan
        for plan in db_session.scalars(
            select(InstallmentPlan).where(InstallmentPlan.user_id == user_id)
        )
    }
    assert plans["Noise-cancelling headphones"].status.value == "finished"
    assert plans["Laptop"].status.value == "active"

    balances = BalancePointService(db_session)
    for account in db_session.scalars(
        select(Account).where(Account.user_id == user_id)
    ):
        assert balances.calculate_account_balance(account.id, user_id) > 0


def test_demo_spending_is_categorized_with_the_starter_set(db_session, demo_user):
    seed_profile(db_session, "demo", reset=True, today=TODAY)
    user_id = demo_user.id

    assert count(db_session, Category, user_id) > 20
    uncategorized = db_session.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(
            Transaction.user_id == user_id,
            Transaction.movement_type.in_(["expense", "income"]),
            Transaction.ignored.is_(False),
            Transaction.category_id.is_(None),
        )
    )
    assert uncategorized == 0


def test_seeding_touches_only_the_profile_user(db_session, demo_user):
    other = User(email="someone-else@example.test", hashed_password="not-used")
    db_session.add(other)
    db_session.flush()
    others_before = db_session.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.user_id != demo_user.id)
    )

    seed_profile(db_session, "demo", reset=True, today=TODAY)

    assert db_session.get(User, other.id) is not None
    others_after = db_session.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.user_id != demo_user.id)
    )
    assert others_after == others_before


def test_reseeding_needs_reset_and_gives_the_same_data(db_session, demo_user):
    first = seed_profile(db_session, "demo", reset=True, today=TODAY)

    with pytest.raises(SeedError, match="already has data"):
        seed_profile(db_session, "demo", today=TODAY)

    second = seed_profile(db_session, "demo", reset=True, today=TODAY)
    assert second.transactions == first.transactions
    assert count(db_session, Transaction, demo_user.id) == first.transactions


def test_starter_creates_its_user_with_the_given_password(db_session):
    if UserService(db_session).get_user_by_email("starter@example.com"):
        pytest.skip("starter@example.com already exists in this database")

    result = seed_profile(
        db_session, "starter", password="starter-password", today=TODAY
    )

    assert result.created_user
    users = UserService(db_session)
    assert users.authenticate_user("starter@example.com", "starter-password")


def test_a_new_user_needs_a_password(db_session):
    if UserService(db_session).get_user_by_email("starter@example.com"):
        pytest.skip("starter@example.com already exists in this database")

    with pytest.raises(SeedError, match="SEED_USER_PASSWORD"):
        seed_profile(db_session, "starter", today=TODAY)


def test_unknown_profile(db_session):
    with pytest.raises(SeedError, match="Unknown profile"):
        seed_profile(db_session, "nope")


def test_demo_card_purchases_count_in_their_invoices_month(db_session, demo_user):
    """Platinum closes on the 3rd and is due on the 10th: a purchase on the
    3rd or later lands on next month's invoice. Gold closes on the 28th and is
    due on the 5th of the next month."""
    seed_profile(db_session, "demo", reset=True, today=TODAY)
    card_rows = db_session.execute(
        select(CreditCard.name, Transaction.date, Transaction.competence_month)
        .join(CreditCard, CreditCard.id == Transaction.credit_card_id)
        .where(Transaction.user_id == demo_user.id)
    ).all()

    def expected(name, day):
        month = day.replace(day=1)
        closing, months_to_due = (3, 0) if name == "Aurora Platinum" else (28, 1)
        closes = month if day.day < closing else add_months(month, 1)
        return add_months(closes, months_to_due)

    assert card_rows
    assert all(
        competence == expected(name, when.date())
        for name, when, competence in card_rows
    )
    assert any(competence > when.date() for _, when, competence in card_rows)


def test_demo_has_people_refunds_and_a_year_of_budgets(db_session, demo_user):
    seed_profile(db_session, "demo", reset=True, today=TODAY)
    user_id = demo_user.id

    people = db_session.scalars(
        select(Person.name).where(Person.user_id == user_id, Person.is_me.is_(False))
    ).all()
    assert sorted(people) == ["Mother", "Partner"]
    refunds = db_session.scalar(
        select(func.count())
        .select_from(Transaction)
        .join(Category, Category.id == Transaction.category_id)
        .where(
            Transaction.user_id == user_id,
            Transaction.movement_type == "income",
            Category.kind == "expense",
        )
    )
    assert refunds == 2

    # Budgets start in the second seeded month; earlier months have none
    budgets = BudgetService(db_session)
    assert budgets.get_month(user_id, "2025-12").status == "before_budgets"
    with patch(
        "app.domains.budgets.freezing.current_month", lambda: TODAY.replace(day=1)
    ):
        november = budgets.get_month(user_id, "2026-11")
    assert november.first_month == "2026-01"
    assert november.status == "open"
    assert november.total_limit and november.total_limit > 0
    # Every month behind has limits, so the carry is known
    assert november.months_without_limits == []
    assert november.carry is not None
    assert [m.status for m in november.carry_months] == ["frozen"] * 10
