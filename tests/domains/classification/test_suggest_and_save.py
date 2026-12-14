"""Suggestions and save-review, end to end on a fresh account with the starter set.

The AI is a fake that answers by words in the row; its embeddings are real
vectors, so the search for similar saved rows runs on pgvector.
"""

from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.dependencies import get_current_user_id, get_deprecated_ai_client
from app.db.connection_and_session import get_db_session
from app.domains.categories.models import Category
from app.domains.classification.models import (
    ClassificationEvent,
    TransactionEmbedding,
)
from app.domains.classification.service import ClassificationService
from app.domains.credit_cards.models import CreditCard
from app.domains.transactions.models import Transaction
from app.domains.vendors.models import Vendor, VendorAlias
from app.main import app
from tests.domains.classification.fake_ai import FakeAI, answer
from tests.domains.sample_world import close_session, make_world, open_session

ANSWERS = {
    "uber": answer("Rides", vendor="Uber"),
    "amazonmktplc": answer("shopping", "medium", vendor="Amazon"),
    "iof": answer("Fees & interest", vendor="Cloudflare"),
    "lavanderia": answer("Laundry", group="Home", vendor="Bolha Azul"),
    "lava rapido": answer("laundry", group="Home"),
    "xpto": answer("null", "low"),
    "acme": answer("Salary"),
    "palpite": answer("Gifts", "low"),
    "lalamove": answer("Delivery", "medium", vendor="Lalamove"),
    "banco pagador": answer(None, nature="moves_money", reason="Pays a card bill"),
    "talvez fatura": answer(None, "low", nature="moves_money"),
    "parcela": answer("Electronics", vendor="Amazon"),
}


@pytest.fixture
def api(monkeypatch):
    # Similar rows are looked up whatever the environment's provider
    monkeypatch.setattr(
        Settings, "classification_embedding_model", property(lambda _: "fake-embed")
    )
    connection, outer, db = open_session()
    world = make_world(db, "suggest-save@example.test")
    ClassificationService(db).create_starter_set(world.user.id)
    ai = FakeAI(ANSWERS)
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user_id] = lambda: world.user.id
    app.dependency_overrides[get_deprecated_ai_client] = lambda: ai
    try:
        yield SimpleNamespace(client=TestClient(app), db=db, world=world, ai=ai)
    finally:
        app.dependency_overrides.clear()
        close_session(connection, outer, db)


def category(api, name):
    return api.db.query(Category).filter_by(user_id=api.world.user.id, name=name).one()


def saved(api, description, amount, category_name=None, world=None, **fields):
    world = world or api.world
    transaction = world.add(
        amount,
        description=description,
        category_id=category(api, category_name).id if category_name else None,
        **fields,
    )
    return transaction


def suggest(api, *rows, amount=10.0):
    body = {
        "import": {"kind": "statement"},
        "rows": [
            {"key": str(i), "description": d, "amount": amount, **extra}
            for i, (d, extra) in enumerate(rows)
        ],
    }
    response = api.client.post("/api/v1/classification/suggestions", json=body)
    assert response.status_code == 200, response.text
    return response.json()["rows"]


def review_row(api, suggestion, **overrides):
    row = {
        "key": suggestion["key"],
        "account_id": str(api.world.account.id),
        "broker_id": str(api.world.broker.id),
        "is_paid": True,
        "date": "2026-11-10T00:00:00",
        "amount": 10.0,
        "description": "row",
        "movement_type": "expense",
        "category_id": suggestion["category"]["id"],
        "suggestion": {
            "category_id": suggestion["category"]["id"],
            "source": suggestion["category"]["source"],
            "confidence": suggestion["category"]["confidence"],
        },
        "clean_text": suggestion["understanding"]["clean_text"],
    }
    vendor = suggestion["vendor"]
    if vendor["id"]:
        row["vendor"] = {"id": vendor["id"]}
    elif vendor["proposed_name"]:
        row["vendor"] = {"new_name": vendor["proposed_name"]}
    row.update(overrides)
    return row


def save(api, *rows, autopilot=()):
    body = {
        "import": {"kind": "statement"},
        "rows": list(rows),
        "autopilot_vendor_ids": list(autopilot),
    }
    return api.client.post("/api/v1/classification/save-review", json=body)


def test_the_ai_classifies_every_row_of_the_import_in_one_call(api):
    uber, iof, pix, bill, amazon, unknown, fund = suggest(
        api,
        ("Paypal *Uber do Brasi", {}),
        ('IOF de "Cloudflare"', {}),
        ("Transferência enviada pelo Pix Joana Teste - •••.123.456-••", {}),
        ("Pagamento de fatura", {"kind": "payment"}),
        ("Amazonmktplc*Lojax", {}),
        ("Xpto Qwerty", {}),
        ("Aplicacao Fundo Xpto", {"movement_type": "investment"}),
    )
    assert len(api.ai.calls) == 1

    assert uber["vendor"] == {
        "id": None,
        "name": "Uber",
        "proposed_name": "Uber",
        "match": "new",
    }
    assert uber["category"]["id"] == str(category(api, "Rides").id)
    assert (uber["category"]["source"], uber["section"]) == ("ai", "suggested")
    assert uber["understanding"]["payment_method"] == "paypal"
    assert uber["understanding"]["nature"] == "spending"

    assert iof["category"]["id"] == str(category(api, "Fees & interest").id)
    # A fee is the bank's, not the business it names
    assert iof["vendor"]["match"] is None

    # The AI had nothing for the Pix: the user decides
    assert (pix["section"], pix["category"]["id"]) == ("needs_you", None)

    # Payments and investments take no category, and aren't asked about
    assert bill["section"] == fund["section"] == "not_spending"
    descriptions = [row["description"] for row in api.ai.sent]
    assert "Pagamento de fatura" not in descriptions
    assert "Aplicacao Fundo Xpto" not in descriptions

    # A name the user has, whatever its case, is the user's category
    assert amazon["category"]["id"] == str(category(api, "Shopping").id)
    assert (amazon["category"]["confidence"], amazon["section"]) == (
        "medium",
        "suggested",
    )
    # The AI answered "null": no category
    assert (unknown["category"]["id"], unknown["category"]["proposed_name"]) == (
        None,
        None,
    )
    assert unknown["section"] == "needs_you"

    # The AI sees the whole row
    [sent_amazon] = [r for r in api.ai.sent if r["description"] == "Amazonmktplc*Lojax"]
    assert sent_amazon == {
        "direction": "out",
        "amount": "10.00",
        "description": "Amazonmktplc*Lojax",
        "similar_saved": [],
    }


def test_the_ai_sees_the_users_most_similar_saved_rows(api):
    saved(
        api,
        "Amazon - Parcela 7/10",
        "546.33",
        "Electronics",
        day=datetime(2026, 10, 3).date(),
    )
    saved(api, "Padaria Central", "12.00", "Groceries")
    saved(api, "Free Visa", "3000.00", ignored=True)
    other = make_world(api.db, "suggest-save-other@example.test")
    other.add("546.33", description="Amazon - Parcela 6/10")

    [row] = suggest(api, ("Amazon - Parcela 8/10", {}), amount=546.33)

    [sent] = api.ai.sent
    nearest = sent["similar_saved"][0]
    assert nearest == {
        "description": "Amazon - Parcela 7/10",
        "amount": "546.33",
        "direction": "out",
        "category": "Electronics",
        "month": "2026-10",
    }
    assert sent["installment"] == "8/10"
    # Rows left without a category and ignored ones are shown as they are
    assert {
        "description": "Free Visa",
        "amount": "3000.00",
        "direction": "out",
        "category": None,
        "ignored": True,
        "month": "2026-11",
    } in sent["similar_saved"]
    # Never another user's rows
    assert all("6/10" not in s["description"] for s in sent["similar_saved"])
    assert row["category"]["id"] == str(category(api, "Electronics").id)


def test_saved_rows_are_embedded_once_and_again_when_edited(api):
    transaction = saved(api, "Padaria Central", "12.00", "Groceries")
    suggest(api, ("Padaria Nova", {}))
    assert api.ai.embedded == [["Padaria Central"], ["Padaria Nova"]]

    suggest(api, ("Padaria Nova", {}))
    assert api.ai.embedded[2:] == [["Padaria Nova"]]

    transaction.description = "Padaria Central Ltda"
    api.db.flush()
    suggest(api, ("Padaria Nova", {}))
    assert api.ai.embedded[3:] == [["Padaria Central Ltda"], ["Padaria Nova"]]
    stored = api.db.get(TransactionEmbedding, transaction.id)
    assert stored.text == "Padaria Central Ltda"


def test_the_ai_proposes_new_categories_once_for_the_user_to_approve(api):
    laundry, car_wash, again = suggest(
        api,
        ("Lavanderia Bolha Azul", {}),
        ("Lava Rapido Brilho", {}),
        ("Lavanderia Bolha Azul", {}),
    )
    for row in (laundry, car_wash, again):
        assert row["category"] == {
            "id": None,
            "source": "ai",
            "confidence": "high",
            "reason": row["category"]["reason"],
            # One spelling for every row, so the user approves it once
            "proposed_name": "Laundry",
            "proposed_kind": "expense",
            "proposed_group": "Home",
        }
        assert row["section"] == "suggested"
    # Nothing is created until the user approves it
    assert (
        api.db.query(Category)
        .filter_by(user_id=api.world.user.id, name="Laundry")
        .count()
        == 0
    )


def test_money_in_is_classified_too_and_guesses_wait_for_the_user(api):
    salary, guess = suggest(
        api,
        ("Transferencia recebida Acme Ltda", {"movement_type": "income"}),
        ("Palpite Qualquer", {}),
    )
    assert salary["category"]["id"] == str(category(api, "Salary").id)
    assert salary["section"] == "suggested"
    assert (guess["category"]["proposed_name"], guess["section"]) == (
        "Gifts",
        "needs_you",
    )


def test_the_ais_vendor_wins_over_the_person_guess(api):
    # No CNPJ in the text, so the bank text reads as a person
    [lalamove] = suggest(api, ("Transferência enviada pelo Pix Lalamove", {}))
    assert lalamove["understanding"]["counterparty"] == "person"
    assert lalamove["vendor"]["proposed_name"] == "Lalamove"
    assert (lalamove["category"]["id"], lalamove["section"]) == (
        str(category(api, "Delivery").id),
        "suggested",
    )


def test_the_ai_sends_a_card_bill_it_recognizes_to_not_spending(api):
    api.db.add(
        CreditCard(
            user_id=api.world.user.id,
            account_id=api.world.account.id,
            broker_id=api.world.broker.id,
            name="Click",
            brand="visa",
            last_four_digits="1234",
        )
    )
    api.db.flush()
    bill, maybe = suggest(
        api,
        ("Pagamento de boleto efetuado BANCO PAGADOR", {}),
        ("Pagamento de boleto efetuado TALVEZ FATURA", {}),
    )
    assert (bill["section"], bill["category"]["id"]) == ("not_spending", None)
    assert bill["understanding"]["nature"] == "moves_money"
    # A guess isn't enough: the user decides
    assert maybe["section"] == "needs_you"
    # The AI knows the user's cards, never their numbers
    [(_, context)] = api.ai.calls
    assert "- Click (visa, Test Broker)" in context
    assert "1234" not in context


def test_the_ai_knows_the_users_categories_and_vendors(api):
    rides = category(api, "Rides")
    api.db.add(Vendor(user_id=api.world.user.id, name="99", usual_category_id=rides.id))
    api.db.flush()
    suggest(api, ("Xpto", {}))
    [(_, context)] = api.ai.calls
    assert "- Rides (expense, in Transport)" in context
    assert "- 99 (usually Rides)" in context


def test_a_name_the_user_has_for_the_other_kind_is_not_proposed(api):
    # "Salary" is an income category: it can't go on an expense, and it can't be
    # proposed as a new one either (names are unique)
    [row] = suggest(api, ("Pagamento Acme", {}))
    assert (row["category"]["id"], row["category"]["proposed_name"]) == (None, None)


def test_a_fresh_account_with_no_categories_gets_new_ones(api):
    api.db.query(Category).filter_by(user_id=api.world.user.id).delete()
    [row] = suggest(api, ("Lavanderia Bolha Azul", {}))
    assert row["category"]["proposed_name"] == "Laundry"
    assert row["section"] == "suggested"
    [(_, context)] = api.ai.calls
    assert "The user's categories:\n- none yet" in context


def test_with_the_ai_down_rows_wait_for_the_user_and_rules_still_apply(api):
    rides = category(api, "Rides")
    uber = Vendor(user_id=api.world.user.id, name="Uber", usual_category_id=rides.id)
    api.db.add(uber)
    api.db.flush()
    api.db.add(VendorAlias(user_id=api.world.user.id, vendor_id=uber.id, alias="uber"))
    api.db.flush()
    api.ai.fail = True

    known, unknown = suggest(api, ("Uber Trip", {}), ("Lavanderia Bolha", {}))
    assert (known["category"]["id"], known["category"]["source"]) == (
        str(rides.id),
        "vendor_rule",
    )
    assert (unknown["section"], unknown["category"]["id"]) == ("needs_you", None)


def test_saving_teaches_the_vendor_and_its_bank_text(api):
    [uber] = suggest(api, ("Paypal *Uber do Brasi", {}))
    response = save(api, review_row(api, uber, teach="vendor"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_successful"] == 1
    [created] = body["created_vendors"]
    assert created["name"] == "Uber"

    vendor = api.db.get(Vendor, created["id"])
    rides = category(api, "Rides")
    assert vendor.usual_category_id == rides.id
    assert [
        a.alias for a in api.db.query(VendorAlias).filter_by(vendor_id=vendor.id)
    ] == ["uber do brasi"]
    saved_row = api.db.get(Transaction, body["results"][0]["transaction_id"])
    assert (saved_row.vendor_id, saved_row.category_id) == (vendor.id, rides.id)
    event = (
        api.db.query(ClassificationEvent).filter_by(transaction_id=saved_row.id).one()
    )
    assert (event.source, event.outcome) == ("ai", "accepted")

    # Next import: the alias finds Uber, its usual category wins without the AI
    calls = len(api.ai.calls)
    [again] = suggest(api, ("Dl*Uber do Brasil", {}))
    assert again["vendor"]["match"] == "alias"
    assert (again["category"]["source"], again["category"]["confidence"]) == (
        "vendor_rule",
        "high",
    )
    assert len(api.ai.calls) == calls


def test_a_vendor_the_ai_names_brings_its_usual_category(api):
    groceries = category(api, "Groceries")
    api.db.add(
        Vendor(user_id=api.world.user.id, name="Uber", usual_category_id=groceries.id)
    )
    api.db.flush()
    [row] = suggest(api, ("Uber Eats Pedido", {}))
    assert row["vendor"]["match"] == "name"
    assert (row["category"]["id"], row["category"]["source"]) == (
        str(groceries.id),
        "vendor_rule",
    )


def test_autopilot_is_offered_after_three_kept_suggestions(api):
    [uber] = suggest(api, ("Paypal *Uber do Brasi", {}))
    save(api, review_row(api, uber, teach="vendor"))
    [uber] = suggest(api, ("Paypal *Uber do Brasi", {}))
    assert uber["offer_autopilot"] is False

    response = save(api, *[review_row(api, uber, key=str(i)) for i in range(3)])
    assert response.json()["total_successful"] == 3
    [uber] = suggest(api, ("Paypal *Uber do Brasi", {}))
    assert uber["offer_autopilot"] is True

    save(api, review_row(api, uber), autopilot=[uber["vendor"]["id"]])
    [uber] = suggest(api, ("Paypal *Uber do Brasi", {}))
    assert (uber["section"], uber["offer_autopilot"]) == ("auto_filled", False)


def test_there_is_no_type_to_teach(api):
    [row] = suggest(api, ("Padaria Central", {}))
    groceries = category(api, "Groceries")
    response = save(
        api, review_row(api, row, category_id=str(groceries.id), teach="type")
    )
    assert response.status_code == 422


def test_when_no_row_is_saved_nothing_is_kept(api):
    [uber] = suggest(api, ("Paypal *Uber do Brasi", {}))
    # An income category on an expense: the row is refused
    salary = category(api, "Salary")
    response = save(
        api, review_row(api, uber, category_id=str(salary.id), teach="once")
    )
    assert response.status_code == 200, response.text
    assert response.json()["total_successful"] == 0
    assert response.json()["created_vendors"] == []
    assert api.db.query(Vendor).filter_by(user_id=api.world.user.id).count() == 0
    assert api.db.query(VendorAlias).filter_by(user_id=api.world.user.id).count() == 0
