"""Suggestions and save-review, end to end on a fresh account with the starter set."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.ai.models.responses import (
    CategoryRecommendation,
    CategoryRecommendationResponse,
    RowReading,
    RowUnderstandingResponse,
)
from app.core.dependencies import get_current_user_id, get_deprecated_ai_client
from app.db.connection_and_session import get_db_session
from app.domains.categories.models import Category
from app.domains.classification.models import (
    CategoryTypeMapping,
    ClassificationEvent,
    RowKnowledge,
)
from app.domains.classification.service import ClassificationService
from app.domains.transactions.models import Transaction
from app.domains.vendors.models import Vendor, VendorAlias
from app.main import app
from tests.domains.sample_world import close_session, make_world, open_session

READINGS = {
    "uber do brasi": ("Uber", "ride_hailing"),
    "amazon lojax": ("Amazon", "marketplace"),
    "padaria central": ("Padaria Central", "bakery"),
}


# What the fake AI recommends, by a word in the row: (category, group, confidence)
RECOMMENDATIONS = {
    "amazonmktplc": ("shopping", None, "medium"),
    "lavanderia": ("Laundry", "Home", "high"),
    "lava rapido": ("laundry", "Home", "high"),
    "xpto": ("null", None, "low"),
    "acme": ("Salary", None, "high"),
    "palpite": ("Gifts", None, "low"),
    "lalamove": ("Delivery", "Home", "medium"),
}


class FakeAI:
    def __init__(self):
        self.recommended = []

    async def understand_rows(self, rows, type_list, model=None):
        return RowUnderstandingResponse(
            provider="fake",
            model="fake-1",
            success=True,
            readings=[
                RowReading(index=i, vendor_name=name, type_key=key)
                for i, row in enumerate(rows)
                for name, key in [READINGS.get(row, (None, None))]
            ],
        )

    async def recommend_categories(self, rows, categories, model=None):
        self.recommended.append((rows, categories))
        answers = []
        for i, row in enumerate(rows):
            for word, (name, group, confidence) in RECOMMENDATIONS.items():
                if word in row.lower():
                    answers.append(
                        CategoryRecommendation(
                            index=i,
                            category=name,
                            group=group,
                            confidence=confidence,
                            reason=f"Reads as {name}",
                        )
                    )
        return CategoryRecommendationResponse(
            provider="fake", model="fake-1", success=True, recommendations=answers
        )


@pytest.fixture
def api():
    connection, outer, db = open_session()
    # The cache is shared by every user: start from an empty one (rolled back)
    db.query(RowKnowledge).delete()
    world = make_world(db, "suggest-save@example.test")
    ClassificationService(db).create_starter_set(world.user.id)
    ai = FakeAI()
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


def suggest(api, *rows):
    body = {
        "import": {"kind": "statement"},
        "rows": [
            {"key": str(i), "description": d, "amount": 10.0, **extra}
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
        "type_key": suggestion["understanding"]["type_key"],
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


def test_a_fresh_account_gets_suggestions_from_the_starter_set(api):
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
    rides, fees = category(api, "Rides"), category(api, "Fees & interest")

    assert uber["vendor"] == {
        "id": None,
        "name": "Uber",
        "proposed_name": "Uber",
        "match": "new",
    }
    assert uber["category"]["id"] == str(rides.id)
    assert (uber["category"]["source"], uber["section"]) == (
        "type_mapping",
        "suggested",
    )
    assert uber["understanding"]["payment_method"] == "paypal"

    assert (iof["category"]["id"], iof["category"]["confidence"]) == (
        str(fees.id),
        "high",
    )
    assert iof["vendor"]["match"] is None

    assert (pix["section"], pix["category"]["id"]) == ("needs_you", None)
    assert bill["section"] == "not_spending"
    assert fund["section"] == "not_spending"

    # A marketplace is decided per row: the AI recommends one of the user's
    # categories, with its own confidence
    assert amazon["category"]["source"] == "ai"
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

    # The AI saw the whole row: direction, amount and the bank's text
    [(lines, _)] = api.ai.recommended
    assert (
        "money out | 10.00 | Amazonmktplc*Lojax | seller Lojax on Amazon"
        " | reads as Marketplace"
    ) in lines
    # Pix to a person too: the AI may see a hint the rules can't
    assert any("Joana Teste" in line for line in lines)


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
    assert api.db.query(Category).filter_by(name="Laundry").count() == 0


def test_money_in_is_recommended_too_and_guesses_wait_for_the_user(api):
    salary, guess = suggest(
        api,
        ("Transferencia recebida Acme Ltda", {"movement_type": "income"}),
        ("Palpite Qualquer", {}),
    )
    assert salary["category"]["id"] == str(category(api, "Salary").id)
    assert salary["section"] == "suggested"
    # A low-confidence new category waits in Needs you
    assert (guess["category"]["proposed_name"], guess["section"]) == (
        "Gifts",
        "needs_you",
    )


def test_a_confident_ai_overrules_the_person_guess(api):
    # No CNPJ in the text, so the rules read Lalamove as a person
    lalamove, joana = suggest(
        api,
        ("Transferência enviada pelo Pix Lalamove", {}),
        ("Transferência enviada pelo Pix Joana Teste - •••.123.456-••", {}),
    )
    assert lalamove["understanding"]["counterparty"] == "person"
    # The starter set has Delivery: the AI's pick is the user's own category
    assert (lalamove["category"]["id"], lalamove["section"]) == (
        str(category(api, "Delivery").id),
        "suggested",
    )
    assert joana["section"] == "needs_you"


def test_a_name_the_user_has_for_the_other_kind_is_not_proposed(api):
    # "Salary" is an income category: it can't go on an expense, and it can't be
    # proposed as a new one either (names are unique)
    [row] = suggest(api, ("Pagamento Acme", {}))
    assert (row["category"]["id"], row["category"]["proposed_name"]) == (None, None)


def test_a_fresh_account_with_no_categories_gets_new_ones(api):
    api.db.query(CategoryTypeMapping).filter_by(user_id=api.world.user.id).delete()
    api.db.query(Category).filter_by(user_id=api.world.user.id).delete()
    [row] = suggest(api, ("Lavanderia Bolha Azul", {}))
    assert row["category"]["proposed_name"] == "Laundry"
    assert row["section"] == "suggested"
    [(_, listed)] = api.ai.recommended
    assert listed == []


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
    saved = api.db.get(Transaction, body["results"][0]["transaction_id"])
    assert (saved.vendor_id, saved.category_id) == (vendor.id, rides.id)
    event = api.db.query(ClassificationEvent).filter_by(transaction_id=saved.id).one()
    assert (event.source, event.outcome) == ("type_mapping", "accepted")

    # Next import: the alias finds Uber, its usual category wins
    [again] = suggest(api, ("Dl*Uber do Brasil", {}))
    assert again["vendor"]["match"] == "alias"
    assert (again["category"]["source"], again["category"]["confidence"]) == (
        "vendor_rule",
        "high",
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


def test_teaching_a_type_maps_it(api):
    [bakery] = suggest(api, ("Padaria Central", {}))
    groceries = category(api, "Groceries")
    response = save(
        api, review_row(api, bakery, category_id=str(groceries.id), teach="type")
    )
    assert response.status_code == 200, response.text
    mapping = api.db.get(CategoryTypeMapping, (api.world.user.id, "bakery"))
    assert mapping.category_id == groceries.id
    event = api.db.query(ClassificationEvent).filter_by(user_id=api.world.user.id).one()
    assert event.outcome == "changed"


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
