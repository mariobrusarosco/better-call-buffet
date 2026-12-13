"""Statement rows link back to their statement, like invoice rows do: saving
a row twice keeps one transaction, and a reopened import knows what is left."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session
from app.domains.accounts.models import Account
from app.domains.statements.schemas import StatementIn
from app.domains.statements.service import StatementService
from app.domains.transactions.models import Transaction
from app.main import app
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
        {
            "date": "2026-10-05",
            "description": "Xpto Qwerty",
            "amount": "30.00",
            "movement_type": "expense",
        },
    ],
}


@pytest.fixture
def api():
    connection, outer, db = open_session()
    world = make_world(db, "import-rows@example.test")
    statement = StatementService(db).create_statement(
        StatementIn(
            account_id=world.account.id, raw_statement=RAW, source_hash="a" * 64
        ),
        world.user.id,
    )
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user_id] = lambda: world.user.id
    try:
        yield SimpleNamespace(
            client=TestClient(app), db=db, world=world, statement=statement
        )
    finally:
        app.dependency_overrides.clear()
        close_session(connection, outer, db)


def row(api, number, **overrides):
    data = {
        "account_id": str(api.world.account.id),
        "broker_id": str(api.world.broker.id),
        "is_paid": True,
        "date": "2026-10-02T00:00:00",
        "amount": 20.0,
        "description": "Padaria Central",
        "movement_type": "expense",
        "statement_id": str(api.statement.id),
        "statement_row": number,
    }
    data.update(overrides)
    return data


def bulk(api, *rows):
    response = api.client.post(
        "/api/v1/transactions/bulk", json={"transactions": list(rows)}
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


def saved(api):
    return (
        api.db.query(Transaction)
        .filter_by(statement_id=api.statement.id, is_deleted=False)
        .all()
    )


def test_a_row_saved_twice_is_one_transaction(api):
    first = bulk(api, row(api, 1))
    # Saved again later, and twice in the same request
    second = bulk(api, row(api, 1), row(api, 2), row(api, 2))

    assert first["results"][0]["already_exists"] is False
    assert [r["already_exists"] for r in second["results"]] == [True, False, True]
    assert (
        second["results"][0]["transaction_id"] == first["results"][0]["transaction_id"]
    )
    assert sorted(t.statement_row for t in saved(api)) == [1, 2]


@pytest.mark.parametrize(
    "overrides, error_code",
    [
        ({"statement_row": 3}, "INCOMPLETE_STATEMENT"),
        ({"account_id": "other"}, "STATEMENT_NOT_FOUND"),
    ],
)
def test_a_row_must_come_from_the_statement(api, overrides, error_code):
    if overrides.get("account_id") == "other":
        other = Account(
            user_id=api.world.user.id,
            name="Other",
            type="savings",
            broker_id=api.world.broker.id,
        )
        api.db.add(other)
        api.db.flush()
        overrides = {"account_id": str(other.id)}
    result = bulk(api, row(api, 1, **overrides))

    assert result["total_successful"] == 0
    assert error_code in str(result["results"][0])
    assert saved(api) == []


def test_statement_id_needs_its_row(api):
    data = row(api, 1)
    del data["statement_row"]
    response = api.client.post(
        "/api/v1/transactions/bulk", json={"transactions": [data]}
    )
    assert response.status_code == 422


def test_the_same_file_is_the_same_statement(api):
    again = StatementService(api.db).create_statement(
        StatementIn(
            account_id=api.world.account.id, raw_statement=RAW, source_hash="a" * 64
        ),
        api.world.user.id,
    )
    # Another file of the same period would be the same statement too: see
    # tests/domains/statements/test_same_statement.py
    other_file = StatementService(api.db).create_statement(
        StatementIn(
            account_id=api.world.account.id,
            raw_statement={**RAW, "period": "2026-11-01 - 2026-11-30"},
            source_hash="b" * 64,
        ),
        api.world.user.id,
    )
    assert again.id == api.statement.id
    assert again.already_uploaded
    assert other_file.id != api.statement.id
    assert not other_file.already_uploaded


def test_a_reopened_import_knows_what_is_left(api):
    bulk(api, row(api, 2))
    path = f"/api/v1/classification/imports/statement/{api.statement.id}/saved-rows"
    assert api.client.get(path).json() == {"rows": [2]}

    listed = api.client.get(
        f"/api/v1/accounts/{api.world.account.id}/statements"
    ).json()["data"]
    assert [(s["id"], s["saved_row_count"]) for s in listed] == [
        (str(api.statement.id), 1)
    ]
