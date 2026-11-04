from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session, get_engine
from app.domains.accounts.models import Account
from app.domains.brokers.models import Broker
from app.domains.credit_cards.models import CreditCard
from app.domains.invoices.schemas import InvoiceIn
from app.domains.invoices.service import InvoiceService
from app.domains.transactions.models import Transaction
from app.domains.transactions.schemas import TransactionBulkRequest
from app.domains.transactions.service import TransactionService
from app.domains.users.models import User
from app.main import app


@pytest.fixture
def world():
    connection = get_engine().connect()
    outer = connection.begin()
    db = Session(bind=connection)
    user = User(
        email=f"invoice-{uuid4()}@example.test",
        full_name="Invoice Test",
        hashed_password="test",
    )
    db.add(user)
    db.flush()
    broker = Broker(user_id=user.id, name="Nubank", colors=[])
    db.add(broker)
    db.flush()
    account = Account(
        user_id=user.id, broker_id=broker.id, name="Invoice account", type="savings"
    )
    db.add(account)
    db.flush()
    card = CreditCard(
        user_id=user.id,
        broker_id=broker.id,
        account_id=account.id,
        name="Invoice card",
        brand="mastercard",
    )
    db.add(card)
    db.flush()
    raw = dict(
        total_due="95.00",
        due_date="2026-11-06",
        period="2026-09-29 to 2026-10-30",
        min_payment="14.25",
        installment_options=[],
        transactions=[
            dict(
                date="2026-09-29",
                description="Purchase",
                amount="100.00",
                movement_type="expense",
                invoice_row=1,
            ),
            dict(
                date="2026-10-10",
                description="Refund",
                amount="5.00",
                movement_type="income",
                invoice_row=2,
            ),
        ],
        import_audit=dict(status="reconciled"),
    )
    source = InvoiceIn(credit_card_id=card.id, raw_invoice=raw, source_hash="a" * 64)
    invoice = InvoiceService(db).create_invoice(source, user.id)
    rows = [
        dict(
            credit_card_id=str(card.id),
            broker_id=str(broker.id),
            is_paid=False,
            invoice_id=str(invoice.id),
            invoice_row=index + 1,
            **{key: value for key, value in row.items() if key != "invoice_row"},
        )
        for index, row in enumerate(raw["transactions"])
    ]
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user_id] = lambda: user.id
    yield SimpleNamespace(
        db=db,
        user=user,
        card=card,
        account=account,
        invoice=invoice,
        rows=rows,
        source=source,
        client=TestClient(app),
    )
    app.dependency_overrides.clear()
    db.close()
    outer.rollback()
    connection.close()


def test_import_types_competence_and_retry_are_preserved(world):
    service = TransactionService(world.db)
    payload = TransactionBulkRequest(transactions=world.rows)
    assert (
        service.create_transactions_bulk_with_validation(
            payload, world.user.id
        ).total_successful
        == 2
    )
    retry = service.create_transactions_bulk_with_validation(payload, world.user.id)
    assert retry.total_successful == 2
    assert all(result.already_exists for result in retry.results)
    rows = (
        world.db.query(Transaction)
        .filter(Transaction.invoice_id == world.invoice.id)
        .all()
    )
    assert len(rows) == 2
    assert all(row.competence_month == date(2026, 11, 1) for row in rows)
    assert (
        next(row for row in rows if row.description == "Refund").movement_type
        == "income"
    )
    assert (
        InvoiceService(world.db).create_invoice(world.source, world.user.id).id
        == world.invoice.id
    )


def test_competence_filter_keeps_source_date_and_can_be_overridden(world):
    service = TransactionService(world.db)
    service.create_transactions_bulk_with_validation(
        TransactionBulkRequest(transactions=world.rows), world.user.id
    )
    url = f"/api/v1/credit_cards/{world.card.id}/transactions"
    params = dict(date_from="2026-11-01", date_to="2026-11-30", date_basis="competence")
    body = world.client.get(url, params=params).json()
    assert body["meta"]["total"] == 2
    purchase = next(row for row in body["data"] if row["movement_type"] == "expense")
    assert purchase["date"].startswith("2026-09-29")
    assert (
        world.client.get(url, params={**params, "date_basis": "transaction"}).json()[
            "meta"
        ]["total"]
        == 0
    )
    response = world.client.patch(
        f'/api/v1/transactions/{purchase["id"]}',
        json=dict(competence_month="2026-12-01"),
    )
    assert response.status_code == 200
    response = world.client.patch(
        f"/api/v1/credit_cards/{world.card.id}/invoices/{world.invoice.id}",
        json=dict(competence_month="2026-10-01"),
    )
    assert response.status_code == 200
    world.db.expire_all()
    assert world.db.get(Transaction, purchase["id"]).competence_month == date(
        2026, 12, 1
    )
    refund = (
        world.db.query(Transaction)
        .filter(
            Transaction.description == "Refund",
            Transaction.invoice_id == world.invoice.id,
        )
        .one()
    )
    assert refund.competence_month == date(2026, 10, 1)


def test_missing_movement_type_or_foreign_invoice_cannot_import(world):
    malformed = {
        key: value for key, value in world.rows[0].items() if key != "movement_type"
    }
    assert (
        world.client.post(
            "/api/v1/transactions/bulk", json=dict(transactions=[malformed])
        ).status_code
        == 422
    )
    request = TransactionBulkRequest(
        transactions=[{**world.rows[0], "invoice_id": str(uuid4())}]
    )
    result = TransactionService(world.db).create_transactions_bulk_with_validation(
        request, world.user.id
    )
    assert result.total_failed == 1
    assert result.results[0].error_code == "INVOICE_NOT_FOUND"


def test_card_spending_uses_selected_competence_and_nets_refunds(world):
    TransactionService(world.db).create_transactions_bulk_with_validation(
        TransactionBulkRequest(transactions=world.rows), world.user.id
    )
    body = world.client.get(
        "/api/v1/cashflow",
        params=dict(
            date_from="2026-11-01",
            date_to="2026-11-30",
            account_id=str(world.account.id),
            card_date_basis="competence",
        ),
    ).json()
    assert Decimal(body["card_spending"]) == Decimal("95.00")
    assert Decimal(body["total_expenses"]) == 0


def test_soft_deleted_source_can_be_reimported_without_duplicating_live_rows(world):
    service = TransactionService(world.db)
    request = TransactionBulkRequest(transactions=world.rows)
    service.create_transactions_bulk_with_validation(request, world.user.id)
    old = (
        world.db.query(Transaction)
        .filter(
            Transaction.invoice_id == world.invoice.id, Transaction.invoice_row == 1
        )
        .one()
    )
    old.is_deleted = True
    world.db.commit()
    result = service.create_transactions_bulk_with_validation(request, world.user.id)
    assert result.total_successful == 2
    assert sum(row.already_exists for row in result.results) == 1
    assert (
        world.db.query(Transaction)
        .filter(
            Transaction.invoice_id == world.invoice.id,
            Transaction.is_deleted.is_(False),
        )
        .count()
        == 2
    )


def test_failed_insert_does_not_report_pending_duplicate_as_success(world, monkeypatch):
    service = TransactionService(world.db)

    def fail(_):
        raise RuntimeError("Simulated insert failure")

    monkeypatch.setattr(service.repository, "bulk_create", fail)
    request = TransactionBulkRequest(transactions=[world.rows[0], world.rows[0]])
    result = service.create_transactions_bulk_with_validation(request, world.user.id)
    assert result.total_successful == 0
    assert result.total_failed == 2
    assert all(row.transaction_id is None for row in result.results)
