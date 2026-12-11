"""The bank-agnostic invoice parser, without a database."""

import asyncio
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.ai.models.requests import FinancialParsingRequest
from app.core.ai.models.responses import CreditCardInvoiceData
from app.core.ai.providers.openai_provider import OpenAIProvider
from app.domains.invoices.ai_prompts import get_credit_card_invoice_prompt
from app.domains.invoices.parsing import (
    ExtractedDocument,
    InvoiceParsingError,
    detect_language,
    parse_invoice,
    parse_with_rules,
)
from app.domains.invoices.parsing.classify import CategorySuggester, classify_row
from app.domains.invoices.parsing.locales import EN, PT
from app.domains.invoices.parsing.tokens import (
    find_dates,
    find_money,
    infer_day_first,
    resolve_date,
)
from app.domains.invoices.schemas import CreditCardRawInvoice
from tests.domains.invoices import invoice_layouts as layouts

TODAY = date(2026, 11, 9)


def rules(pages, categories=(), language=None):
    document = ExtractedDocument(list(pages))
    code = language or detect_language(document.text)
    return parse_with_rules(document, code, categories, today=TODAY)


def run(coroutine):
    return asyncio.run(coroutine)


# ---------------------------------------------------------------------------
# Layouts: the same rules read every shape and reconcile to the cent
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pages, language, total, due, rows, payments",
    [
        (layouts.NUBANK_STYLE, "pt", "95.00", date(2026, 11, 6), 4, 1),
        (layouts.TWO_COLUMN_STYLE, "pt", "996.48", date(2026, 11, 10), 12, 1),
        (layouts.SECTIONED_STYLE, "pt", "432.30", date(2026, 11, 15), 7, 1),
        (layouts.US_STYLE, "en", "812.17", date(2026, 11, 7), 9, 1),
    ],
    ids=["nubank-style", "two-column", "sectioned", "us"],
)
def test_layouts_reconcile_without_bank_specific_code(
    pages, language, total, due, rows, payments
):
    parsed = rules(pages)
    assert parsed.language == language
    assert parsed.reconciled, parsed.reconciliation
    assert parsed.total_due == Decimal(total)
    assert parsed.due_date == due
    assert len(parsed.rows) == rows
    assert len(parsed.payments) == payments


def test_identical_rows_card_digits_and_promotional_totals():
    parsed = rules(layouts.NUBANK_STYLE)
    descriptions = [row.row.description for row in parsed.rows]
    assert descriptions.count("Same legitimate charge") == 2
    assert parsed.rows[0].date == date(2026, 9, 29)
    assert parsed.rows[0].row.card_last4 == "1234"
    # "Total a pagar R$ 1.000,00" (a simulation) loses to the value that
    # explains the rows.
    assert parsed.total_due == Decimal("95.00")
    assert parsed.period == (date(2026, 9, 29), date(2026, 10, 30))
    assert parsed.min_payment == Decimal("14.25")
    refund = parsed.rows[-1].row
    assert (refund.kind, refund.movement_type) == ("refund", "income")
    payment = parsed.payments[0]
    assert (payment.row.kind, payment.row.movement_type) == ("payment", "transfer")
    assert payment.amount == Decimal("100.00")


def test_two_columns_installments_fees_and_future_rows():
    parsed = rules(layouts.TWO_COLUMN_STYLE)
    by_description = {row.row.description: row for row in parsed.rows}
    assert by_description["UBER *TRIP"].date == date(2026, 10, 5)
    assert by_description["IFOOD *RESTAURANTE"].amount == Decimal("45.00")
    magazine = by_description["MAGAZINE LUIZA 02/10"].row
    assert (magazine.installment_number, magazine.installment_total) == (2, 10)
    assert by_description["IOF COMPRA INTERNACIONAL"].row.kind == "tax"
    annual_fee = by_description["ANUIDADE 6/12"].row
    assert (annual_fee.kind, annual_fee.category_key) == ("fee", "fees")
    assert annual_fee.installment_number == 6
    assert by_description["ESTORNO AMAZON"].row.kind == "refund"
    # The future installment ("03/10") belongs to a later invoice.
    assert parsed.stats["skipped_future_rows"] == 1
    assert "MAGAZINE LUIZA 03/10" not in by_description
    assert parsed.period == (date(2026, 10, 5), date(2026, 11, 3))


def test_labels_above_values_and_section_signs():
    parsed = rules(layouts.SECTIONED_STYLE)
    assert parsed.total_due == Decimal("432.30")
    assert parsed.min_payment == Decimal("64.85")
    credit = [row for row in parsed.rows if row.row.movement_type == "income"]
    # Unsigned, but listed under "Créditos e estornos".
    assert [(r.row.description, r.row.kind) for r in credit] == [("Cinemark", "credit")]
    # "+ R$ 500,00" under "Pagamentos".
    assert parsed.payments[0].row.description == "Pagamento on-line"
    installment = next(r.row for r in parsed.rows if "Parcela" in r.row.description)
    assert (installment.installment_number, installment.installment_total) == (2, 10)


def test_us_statement_month_first_dates_and_dollars():
    parsed = rules(layouts.US_STYLE)
    assert parsed.period == (date(2026, 9, 14), date(2026, 10, 13))
    assert parsed.rows[0].row.kind == "refund"
    assert parsed.payments[0].row.description == "Payment Thank You-Mobile"
    assert parsed.payments[0].amount == Decimal("1050.25")
    delta = next(r for r in parsed.rows if r.row.description == "DELTA AIR LINES")
    assert delta.date == date(2026, 10, 5)
    assert delta.row.category_key == "travel"


def test_unreadable_layout_is_reported_not_guessed():
    parsed = rules(layouts.AMOUNTS_BELOW_STYLE)
    assert not parsed.usable
    assert parsed.stats["unparsed_line_count"] == 2


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, amount, signed",
    [
        ("r$ 1.234,56", "1234.56", "1234.56"),
        ("$1,234.56", "1234.56", "1234.56"),
        ("-r$ 5,00", "5.00", "-5.00"),
        ("r$ -5,00", "5.00", "-5.00"),
        ("5,00-", "5.00", "-5.00"),
        ("(5.00)", "5.00", "-5.00"),
        ("5,00 c", "5.00", "-5.00"),
        # A printed "+" stays positive here; on invoice rows it marks a credit.
        ("+ r$ 500,00", "500.00", "500.00"),
        ("us$ 12,00", "12.00", "12.00"),
    ],
)
def test_money_formats(text, amount, signed):
    token = find_money(text)[0]
    assert token.amount == Decimal(amount)
    assert token.signed == Decimal(signed)


def test_percentages_and_three_decimals_are_not_money():
    assert find_money("juros 14,99% a.m.") == []
    assert find_money("1.001") == []


def test_day_month_order_comes_from_the_document():
    pt_dates = find_dates("28/10 05/11", PT.months, PT.month_first_text)
    us_dates = find_dates("10/28 11/05", EN.months, EN.month_first_text)
    assert infer_day_first(pt_dates, default=False) is True
    assert infer_day_first(us_dates, default=True) is False


def test_missing_year_comes_from_the_due_date():
    token = find_dates("28 dez", PT.months, PT.month_first_text)[0]
    assert resolve_date(token, True, date(2027, 1, 10)) == date(2026, 12, 28)
    installment = find_dates("15/12", PT.months, PT.month_first_text)[0]
    assert resolve_date(installment, True, date(2026, 11, 10)) == date(2025, 12, 15)


# ---------------------------------------------------------------------------
# Classification and categories
# ---------------------------------------------------------------------------


def classify(description, credit=None, explicit=False, categories=(), locale=PT):
    return classify_row(
        description,
        credit=credit,
        explicit=explicit,
        locale=locale,
        categories=CategorySuggester(locale, categories),
    )


def test_merchant_names_with_payment_words_stay_purchases():
    assert classify("PAG*JOSEDASILVA", credit=False).kind == "purchase"
    assert classify("PAGAMENTO CONTA LUZ", credit=False).kind == "purchase"


def test_unsigned_refund_words_turn_a_row_into_income():
    row = classify("ESTORNO COMPRA NETFLIX", credit=False, explicit=False)
    assert (row.kind, row.movement_type) == ("refund", "income")
    # A printed sign wins over words.
    assert classify("ESTORNO", credit=False, explicit=True).kind == "purchase"


@pytest.mark.parametrize(
    "description, key",
    [
        ("UBER *TRIP", "transport"),
        ("UBER *EATS", "food"),
        ("AMAZON PRIME CANAIS", "subscriptions"),
        ("AMAZON MARKETPLACE", "shopping"),
        ("MERCADOLIVRE*LOJA", "shopping"),
        ("SUPERMERCADO DIA", "groceries"),
        ("DROGARIA SAO PAULO", "health"),
        ("APPLE.COM/BILL", "subscriptions"),
        ("JUROS DE MORA", "fees"),
        ("LOREM IPSUM LTDA", None),
    ],
)
def test_category_hints(description, key):
    assert classify(description, credit=False).category_key == key


def test_categories_prefer_the_users_tags_in_any_language():
    row = classify("IFOOD *PIZZA", credit=False, categories=["Food", "Netflix"])
    assert (row.category, row.category_source) == ("Food", "user_tag")
    named = classify("NETFLIX.COM", credit=False, categories=["Netflix"])
    assert (named.category, named.category_source) == ("Netflix", "user_tag")
    generic = classify("NETFLIX.COM", credit=False, categories=[])
    assert (generic.category, generic.category_source) == ("Assinaturas", "rule")
    assert classify("Pagamento recebido", credit=True).category is None


# ---------------------------------------------------------------------------
# Pipeline: rules first, AI only when the rules cannot explain the total
# ---------------------------------------------------------------------------


def test_reconciled_rules_do_not_call_the_ai():
    ai = AsyncMock()
    raw = run(
        parse_invoice(
            ExtractedDocument(list(layouts.TWO_COLUMN_STYLE)),
            categories=["Alimentação"],
            ai_parser=ai,
        )
    )
    ai.assert_not_called()
    invoice = CreditCardRawInvoice.model_validate(raw)
    assert invoice.import_audit["method"] == "rules"
    assert invoice.import_audit["status"] == "reconciled"
    assert [row.invoice_row for row in invoice.transactions] == list(range(1, 13))
    assert invoice.payments[0].kind == "payment"
    assert invoice.period == "2026-10-05 to 2026-11-03"
    food = next(r for r in invoice.transactions if r.description.startswith("IFOOD"))
    assert (food.category, food.category_source) == ("Alimentação", "user_tag")


AI_ANSWER = dict(
    total_due="150.00",
    due_date="2026-12-10",
    period="2026-11-01 to 2026-11-30",
    min_payment="22,50",
    opening_balance=None,
    installment_options=[dict(months=3, total="160.00")],
    transactions=[
        dict(
            date="2026-11-03",
            description="Livraria Leitura",
            amount="100.00",
            movement_type="expense",
            kind="purchase",
            category="Livros",
            tags=[],
        ),
        dict(
            date="07/11",
            description="Restaurante Bom Prato",
            amount="R$ 50,00",
            movement_type="expense",
            kind="purchase",
            category="Comida",
            tags=["Almoço"],
        ),
        dict(
            date="2026-11-08",
            description="Pagamento recebido",
            amount="-300.00",
            movement_type="income",
            kind="payment",
            category=None,
            tags=[],
        ),
    ],
    payments=[],
    next_due_info=None,
)


def test_ai_reads_what_the_rules_cannot_and_is_normalized():
    ai = AsyncMock(return_value=AI_ANSWER)
    raw = run(
        parse_invoice(
            ExtractedDocument(list(layouts.AMOUNTS_BELOW_STYLE)),
            language="pt",
            categories=["Livros", "Alimentação"],
            ai_parser=ai,
        )
    )
    text, language, categories = ai.call_args.args
    assert "=== PAGE 1 ===" in text
    assert (language, categories) == ("pt", ["Livros", "Alimentação"])
    invoice = CreditCardRawInvoice.model_validate(raw)
    assert invoice.import_audit["method"] == "ai"
    assert invoice.import_audit["status"] == "reconciled"
    assert invoice.min_payment == "22.50"
    book, lunch = invoice.transactions
    assert (book.category, book.category_source) == ("Livros", "user_tag")
    # The rules know a restaurant is food and map it onto the user's tag.
    assert (lunch.date, lunch.amount) == ("2026-11-07", "50.00")
    assert (lunch.category, lunch.category_source) == ("Alimentação", "user_tag")
    assert lunch.tags == ["Almoço"]
    # A payment the AI left among transactions is moved out of them.
    assert [p.amount for p in invoice.payments] == ["300.00"]
    assert invoice.installment_options[0].months == 3


def test_ai_wins_only_when_it_explains_the_total_better():
    pages = list(layouts.TWO_COLUMN_STYLE)
    pages[0] = pages[0].replace("05/10 UBER *TRIP 25,90 ", "")  # rules lose a row
    answer = dict(
        AI_ANSWER,
        total_due="996.48",
        due_date="2026-11-10",
        transactions=[
            dict(
                date="2026-10-05",
                description="UBER *TRIP",
                amount="1026.48",
                movement_type="expense",
                kind="purchase",
                category=None,
                tags=[],
            ),
            dict(
                date="2026-10-15",
                description="ESTORNO AMAZON",
                amount="30.00",
                movement_type="income",
                kind="refund",
                category=None,
                tags=[],
            ),
        ],
    )
    raw = run(
        parse_invoice(
            ExtractedDocument(pages), ai_parser=AsyncMock(return_value=answer)
        )
    )
    assert raw["import_audit"]["method"] == "ai"
    assert raw["import_audit"]["alternative"]["method"] == "rules"
    assert raw["import_audit"]["alternative"]["difference"] == "25.90"


def test_unreconciled_rules_are_returned_with_a_warning_when_ai_fails():
    pages = list(layouts.TWO_COLUMN_STYLE)
    pages[0] = pages[0].replace("05/10 UBER *TRIP 25,90 ", "")
    failing = AsyncMock(side_effect=RuntimeError("provider down"))
    raw = run(parse_invoice(ExtractedDocument(pages), ai_parser=failing))
    audit = raw["import_audit"]
    assert (audit["method"], audit["status"], audit["difference"]) == (
        "rules",
        "unreconciled",
        "25.90",
    )
    assert any("provider down" in warning for warning in audit["warnings"])
    assert any("Review before saving" in warning for warning in audit["warnings"])


def test_unreadable_invoice_without_ai_is_an_explicit_error():
    with pytest.raises(InvoiceParsingError, match="transactions"):
        run(parse_invoice(ExtractedDocument(list(layouts.AMOUNTS_BELOW_STYLE))))


# ---------------------------------------------------------------------------
# AI layer
# ---------------------------------------------------------------------------


def test_prompt_speaks_the_language_and_offers_the_users_categories():
    pt = get_credit_card_invoice_prompt("pt", ["Mercado", "Pets"])
    en = get_credit_card_invoice_prompt("en", [])
    assert '"Mercado", "Pets"' in pt and "estornos" in pt
    assert "the user has no categories yet" in en and "refunds" in en
    # Card invoices print purchases unsigned and credits negative.
    assert "compras costumam aparecer SEM sinal" in pt


def test_openai_receives_the_whole_invoice_and_the_categories():
    parsed = CreditCardInvoiceData(
        total_due="0.00", due_date="2026-11-06", period="test", min_payment="0.00"
    )
    call = AsyncMock(
        return_value=SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(parsed=parsed, content=""))
            ]
        )
    )
    provider = OpenAIProvider({"model": "offline-test"})
    provider.client = SimpleNamespace(
        beta=SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(parse=call))
        )
    )
    source = "x" * 13000 + "\n=== PAGE 10 ===\nLast transaction"
    request = FinancialParsingRequest(
        provider="openai",
        model="offline-test",
        text=source,
        document_type="invoice",
        categories=["Pets"],
        max_text_length=200_000,
    )
    response = run(provider.parse_credit_card_invoice(request))
    assert response.success and response.invoice == parsed
    messages = call.call_args.kwargs["messages"]
    assert messages[1]["content"].endswith(source)
    assert '"Pets"' in messages[0]["content"]
