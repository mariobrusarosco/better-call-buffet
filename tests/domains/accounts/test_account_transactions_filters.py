"""GET /accounts/{id}/transactions, end to end, as the frontend's Expenses tab
calls it.

- Soft-deleted transactions (for example the old rows left behind when an
  invoice is imported again) never show up, with or without the linked cards.
- card_date_basis=competence matches card rows by their invoice month, as the
  account Overview (cashflow card_spending) counts them, while account rows
  keep their own date. Both screens then show the same Expenses total."""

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
from app.domains.credit_cards.models import CreditCard
from app.domains.transactions.models import Transaction
from app.domains.users.models import User
from app.main import app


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
def world(db_session):
    user = User(
        email="account-transactions-deleted@example.test",
        full_name="Deleted Transactions Test",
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
    db_session.add(account)
    db_session.flush()
    card = CreditCard(
        user_id=user.id,
        broker_id=broker.id,
        account_id=account.id,
        name="Nubank Ultra",
        brand="mastercard",
    )
    db_session.add(card)
    db_session.flush()

    def add_expense(
        description,
        is_deleted=False,
        on_card=False,
        posted=None,
        competence=None,
    ):
        db_session.add(
            Transaction(
                user_id=user.id,
                broker_id=broker.id,
                account_id=None if on_card else account.id,
                credit_card_id=card.id if on_card else None,
                date=posted or datetime(2026, 9, 29),
                competence_month=competence
                or (posted or datetime(2026, 9, 29)).date().replace(day=1),
                amount=1800,
                description=description,
                movement_type="expense",
                is_deleted=is_deleted,
            )
        )
        db_session.commit()

    def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user_id] = lambda: user.id
    client = TestClient(app)

    def listed(**params):
        response = client.get(
            f"/api/v1/accounts/{account.id}/transactions", params=params
        )
        assert response.status_code == 200, response.text
        body = response.json()
        descriptions = sorted(item["description"] for item in body["data"])
        assert body["meta"]["total"] == len(descriptions)
        return descriptions

    yield SimpleNamespace(add_expense=add_expense, listed=listed)
    app.dependency_overrides.clear()


def test_account_transactions_skip_deleted(world):
    world.add_expense("Rent", is_deleted=False)
    world.add_expense("Old rent", is_deleted=True)

    assert world.listed() == ["Rent"]


def test_account_and_card_transactions_skip_deleted(world):
    world.add_expense("Rent", is_deleted=False)
    world.add_expense("Old rent", is_deleted=True)
    world.add_expense("Parcela 3/10", is_deleted=False, on_card=True)
    world.add_expense("Old import", is_deleted=True, on_card=True)

    listed = world.listed(include_credit_cards="true")
    assert listed == ["Parcela 3/10", "Rent"]


def test_card_rows_follow_their_invoice_month(world):
    world.add_expense("Rent", posted=datetime(2026, 9, 5))
    world.add_expense("Groceries", on_card=True, posted=datetime(2026, 9, 12))
    # Posted on Sep 29, billed on the November invoice
    world.add_expense(
        "Parcela 7/10",
        on_card=True,
        posted=datetime(2026, 9, 29),
        competence=date(2026, 11, 1),
    )
    september = {
        "include_credit_cards": "true",
        "date_from": "2026-09-01",
        "date_to": "2026-09-30",
    }
    november = {
        **september,
        "date_from": "2026-11-01",
        "date_to": "2026-11-30",
    }

    by_invoice_month = {"card_date_basis": "competence"}

    assert world.listed(**september) == [
        "Groceries",
        "Parcela 7/10",
        "Rent",
    ]
    assert world.listed(**september, **by_invoice_month) == [
        "Groceries",
        "Rent",
    ]
    assert world.listed(**november, **by_invoice_month) == ["Parcela 7/10"]
