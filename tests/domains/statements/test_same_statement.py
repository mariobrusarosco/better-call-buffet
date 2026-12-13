"""One statement per account and period: uploading the same period again, from
the same file or another one, returns the statement already there."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.domains.accounts.models import Account
from app.domains.statements.schemas import StatementIn
from app.domains.statements.service import StatementService, period_bounds
from tests.domains.sample_world import close_session, make_world, open_session

RAW = {
    "period": "2026-10-01 - 2026-10-31",
    "opening_balance": "100.00",
    "closing_balance": "50.00",
    "transactions": [
        {
            "date": "2026-10-02",
            "description": "Padaria Central",
            "amount": "20.00",
            "movement_type": "expense",
        },
    ],
}


@pytest.fixture
def world():
    connection, outer, db = open_session()
    world = make_world(db, "same-statement@example.test")
    try:
        yield SimpleNamespace(db=db, user=world.user, account=world.account)
    finally:
        close_session(connection, outer, db)


def upload(world, source_hash, account_id=None, **raw):
    return StatementService(world.db).create_statement(
        StatementIn(
            account_id=account_id or world.account.id,
            raw_statement={**RAW, **raw},
            source_hash=source_hash,
        ),
        world.user.id,
    )


@pytest.mark.parametrize(
    "period",
    ["2026-10-01 - 2026-10-31", "01/10/2026 - 31/10/2026"],
)
def test_a_period_is_read_in_either_format(period):
    assert period_bounds(period) == (datetime(2026, 10, 1), datetime(2026, 10, 31))


def test_an_unreadable_period_has_no_bounds():
    assert period_bounds("October 2026") is None


def test_the_period_is_stored(world):
    statement = upload(world, "a" * 64)
    assert statement.period_start == datetime(2026, 10, 1)
    assert statement.period_end == datetime(2026, 10, 31)
    assert not statement.already_uploaded


def test_another_file_of_the_same_period_is_the_same_statement(world):
    first = upload(world, "a" * 64)
    again = upload(world, "b" * 64)
    assert again.id == first.id
    assert again.already_uploaded


def test_another_period_is_another_statement(world):
    first = upload(world, "a" * 64)
    november = upload(world, "b" * 64, period="2026-11-01 - 2026-11-30")
    assert november.id != first.id
    assert not november.already_uploaded


def test_a_period_that_only_overlaps_is_another_statement(world):
    first = upload(world, "a" * 64)
    half = upload(world, "b" * 64, period="2026-10-01 - 2026-10-15")
    assert half.id != first.id


def test_a_deleted_statement_does_not_hold_its_period(world):
    first = upload(world, "a" * 64)
    StatementService(world.db).delete_statement(first.id, world.user.id)
    again = upload(world, "b" * 64)
    assert again.id != first.id
    assert not again.already_uploaded


def test_another_account_has_its_own_periods(world):
    first = upload(world, "a" * 64)
    savings = Account(
        user_id=world.user.id,
        broker_id=world.account.broker_id,
        name="Savings",
        type="cash",
    )
    world.db.add(savings)
    world.db.flush()
    theirs = upload(world, "b" * 64, account_id=savings.id)
    assert theirs.id != first.id
