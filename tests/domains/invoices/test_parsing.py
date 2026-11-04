import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.ai.models.requests import FinancialParsingRequest
from app.core.ai.models.responses import CreditCardInvoiceData
from app.core.ai.providers.openai_provider import OpenAIProvider
from app.domains.invoices.parsing import (
    ExtractedInvoice,
    InvoiceParsingError,
    extract_pdf,
    parse_nubank,
    reconcile,
)


@pytest.fixture
def document():
    return ExtractedInvoice(
        [
            "Nubank\nFATURA 06 NOV 2026\nPeríodo vigente: 29 SET a 30 OUT\n"
            "RESUMO DA FATURA ATUAL\nFatura anterior R$ 100,00\n"
            "Pagamento recebido -R$ 100,00\n"
            "Total a pagar R$ 95,00\n"
            "Pagamento mínimo para não ficar em atraso R$ 14,25\n1 de 3",
            "TRANSAÇÕES DE 29 SET A 30 OUT\nMario Example R$ 95,00\n"
            "29 SET •••• 1234 Earlier charge R$ 40,00\n"
            "06 OUT •••• 1234 Same legitimate charge R$ 30,00\n2 de 3",
            "TRANSAÇÕES DE 29 SET A 30 OUT\n"
            "06 OUT •••• 1234 Same legitimate charge R$ 30,00\n"
            "07 OUT Refund -R$ 5,00\nPagamentos -R$ 100,00\n"
            "06 OUT Pagamento em 06 OUT -R$ 100,00\n3 de 3",
        ]
    )


def test_reads_all_rows_and_reconciles_payment_and_refund(document):
    raw = parse_nubank(document)
    assert len(raw["transactions"]) == 4
    assert raw["transactions"][0]["date"] == "2026-09-29"
    assert raw["transactions"][-1]["movement_type"] == "income"
    assert (
        raw["transactions"][1]["description"] == raw["transactions"][2]["description"]
    )
    assert [row["invoice_row"] for row in raw["transactions"]] == [1, 2, 3, 4]
    assert raw["import_audit"]["calculated_total"] == "95.00"
    assert raw["import_audit"]["payments"] == "100.00"
    assert raw["import_audit"]["processed_pages"] == [1, 2, 3]


def test_last_page_is_not_lost_beyond_old_character_limit(document):
    document.pages[0] = "Promotional text\n" * 1000 + document.pages[0]
    assert len(document.text) > 12000
    assert len(parse_nubank(document)["transactions"]) == 4


def test_promotional_installment_total_is_not_amount_due(document):
    document.pages[0] = "Total a pagar R$ 1.000,00 R$ 2.000,00\n" + document.pages[0]
    assert parse_nubank(document)["total_due"] == "95.00"


def test_missing_page_and_incomplete_transaction_are_rejected(document):
    with pytest.raises(InvoiceParsingError, match="page numbering"):
        parse_nubank(ExtractedInvoice(document.pages[:-1]))
    document.pages[2] = document.pages[2].replace("R$ 30,00", "R$")
    with pytest.raises(InvoiceParsingError, match="Unrecognized transaction"):
        parse_nubank(document)


def test_changed_transaction_fails_cardholder_subtotals(document):
    document.pages[2] = document.pages[2].replace("R$ 30,00", "R$ 25,00")
    with pytest.raises(InvoiceParsingError, match="cardholder section"):
        parse_nubank(document)


def test_generic_ai_result_with_missing_purchase_is_rejected():
    with pytest.raises(InvoiceParsingError, match="difference 10.00"):
        reconcile(
            dict(
                total_due="100.00",
                transactions=[dict(amount="90.00", movement_type="expense")],
            )
        )


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "-5.00", "1.001"])
def test_invalid_money_is_rejected(amount):
    with pytest.raises(InvoiceParsingError):
        reconcile(
            dict(
                total_due="0.00",
                transactions=[dict(amount=amount, movement_type="expense")],
            )
        )


def test_scanned_or_failed_page_is_not_silently_skipped(monkeypatch):
    class PDF:
        pages = [
            SimpleNamespace(extract_text=lambda: "readable", images=[], chars=[]),
            SimpleNamespace(extract_text=lambda: "", images=[{}], chars=[]),
        ]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr("app.domains.invoices.parsing.pdfplumber.open", lambda _: PDF())
    with pytest.raises(InvoiceParsingError, match="page 2"):
        extract_pdf(b"test")


def test_generic_provider_receives_entire_page_labelled_text():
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
        provider="openai", model="offline-test", text=source, document_type="invoice"
    )
    response = asyncio.run(provider.parse_credit_card_invoice(request))
    assert response.success
    assert call.call_args.kwargs["messages"][1]["content"].endswith(source)
