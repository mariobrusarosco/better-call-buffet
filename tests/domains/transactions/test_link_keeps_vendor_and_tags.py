"""Linking a transaction to an installment or a subscription, end to end. The
link only marks the transaction as that payment: the transaction keeps its own
vendor and tags, whatever the plan or subscription has."""

from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.db.model_registration  # noqa: F401 - register every relationship
from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session, get_engine
from app.domains.accounts.models import Account
from app.domains.brokers.models import Broker
from app.domains.installments.models import Installment, InstallmentPlan
from app.domains.subscriptions.models import BillingCycle, Subscription
from app.domains.tags.models import Tag
from app.domains.users.models import User
from app.domains.vendors.models import Vendor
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
        email="link-keeps-vendor-and-tags@example.test",
        full_name="Link Test",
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

    def add_tag(name):
        tag = Tag(user_id=user.id, name=name, normalized_name=name.lower())
        db_session.add(tag)
        return tag

    transaction_tag = add_tag("Mine")
    template_tag = add_tag("Template")
    transaction_vendor = Vendor(user_id=user.id, name="Clinic")
    template_vendor = Vendor(user_id=user.id, name="Streaming")
    db_session.add_all([transaction_vendor, template_vendor])
    db_session.flush()

    plan = InstallmentPlan(
        user_id=user.id,
        name="Dental Treatment",
        total_amount=18000,
        installment_count=10,
        start_date=date(2026, 8, 1),
        vendor_id=template_vendor.id,
        tags=[template_tag],
    )
    db_session.add(plan)
    db_session.flush()
    installment = Installment(
        plan_id=plan.id, number=1, amount=1800, due_date=date(2026, 8, 1)
    )
    subscription = Subscription(
        user_id=user.id,
        name="Streaming",
        amount=39.9,
        billing_cycle=BillingCycle.monthly,
        next_due_date=date(2026, 8, 1),
        account_id=account.id,
        vendor_id=template_vendor.id,
        tags=[template_tag],
    )
    db_session.add_all([installment, subscription])
    db_session.commit()

    def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user_id] = lambda: user.id
    client = TestClient(app)

    def add_expense(**fields):
        response = client.post(
            "/api/v1/transactions",
            json={
                "account_id": str(account.id),
                "broker_id": str(broker.id),
                "is_paid": False,
                "date": "2026-08-01T12:00:00",
                "amount": 1800,
                "description": "Payment",
                "movement_type": "expense",
                **fields,
            },
        )
        assert response.status_code == 200, response.text
        return response.json()["id"]

    def link(path, transaction_id):
        response = client.post(path, json={"transaction_id": transaction_id})
        assert response.status_code == 200, response.text
        response = client.get(f"/api/v1/transactions/{transaction_id}")
        assert response.status_code == 200, response.text
        return response.json()

    yield SimpleNamespace(
        add_expense=add_expense,
        link=link,
        installment_path=f"/api/v1/installments/{installment.id}/link-transaction",
        subscription_path=f"/api/v1/subscriptions/{subscription.id}/link-payment",
        transaction_tag_id=str(transaction_tag.id),
        transaction_vendor_id=str(transaction_vendor.id),
    )
    app.dependency_overrides.clear()


def vendor_and_tags_of(body):
    vendor_id = body["vendor"]["id"] if body["vendor"] else None
    return vendor_id, [tag["id"] for tag in body["tags"]]


@pytest.mark.parametrize("path_name", ["installment_path", "subscription_path"])
def test_link_keeps_the_transactions_vendor_and_tags(world, path_name):
    transaction_id = world.add_expense(
        vendor_id=world.transaction_vendor_id,
        tag_ids=[world.transaction_tag_id],
    )

    linked = world.link(getattr(world, path_name), transaction_id)

    assert linked["is_paid"] is True
    assert vendor_and_tags_of(linked) == (
        world.transaction_vendor_id,
        [world.transaction_tag_id],
    )


@pytest.mark.parametrize("path_name", ["installment_path", "subscription_path"])
def test_link_leaves_an_untagged_transaction_untagged(world, path_name):
    transaction_id = world.add_expense()

    linked = world.link(getattr(world, path_name), transaction_id)

    assert vendor_and_tags_of(linked) == (None, [])
