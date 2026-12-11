"""Uploading an invoice PDF through the API, with the generic parser."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user_id, get_deprecated_ai_client
from app.db.connection_and_session import get_db_session, get_engine
from app.domains.accounts.models import Account
from app.domains.brokers.models import Broker
from app.domains.categories.models import Category
from app.domains.credit_cards.models import CreditCard
from app.domains.invoices.parsing import ExtractedDocument
from app.domains.users.models import User
from app.main import app
from tests.domains.invoices import invoice_layouts as layouts


@pytest.fixture
def upload(monkeypatch):
    connection = get_engine().connect()
    outer = connection.begin()
    db = Session(bind=connection)
    user = User(
        email=f"upload-{uuid4()}@example.test",
        full_name="Upload Test",
        hashed_password="test",
    )
    db.add(user)
    db.flush()
    broker = Broker(user_id=user.id, name="Any bank", colors=[])
    db.add(broker)
    db.flush()
    account = Account(
        user_id=user.id, broker_id=broker.id, name="Checking", type="savings"
    )
    db.add(account)
    db.flush()
    card = CreditCard(
        user_id=user.id,
        broker_id=broker.id,
        account_id=account.id,
        name="Card",
        brand="visa",
    )
    db.add(card)
    db.add(
        Category(user_id=user.id, name="Food", normalized_name="food", kind="expense")
    )
    db.flush()

    pages = {"value": layouts.TWO_COLUMN_STYLE}
    monkeypatch.setattr(
        "app.domains.invoices.service.extract_pdf",
        lambda content: ExtractedDocument(list(pages["value"])),
    )
    ai = SimpleNamespace(parse_credit_card_invoice=AsyncMock())
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user_id] = lambda: user.id
    app.dependency_overrides[get_deprecated_ai_client] = lambda: ai
    yield SimpleNamespace(client=TestClient(app), card=card, ai=ai, pages=pages)
    app.dependency_overrides.clear()
    db.close()
    outer.rollback()
    connection.close()


def post(upload, language="auto", content=b"%PDF-1.4"):
    return upload.client.post(
        f"/api/v1/credit_cards/{upload.card.id}/invoices/parse-pdf",
        params={"language": language},
        files={"file": ("invoice.pdf", content, "application/pdf")},
    )


def test_upload_parses_any_layout_without_ai(upload):
    response = post(upload)
    assert response.status_code == 201, response.text
    upload.ai.parse_credit_card_invoice.assert_not_called()
    body = response.json()
    raw = body["raw_invoice"]
    assert body["total_amount"] == 996.48
    assert raw["import_audit"]["method"] == "rules"
    assert raw["import_audit"]["status"] == "reconciled"
    assert len(raw["transactions"]) == 12
    assert raw["payments"][0]["kind"] == "payment"
    food = next(r for r in raw["transactions"] if r["description"].startswith("IFOOD"))
    # The user's English category is suggested for a Portuguese invoice.
    assert (food["category"], food["category_source"]) == ("Food", "user_tag")


def test_upload_rejects_unknown_languages(upload):
    assert post(upload, language="xx").status_code == 422


def test_unreadable_invoice_returns_422_with_the_reason(upload):
    upload.pages["value"] = layouts.AMOUNTS_BELOW_STYLE
    upload.ai.parse_credit_card_invoice.return_value = SimpleNamespace(
        success=False, error="provider down", invoice=None
    )
    response = post(upload, language="pt")
    assert response.status_code == 422
    assert "provider down" in response.text


def test_uploading_the_same_pdf_again_returns_its_invoice(upload):
    # A second invoice for the same file would let its rows be imported twice:
    # rows only match by (invoice_id, invoice_row).
    first = post(upload)
    again = post(upload)
    other_file = post(upload, content=b"%PDF-1.4 another statement")

    assert first.status_code == again.status_code == 201, again.text
    assert again.json()["id"] == first.json()["id"]
    assert other_file.json()["id"] != first.json()["id"]
