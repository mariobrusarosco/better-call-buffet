"""GET /transactions as Spending's category lines use it: one category's rows
for a competência month (date_basis=competence), without ignored ones, and
only expenses and income (refunds included)."""

from datetime import date, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.db.model_registration  # noqa: F401 - register every relationship
from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session, get_engine
from app.domains.accounts.models import Account
from app.domains.brokers.models import Broker
from app.domains.categories.models import Category
from app.domains.transactions.models import Transaction
from app.domains.users.models import User
from app.main import app


@pytest.fixture
def db_session():
    """A session inside a transaction that is always rolled back."""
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
def world(db_session):
    user = User(
        email="spending-month-filters@example.test",
        full_name="Spending Filters Test",
        hashed_password="not-used",
    )
    db_session.add(user)
    db_session.flush()
    broker = Broker(user_id=user.id, name="Nubank", colors=["#820ad1"])
    db_session.add(broker)
    db_session.flush()
    account = Account(
        user_id=user.id, broker_id=broker.id, name="Nu Conta", type="savings"
    )
    dentist = Category(
        user_id=user.id, name="Dentist", normalized_name="dentist", kind="expense"
    )
    db_session.add_all([account, dentist])
    db_session.flush()

    def add(description, when, competence=None, movement_type="expense", **extra):
        db_session.add(
            Transaction(
                user_id=user.id,
                broker_id=broker.id,
                account_id=account.id,
                category_id=dentist.id,
                description=description,
                amount=100,
                date=when,
                competence_month=competence or when.date().replace(day=1),
                movement_type=movement_type,
                **extra,
            )
        )
        db_session.flush()

    def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user_id] = lambda: user.id
    client = TestClient(app)

    def descriptions(**params):
        response = client.get("/api/v1/transactions", params=params)
        assert response.status_code == 200, response.text
        return sorted(item["description"] for item in response.json()["data"])

    yield SimpleNamespace(add=add, descriptions=descriptions, dentist=dentist)
    app.dependency_overrides.clear()


def test_a_category_month_as_spending_counts_it(world):
    # Bought in October, billed in November: Spending counts it in November
    world.add("Card purchase", datetime(2026, 10, 28), competence=date(2026, 11, 1))
    # No competência month: its date's month counts
    world.add("Cleaning", datetime(2026, 11, 10))
    world.add("Refund", datetime(2026, 11, 12), movement_type="income")
    world.add("Ignored", datetime(2026, 11, 15), ignored=True)
    world.add("Moved money", datetime(2026, 11, 16), movement_type="transfer")
    world.add("October visit", datetime(2026, 10, 5))

    november = {
        "date_from": "2026-11-01T00:00:00",
        "date_to": "2026-11-30T23:59:59",
        "category_ids": str(world.dentist.id),
    }

    assert world.descriptions(
        **november,
        date_basis="competence",
        ignored="false",
        movement_type=["expense", "income"],
    ) == ["Card purchase", "Cleaning", "Refund"]

    # By transaction date, the card purchase stays in October
    assert "Card purchase" not in world.descriptions(**november)
    assert world.descriptions(**november, ignored="true") == ["Ignored"]
