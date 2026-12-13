"""PATCH /credit_cards/{id} and PATCH /accounts/{id} against a real database.

Everything runs inside a transaction that is rolled back after each test.
"""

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
from app.domains.users.models import User
from app.main import app


@pytest.fixture
def world():
    connection = get_engine().connect()
    outer_transaction = connection.begin()
    session = Session(bind=connection)

    user = User(
        email="edit-cards@example.test", full_name="Edit Test", hashed_password="x"
    )
    session.add(user)
    session.flush()
    broker = Broker(user_id=user.id, name="Edit Broker", colors=["#000000"])
    session.add(broker)
    session.flush()
    account = Account(
        user_id=user.id, broker_id=broker.id, name="Checking", type="cash"
    )
    other_account = Account(
        user_id=user.id, broker_id=broker.id, name="Savings", type="savings"
    )
    session.add_all([account, other_account])
    session.flush()
    card = CreditCard(
        user_id=user.id,
        broker_id=broker.id,
        account_id=account.id,
        name="Nubank Ultra",
        brand="mastercard",
        last_four_digits="1234",
        credit_limit=5000,
        due_day=5,
    )
    other_card = CreditCard(
        user_id=user.id,
        broker_id=broker.id,
        account_id=account.id,
        name="Itaú Click",
        brand="visa",
        last_four_digits="9876",
    )
    session.add_all([card, other_card])
    session.commit()

    def override_db():
        yield session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user_id] = lambda: user.id

    yield SimpleNamespace(
        client=TestClient(app),
        card_url=f"/api/v1/credit_cards/{card.id}",
        account_url=f"/api/v1/accounts/{account.id}",
    )

    app.dependency_overrides.clear()
    session.close()
    if outer_transaction.is_active:
        outer_transaction.rollback()
    connection.close()


def test_patch_credit_card_changes_only_the_fields_sent(world):
    response = world.client.patch(
        world.card_url, json={"credit_limit": 8000, "due_day": 12}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["credit_limit"] == 8000
    assert body["due_day"] == 12
    assert body["name"] == "Nubank Ultra"
    assert body["brand"] == "mastercard"


def test_patch_credit_card_rejects_a_duplicate_name(world):
    response = world.client.patch(world.card_url, json={"name": "Itaú Click"})

    assert response.status_code == 409


def test_patch_credit_card_validates_the_due_day(world):
    response = world.client.patch(world.card_url, json={"due_day": 40})

    assert response.status_code == 422


def test_patch_credit_card_can_archive(world):
    response = world.client.patch(world.card_url, json={"is_active": False})

    assert response.status_code == 200
    assert response.json()["is_active"] is False


def test_patch_account_updates_name_and_description(world):
    response = world.client.patch(
        world.account_url, json={"name": "Main checking", "description": "Salary"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Main checking"
    assert body["description"] == "Salary"
    assert "balance" in body


def test_patch_account_rejects_a_duplicate_name(world):
    response = world.client.patch(world.account_url, json={"name": "Savings"})

    assert response.status_code == 409


def test_patch_account_ignores_fields_that_are_not_editable(world):
    response = world.client.patch(world.account_url, json={"currency": "USD"})

    assert response.status_code == 200
    assert response.json()["currency"] == "BRL"
