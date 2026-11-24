"""GET /accounts/{id}/transactions with the source and tag presence filters the
account's transaction list uses.

- source_ids keeps the rows of the given account and/or linked cards; the
  account's own id stands for its direct rows.
- has_tags=false keeps the untagged rows only; true keeps the tagged ones."""

from datetime import datetime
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
from app.domains.tags.models import Tag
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
        email="account-transactions-source-tags@example.test",
        full_name="Source And Tags Test",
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
    cards = {}
    for name in ("Nubank Ultra", "Nubank Gold"):
        card = CreditCard(
            user_id=user.id,
            broker_id=broker.id,
            account_id=account.id,
            name=name,
            brand="mastercard",
        )
        db_session.add(card)
        cards[name] = card
    tag = Tag(user_id=user.id, name="uber", normalized_name="uber")
    db_session.add(tag)
    db_session.flush()

    def add_expense(description, card=None, tagged=False):
        db_session.add(
            Transaction(
                user_id=user.id,
                broker_id=broker.id,
                account_id=None if card else account.id,
                credit_card_id=cards[card].id if card else None,
                date=datetime(2026, 10, 15),
                amount=100,
                description=description,
                movement_type="expense",
                tags=[tag] if tagged else [],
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
            f"/api/v1/accounts/{account.id}/transactions",
            params={"include_credit_cards": "true", **params},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        descriptions = sorted(item["description"] for item in body["data"])
        assert body["meta"]["total"] == len(descriptions)
        return descriptions

    yield SimpleNamespace(
        add_expense=add_expense,
        listed=listed,
        account_id=str(account.id),
        card_ids={name: str(card.id) for name, card in cards.items()},
    )
    app.dependency_overrides.clear()


@pytest.fixture
def mixed(world):
    world.add_expense("Rent")
    world.add_expense("Uber ride", card="Nubank Ultra", tagged=True)
    world.add_expense("Groceries", card="Nubank Ultra")
    world.add_expense("Flight", card="Nubank Gold", tagged=True)
    return world


def test_source_ids_keep_the_account_rows(mixed):
    assert mixed.listed(source_ids=[mixed.account_id]) == ["Rent"]


def test_source_ids_keep_one_card_rows(mixed):
    ultra = mixed.card_ids["Nubank Ultra"]

    assert mixed.listed(source_ids=[ultra]) == ["Groceries", "Uber ride"]


def test_source_ids_combine_account_and_card(mixed):
    gold = mixed.card_ids["Nubank Gold"]

    assert mixed.listed(source_ids=[mixed.account_id, gold]) == ["Flight", "Rent"]


def test_has_tags_false_keeps_untagged_rows(mixed):
    assert mixed.listed(has_tags="false") == ["Groceries", "Rent"]


def test_has_tags_true_keeps_tagged_rows(mixed):
    assert mixed.listed(has_tags="true") == ["Flight", "Uber ride"]


def test_source_and_tag_filters_combine(mixed):
    ultra = mixed.card_ids["Nubank Ultra"]

    assert mixed.listed(source_ids=[ultra], has_tags="false") == ["Groceries"]
