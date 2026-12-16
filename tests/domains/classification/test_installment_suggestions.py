"""Import rows that pay an installment: the AI finds them, code checks them,
and the link is made only when the user saves the row with it."""

from datetime import date

from app.domains.categories.models import Category
from app.domains.credit_cards.models import CreditCard
from app.domains.installments.models import Installment, InstallmentStatus
from app.domains.installments.schemas import InstallmentPlanCreate
from app.domains.installments.service import InstallmentService
from app.domains.invoices.schemas import InvoiceIn
from app.domains.invoices.service import InvoiceService
from app.domains.transactions.models import Transaction
from tests.domains.classification.fake_ai import installment
from tests.domains.classification.test_suggest_and_save import review_row, save, suggest

NIKE = "Fisia Nike Ecommer - Parcela 3/8"
KARSTEN = "Karsten - Parcela 4/10"


def nike_plan(api, linked=(), marked=()):
    """Nike - Shoe, 8 x 125.06 from Oct 24, 2026. `linked` are paid by a
    transaction; `marked` are only marked paid, with no payment."""
    clothes = Category(
        user_id=api.world.user.id,
        name="Shoes plan",
        normalized_name="shoes plan",
        kind="expense",
    )
    api.db.add(clothes)
    api.db.flush()
    plan = InstallmentService(api.db).create_plan(
        InstallmentPlanCreate(
            name="Nike - Shoe",
            total_amount=1000.48,
            installment_count=8,
            start_date=date(2026, 10, 24),
            first_competence_month=date(2026, 10, 1),
            category_id=clothes.id,
        ),
        api.world.user.id,
    )
    for i in plan.installments:
        if i.number in linked:
            api.world.add(125.06, description=f"Nike {i.number}/8", installment_id=i.id)
        if i.number in linked or i.number in marked:
            i.status = InstallmentStatus.linked
    api.db.flush()
    api.db.expire_all()
    return plan


def installment_of(plan, number):
    return next(i for i in plan.installments if i.number == number)


def test_a_row_paying_a_pending_installment_suggests_linking_it(api):
    plan = nike_plan(api, linked=(1, 2))
    api.ai.installments = {"nike": installment(3, 8, plan=1)}

    [nike, uber] = suggest(
        api, (NIKE, {"date": "2026-12-02"}), ("Paypal *Uber do Brasi", {})
    )

    assert nike["installment"] == {
        "kind": "link",
        "number": 3,
        "count": 8,
        "reason": "Reads as an installment",
        "plan_id": str(plan.id),
        "plan_name": "Nike - Shoe",
        "installment_id": str(installment_of(plan, 3).id),
        "name": None,
        "amount": None,
        "start_date": None,
        "first_competence_month": None,
        "credit_card_id": None,
    }
    assert uber["installment"] is None
    # The AI saw every row, and the plan with its open installments only
    [(rows, context)] = api.ai.installment_calls
    assert [row["description"] for row in rows] == [NIKE, "Paypal *Uber do Brasi"]
    assert rows[0]["date"] == "2026-12-02"
    assert "1. Nike - Shoe (8 x 125.06; bought 2026-10-24). Open: #3 due" in context
    assert "#2 due" not in context


def test_an_installment_marked_paid_with_no_payment_is_still_open(api):
    plan = nike_plan(api, marked=(1, 2))
    api.ai.installments = {"nike": installment(2, 8, plan=1)}

    [nike] = suggest(api, ("Fisia Nike Ecommer - Parcela 2/8", {}))

    assert nike["installment"]["installment_id"] == str(installment_of(plan, 2).id)
    [(_, context)] = api.ai.installment_calls
    assert "Open: #1 due" in context


def test_answers_that_dont_hold_are_dropped(api):
    nike_plan(api, linked=(1, 2))
    api.ai.installments = {
        # Already paid
        "parcela 2/8": installment(2, 8, plan=1),
        # The plan has 8 installments, not 10
        "parcela 5/10": installment(5, 10, plan=1),
        # No plan 2
        "parcela 6/8": installment(6, 8, plan=2),
        # Installment 9 of 8
        "parcela 9/8": installment(9, 8, plan=1),
        # Two rows can't pay installment 3: the first keeps it
        "parcela 3/8": installment(3, 8, plan=1),
    }

    rows = suggest(
        api,
        ("Nike Parcela 2/8", {}),
        ("Nike Parcela 5/10", {}),
        ("Nike Parcela 6/8", {}),
        ("Nike Parcela 9/8", {}),
        ("Nike Parcela 3/8", {}),
        ("Nike again Parcela 3/8", {}),
    )

    assert [row["installment"] and row["installment"]["number"] for row in rows] == [
        None,
        None,
        None,
        None,
        3,
        None,
    ]


def test_an_installment_with_no_plan_suggests_creating_one(api):
    api.ai.installments = {"karsten": installment(4, 10, name="Karsten - Mattress")}

    [karsten] = suggest(api, (KARSTEN, {"date": "2026-12-05"}), amount=353.79)

    assert karsten["installment"] == {
        "kind": "new_plan",
        "number": 4,
        "count": 10,
        "reason": "Reads as an installment",
        "plan_id": None,
        "plan_name": None,
        "installment_id": None,
        "name": "Karsten - Mattress",
        "amount": 353.79,
        # Installment 4 falls on the row's date
        "start_date": "2026-09-05",
        # A statement row counts in its date's month: installment 1, three
        # months before
        "first_competence_month": "2026-09-01",
        "credit_card_id": None,
    }
    [(_, context)] = api.ai.installment_calls
    assert "- none" in context


def test_a_new_plan_needs_a_name_and_the_rows_date(api):
    api.ai.installments = {
        "karsten": installment(4, 10, name="Karsten"),
        "tok": installment(1, 5, name="null"),
    }

    karsten, tok = suggest(
        api, (KARSTEN, {}), ("Tok&Stok - Parcela 1/5", {"date": "2026-12-01"})
    )

    assert karsten["installment"] is None
    assert tok["installment"] is None


def test_with_the_ai_down_no_installment_is_suggested(api):
    nike_plan(api)
    api.ai.fail = True
    api.ai.installments = {"nike": installment(3, 8, plan=1)}

    [nike] = suggest(api, (NIKE, {}))

    assert nike["installment"] is None


def test_saving_a_row_with_an_installment_links_it(api):
    plan = nike_plan(api, linked=(1, 2))
    third = installment_of(plan, 3)
    api.ai.installments = {"nike": installment(3, 8, plan=1)}
    [nike] = suggest(api, (NIKE, {}))

    response = save(
        api,
        review_row(
            api, nike, description=NIKE, amount=125.06, installment_id=str(third.id)
        ),
    )

    assert response.status_code == 200, response.text
    assert response.json()["total_successful"] == 1
    transaction = (
        api.db.query(Transaction)
        .filter_by(user_id=api.world.user.id, description=NIKE)
        .one()
    )
    assert transaction.installment_id == third.id
    api.db.refresh(third)
    assert third.status == InstallmentStatus.linked
    # The plan shows which transaction paid it
    plans = api.client.get("/api/v1/installments/plans").json()["data"]
    [paid] = [i for i in plans[0]["installments"] if i["number"] == 3]
    assert paid["paid_by"]["description"] == NIKE


def test_an_installment_that_is_not_pending_saves_nothing(api):
    plan = nike_plan(api, linked=(1, 2))
    second = installment_of(plan, 2)
    third = installment_of(plan, 3)
    [nike, other] = suggest(api, (NIKE, {}), ("Nike Parcela 3/8", {}))

    paid = save(
        api, review_row(api, nike, description=NIKE, installment_id=str(second.id))
    )
    twice = save(
        api,
        review_row(api, nike, description=NIKE, installment_id=str(third.id)),
        review_row(
            api, other, description="Nike Parcela 3/8", installment_id=str(third.id)
        ),
    )

    assert paid.status_code == 422, paid.text
    assert twice.status_code == 422, twice.text
    # Only the two payments the plan started with
    assert api.db.query(Transaction).filter_by(user_id=api.world.user.id).count() == 2
    assert api.db.get(Installment, third.id).status == InstallmentStatus.pending


def imported_invoice(api):
    """An invoice of a card of the test account."""
    card = CreditCard(
        user_id=api.world.user.id,
        broker_id=api.world.broker.id,
        account_id=api.world.account.id,
        name="Nubank Ultra",
        brand="mastercard",
    )
    api.db.add(card)
    api.db.flush()
    raw = dict(
        total_due="250.05",
        due_date="2026-11-06",
        period="2026-09-29 to 2026-10-30",
        min_payment="14.25",
        installment_options=[],
        transactions=[],
    )
    return InvoiceService(api.db).create_invoice(
        InvoiceIn(credit_card_id=card.id, raw_invoice=raw), api.world.user.id
    )


def test_a_new_plan_from_an_invoice_counts_from_the_invoices_month(api):
    """The invoice counts in November (its due date's month); installment 4 of
    10 is in it, so installment 1 counts in August, whatever the row's date."""
    invoice = imported_invoice(api)
    api.ai.installments = {"karsten": installment(4, 10, name="Karsten - Mattress")}
    body = {
        "import": {"kind": "invoice", "id": str(invoice.id)},
        "rows": [
            {
                "key": "0",
                "description": KARSTEN,
                "amount": 353.79,
                "date": "2026-10-30",
            }
        ],
    }

    response = api.client.post("/api/v1/classification/suggestions", json=body)

    assert response.status_code == 200, response.text
    [karsten] = response.json()["rows"]
    assert karsten["installment"]["start_date"] == "2026-07-30"
    assert karsten["installment"]["first_competence_month"] == "2026-08-01"


def test_saved_transactions_are_matched_to_open_installments(api):
    plan = nike_plan(api, linked=(1,), marked=(2,))
    invoice = imported_invoice(api)
    imported = [
        api.world.add(
            amount,
            description=description,
            invoice_id=invoice.id,
            invoice_row=row,
            day=date(2026, 10, 30),
        )
        for row, (description, amount) in enumerate(
            [("Fisia Nike Ecommer - Parcela 2/8", 124.99), ("Uber *Trip", 23.9)], 1
        )
    ]
    # Typed by hand, not imported: not read
    api.world.add(125.06, description="Nike typed by hand 3/8")
    api.ai.installments = {
        "parcela 2/8": installment(2, 8, plan=1),
        "typed by hand": installment(3, 8, plan=1),
    }

    response = api.client.post("/api/v1/classification/installment-matches")

    assert response.status_code == 200, response.text
    [match] = response.json()["matches"]
    assert match["transaction"]["id"] == str(imported[0].id)
    assert match["transaction"]["description"] == "Fisia Nike Ecommer - Parcela 2/8"
    assert match["installment"]["installment_id"] == str(installment_of(plan, 2).id)
    [(rows, _)] = api.ai.installment_calls
    assert sorted(row["description"] for row in rows) == [
        "Fisia Nike Ecommer - Parcela 2/8",
        "Uber *Trip",
    ]
