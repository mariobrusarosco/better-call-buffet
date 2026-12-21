"""Bulk create only saves rows on the user's own accounts and cards."""

import pytest

from app.domains.credit_cards.models import CreditCard
from app.domains.transactions.models import Transaction
from app.domains.transactions.schemas import TransactionBulkIn, TransactionBulkRequest
from app.domains.transactions.service import TransactionService
from tests.domains.sample_world import close_session, make_world, open_session


@pytest.fixture
def db():
    connection, outer, session = open_session()
    try:
        yield session
    finally:
        close_session(connection, outer, session)


def card(db, world, **fields):
    row = CreditCard(
        user_id=world.user.id,
        account_id=world.account.id,
        broker_id=world.broker.id,
        name="Card",
        brand="visa",
        **fields,
    )
    db.add(row)
    db.flush()
    return row


def save(db, world, **fields):
    data = {
        "broker_id": world.broker.id,
        "is_paid": True,
        "date": "2026-11-10T00:00:00",
        "competence_month": "2026-11-01",
        "amount": 23.9,
        "description": "Padaria Central",
        "movement_type": "expense",
        **fields,
    }
    return TransactionService(db).create_transactions_bulk_with_validation(
        TransactionBulkRequest(transactions=[TransactionBulkIn(**data)]),
        world.user.id,
    )


def test_own_account_and_card_are_saved(db):
    me = make_world(db, "bulk-owner-me@example.test")
    mine = card(db, me)

    on_account = save(db, me, account_id=me.account.id)
    on_card = save(db, me, credit_card_id=mine.id)

    assert (on_account.total_successful, on_card.total_successful) == (1, 1)


@pytest.mark.parametrize("target", ["account", "card", "deleted card"])
def test_another_users_account_or_card_is_refused(db, target):
    me = make_world(db, "bulk-owner-me@example.test")
    other = make_world(db, "bulk-owner-other@example.test")
    if target == "account":
        fields = {"account_id": other.account.id}
        error = "ACCOUNT_NOT_FOUND"
    elif target == "card":
        fields = {"credit_card_id": card(db, other).id}
        error = "CREDIT_CARD_NOT_FOUND"
    else:
        fields = {"credit_card_id": card(db, me, is_deleted=True).id}
        error = "CREDIT_CARD_NOT_FOUND"

    response = save(db, me, **fields)

    assert response.total_failed == 1
    assert response.results[0].error_code == error
    assert db.query(Transaction).filter_by(user_id=me.user.id).count() == 0
