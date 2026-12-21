"""A bulk import keeps the vendor picked for each row, and only the user's own."""

import pytest

from app.domains.transactions.models import Transaction
from app.domains.transactions.schemas import TransactionBulkIn, TransactionBulkRequest
from app.domains.transactions.service import TransactionService
from app.domains.users.models import User
from app.domains.vendors.models import Vendor
from tests.domains.sample_world import close_session, make_world, open_session


@pytest.fixture
def db():
    connection, outer, session = open_session()
    try:
        yield session
    finally:
        close_session(connection, outer, session)


def row(world, **fields):
    return TransactionBulkIn(
        account_id=world.account.id,
        broker_id=world.broker.id,
        is_paid=True,
        date="2026-11-10T00:00:00",
        competence_month="2026-11-01",
        amount=23.9,
        description="Paypal *Uber",
        movement_type="expense",
        **fields,
    )


def test_bulk_create_saves_the_vendor(db):
    world = make_world(db, "bulk-vendor@example.test")
    vendor = Vendor(user_id=world.user.id, name="Uber")
    db.add(vendor)
    db.flush()

    response = TransactionService(db).create_transactions_bulk_with_validation(
        TransactionBulkRequest(transactions=[row(world, vendor_id=vendor.id)]),
        world.user.id,
    )

    assert response.total_successful == 1
    saved = db.get(Transaction, response.results[0].transaction_id)
    assert saved.vendor_id == vendor.id


def test_bulk_create_refuses_another_users_vendor(db):
    world = make_world(db, "bulk-vendor-owner@example.test")
    other = User(email="bulk-vendor-other@example.test", hashed_password="not-used")
    db.add(other)
    db.flush()
    vendor = Vendor(user_id=other.id, name="Uber")
    db.add(vendor)
    db.flush()

    response = TransactionService(db).create_transactions_bulk_with_validation(
        TransactionBulkRequest(transactions=[row(world, vendor_id=vendor.id)]),
        world.user.id,
    )

    assert response.total_failed == 1
    assert response.results[0].error_code == "VENDOR_NOT_FOUND"
