"""The seed profiles, run for real inside a transaction that is rolled back."""

from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.db.model_registration  # noqa: F401 - register every relationship
from app.db.connection_and_session import get_engine
from app.db.seeds import SeedError, seed_profile
from app.domains.accounts.models import Account
from app.domains.balance_points.service import BalancePointService
from app.domains.categories.models import Category
from app.domains.classification.models import CategoryTypeMapping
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
    assert count(db_session, CategoryTypeMapping, user_id) > 20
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
