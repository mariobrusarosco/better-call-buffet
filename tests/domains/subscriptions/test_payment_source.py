"""A subscription's payment source (an account or a credit card), end to end
through the API, with the payloads the frontend's subscription form sends."""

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


def add_user_with_account_and_card(db_session, email):
    user = User(email=email, full_name="Subscriptions Test", hashed_password="x")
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
    return SimpleNamespace(user=user, account_id=str(account.id), card_id=str(card.id))


@pytest.fixture
def world(db_session):
    mine = add_user_with_account_and_card(db_session, "subscriptions-mine@x.test")
    other = add_user_with_account_and_card(db_session, "subscriptions-other@x.test")
    db_session.commit()

    def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user_id] = lambda: mine.user.id
    client = TestClient(app)

    def create(**source):
        return client.post(
            "/api/v1/subscriptions",
            json={
                "name": "Amazon Prime",
                "amount": 13.9,
                "billing_cycle": "monthly",
                "next_due_date": "2026-11-04",
                "next_competence_month": "2026-11-01",
                **source,
            },
        )

    def update(subscription_id, **changes):
        return client.patch(f"/api/v1/subscriptions/{subscription_id}", json=changes)

    yield SimpleNamespace(
        client=client,
        account_id=mine.account_id,
        card_id=mine.card_id,
        other_card_id=other.card_id,
        create=create,
        update=update,
    )
    app.dependency_overrides.clear()


def source_of(body):
    return body["account_id"], body["credit_card_id"]


def test_a_subscription_can_be_paid_with_a_credit_card(world):
    response = world.create(account_id=None, credit_card_id=world.card_id)

    assert response.status_code == 201, response.text
    assert source_of(response.json()) == (None, world.card_id)

    fetched = world.client.get(f"/api/v1/subscriptions/{response.json()['id']}")
    assert source_of(fetched.json()) == (None, world.card_id)


def test_switching_the_source_clears_the_other_one(world):
    subscription_id = world.create(account_id=world.account_id).json()["id"]

    # The form sends both fields, one of them null
    to_card = world.update(
        subscription_id, account_id=None, credit_card_id=world.card_id
    )
    assert source_of(to_card.json()) == (None, world.card_id)

    # Sending only one also replaces the source
    to_account = world.update(subscription_id, account_id=world.account_id)
    assert source_of(to_account.json()) == (world.account_id, None)


def test_other_changes_keep_the_source(world):
    subscription_id = world.create(credit_card_id=world.card_id).json()["id"]

    renamed = world.update(subscription_id, name="Prime Video")

    assert renamed.json()["name"] == "Prime Video"
    assert source_of(renamed.json()) == (None, world.card_id)


def test_a_subscription_without_a_source_still_works(world):
    response = world.create()

    assert response.status_code == 201, response.text
    assert source_of(response.json()) == (None, None)


def test_both_sources_are_rejected(world):
    response = world.create(account_id=world.account_id, credit_card_id=world.card_id)

    assert response.status_code == 400
    assert "not both" in response.json()["error"]["message"]


def test_another_users_card_is_rejected(world):
    response = world.create(credit_card_id=world.other_card_id)

    assert response.status_code == 400
    assert "Credit card" in response.json()["error"]["message"]
