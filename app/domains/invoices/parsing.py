"""Page-aware extraction and accounting checks for credit-card invoices."""

import io
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

import pdfplumber

MONTHS = {
    name: i
    for i, name in enumerate(
        (
            "JAN",
            "FEV",
            "MAR",
            "ABR",
            "MAI",
            "JUN",
            "JUL",
            "AGO",
            "SET",
            "OUT",
            "NOV",
            "DEZ",
        ),
        1,
    )
}
MONEY = r"(?:\d{1,3}(?:\.\d{3})*|\d+),\d{2}"
MONTH = "|".join(MONTHS)
ROW_START = re.compile(rf"^\d{{2}} (?:{MONTH})\b")
ROW = re.compile(
    rf"^(\d{{2}}) ({MONTH})\s+(?:[•●]{{4}}\s+\d{{4}}\s+)?(.+?)\s+(-?)R\$\s*({MONEY})$"
)


class InvoiceParsingError(ValueError):
    """The source cannot be imported completely and reconciled."""


@dataclass
class ExtractedInvoice:
    pages: List[str]

    @property
    def text(self) -> str:
        return "\n".join(self.pages)

    @property
    def labelled_text(self) -> str:
        return "\n".join(
            f"=== PAGE {i} ===\n{page}" for i, page in enumerate(self.pages, 1)
        )


def extract_pdf(content: bytes) -> ExtractedInvoice:
    pages = []
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            if not pdf.pages:
                raise InvoiceParsingError("The PDF has no pages.")
            for number, page in enumerate(pdf.pages, 1):
                try:
                    text = page.extract_text() or ""
                except Exception as exc:
                    raise InvoiceParsingError(
                        f"Could not read PDF page {number}; nothing was imported."
                    ) from exc
                if not text.strip() and (page.images or page.chars):
                    raise InvoiceParsingError(
                        f"PDF page {number} has no readable text. "
                        "OCR or a text-based PDF is required."
                    )
                pages.append(text.replace("−", "-").replace("\u00a0", " "))
    except InvoiceParsingError:
        raise
    except Exception as exc:
        raise InvoiceParsingError(
            "Could not open the PDF; nothing was imported."
        ) from exc
    if not any(page.strip() for page in pages):
        raise InvoiceParsingError("The PDF contains no readable text.")
    return ExtractedInvoice(pages)


def money(value: str) -> Decimal:
    return Decimal(value.replace(".", "").replace(",", "."))


def reconcile(
    raw: Dict[str, Any], opening: str = "0.00", payments: str = "0.00"
) -> Dict[str, str]:
    try:
        debits = Decimal("0.00")
        credits = Decimal("0.00")
        for transaction in raw["transactions"]:
            amount = Decimal(str(transaction["amount"]))
            if (
                not amount.is_finite()
                or amount < 0
                or amount != amount.quantize(Decimal(".01"))
            ):
                raise InvoiceParsingError(
                    "Invoice amounts must be finite, unsigned values in cents."
                )
            movement = transaction.get("movement_type")
            if movement == "expense":
                debits += amount
            elif movement == "income":
                credits += amount
            else:
                raise InvoiceParsingError(
                    "Every invoice row requires an explicit " "expense or income type."
                )
        expected = Decimal(str(raw["total_due"]))
        balance = Decimal(opening) + debits - credits - Decimal(payments)
        if not all(value.is_finite() for value in (expected, balance)):
            raise InvoiceParsingError("Invoice totals must be finite.")
    except (InvalidOperation, KeyError, TypeError) as exc:
        raise InvoiceParsingError(
            "The invoice contains an invalid amount or missing total."
        ) from exc
    difference = expected - balance
    if difference != 0:
        raise InvoiceParsingError(
            f"Incomplete invoice: calculated {balance:.2f}, "
            f"statement total {expected:.2f}, "
            f"unexplained difference {difference:.2f}. Nothing was imported."
        )
    return dict(
        debits=f"{debits:.2f}",
        credits=f"{credits:.2f}",
        opening_balance=f"{Decimal(opening):.2f}",
        payments=f"{Decimal(payments):.2f}",
        calculated_total=f"{balance:.2f}",
        difference="0.00",
    )


def parse_nubank(document: ExtractedInvoice) -> Optional[Dict[str, Any]]:
    text = document.text
    if "RESUMO DA FATURA ATUAL" not in text or "Nubank" not in text:
        return None

    def required(pattern: str, source: str = text) -> re.Match:
        match = re.search(pattern, source)
        if not match:
            raise InvoiceParsingError(
                "Nubank invoice layout is not supported " "or is incomplete."
            )
        return match

    due_match = required(rf"FATURA (\d{{2}}) ({MONTH}) (\d{{4}})")
    due = date(int(due_match[3]), MONTHS[due_match[2]], int(due_match[1]))
    period = required(rf"Período vigente:\s*(\d{{2}}) ({MONTH}) a (\d{{2}}) ({MONTH})")
    end_year = due.year - (MONTHS[period[4]] > due.month)
    end = date(end_year, MONTHS[period[4]], int(period[3]))
    start = date(
        end_year - (MONTHS[period[2]] > end.month), MONTHS[period[2]], int(period[1])
    )
    summary = text.split("RESUMO DA FATURA ATUAL", 1)[1].split("PRÓXIMAS FATURAS", 1)[0]
    total = money(required(rf"(?m)^Total a pagar\s+R\$\s*({MONEY})\s*$", summary)[1])
    opening = money(required(rf"Fatura anterior\s+R\$\s*({MONEY})", summary)[1])
    received = money(required(rf"Pagamento recebido\s+-R\$\s*({MONEY})", summary)[1])
    minimum = money(
        required(rf"Pagamento mínimo para não ficar em atraso\s+R\$\s*({MONEY})")[1]
    )
    transactions: List[Dict[str, Any]] = []
    payments = Decimal("0.00")
    transaction_pages = []
    group_total: Optional[Decimal] = None
    group_sum = Decimal("0.00")
    group_count = 0
    seen_numbers = []

    def verify_group() -> None:
        if group_total is not None and group_sum != group_total:
            raise InvoiceParsingError(
                f"Incomplete cardholder section: calculated {group_sum:.2f}, "
                f"expected {group_total:.2f}."
            )

    for page_number, page in enumerate(document.pages, 1):
        footer = re.search(r"(?m)^(\d+) de (\d+)\s*$", page)
        if footer:
            if int(footer[1]) != page_number or int(footer[2]) != len(document.pages):
                raise InvoiceParsingError(
                    f"PDF page numbering is inconsistent at page {page_number}."
                )
            seen_numbers.append(page_number)
        if not re.search(r"TRANSAÇÕES DE \d{2} (?:" + MONTH + ") A ", page):
            continue
        transaction_pages.append(page_number)
        for line in page.splitlines():
            group = re.match(
                rf"^(?:Compras de )?(?!Pagamentos\b)([^\d].+?)\s+R\$\s*({MONEY})$", line
            )
            if group and ("Compras de " in line or page_number == transaction_pages[0]):
                verify_group()
                group_total = money(group[2])
                group_sum = Decimal("0.00")
                group_count += 1
                continue
            if not ROW_START.match(line):
                continue
            row = ROW.fullmatch(line.strip())
            if not row:
                raise InvoiceParsingError(
                    f"Unrecognized transaction on PDF page {page_number}: {line}"
                )
            day, month, description, negative, value = row.groups()
            candidates = [
                date(year, MONTHS[month], int(day))
                for year in set((start.year, end.year))
            ]
            source_date = next(
                (value for value in candidates if start <= value <= end), None
            )
            if source_date is None:
                raise InvoiceParsingError(
                    f"Transaction date outside the invoice period "
                    f"on page {page_number}."
                )
            amount = money(value)
            if re.fullmatch(rf"Pagamento em \d{{2}} (?:{MONTH})", description):
                if not negative:
                    raise InvoiceParsingError("An invoice payment must be a credit.")
                payments += amount
                continue
            if group_total is None:
                raise InvoiceParsingError("Transaction has no cardholder section.")
            movement = "income" if negative else "expense"
            group_sum += -amount if negative else amount
            transactions.append(
                dict(
                    date=source_date.isoformat(),
                    description=description,
                    amount=f"{amount:.2f}",
                    movement_type=movement,
                    tags=[],
                    invoice_row=len(transactions) + 1,
                    source_page=page_number,
                )
            )
    verify_group()
    if not transactions or not group_count or len(seen_numbers) != len(document.pages):
        raise InvoiceParsingError(
            "Missing transaction sections or page numbering in Nubank invoice."
        )
    if payments != received:
        raise InvoiceParsingError(
            f"Extracted payments {payments:.2f} do not match "
            f"the statement {received:.2f}."
        )
    raw: Dict[str, Any] = dict(
        total_due=f"{total:.2f}",
        due_date=due.isoformat(),
        period=f"{start.isoformat()} to {end.isoformat()}",
        min_payment=f"{minimum:.2f}",
        installment_options=[],
        transactions=transactions,
        next_due_info=None,
    )
    audit = reconcile(raw, str(opening), str(payments))
    raw["import_audit"] = dict(
        method="nubank",
        page_count=len(document.pages),
        processed_pages=list(range(1, len(document.pages) + 1)),
        transaction_pages=transaction_pages,
        transaction_count=len(transactions),
        status="reconciled",
        **audit,
    )
    return raw
