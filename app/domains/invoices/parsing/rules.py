"""Bank-agnostic rules: summary fields and "date, description, amount" rows.

Every credit-card invoice, whatever the bank, prints the same things:

- a summary with labelled values ("Total a pagar R$ 95,00",
  "Payment Due Date 11/07/26"), sometimes with the label above the value;
- rows that start with a date and end with an amount, sometimes two rows per
  line when the PDF has two columns;
- section headers that say whether rows are charges, credits or future
  installments that do not belong to this invoice.

Nothing here knows a bank's layout. Words come from ``locales``.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .classify import CategorySuggester, classify_row
from .extraction import ExtractedDocument
from .locales import LABELS, SECTIONS, InvoiceLocale, get_locale
from .model import InvoiceRow, ParsedInvoice
from .reconcile import best_reconciliation
from .text import clean_line, fold
from .tokens import (
    MONEY,
    DateToken,
    MoneyToken,
    date_pattern,
    find_dates,
    find_money,
    infer_day_first,
    money_pattern,
    money_token,
    resolve_date,
)

MONEY_FIELDS = ("total_due", "min_payment", "opening_balance", "payments_total")
DATE_FIELDS = ("due_date", "due_date_weak", "closing_date")
RANGE_FIELDS = ("period",)
MAX_HEADER_WORDS = 8
MAX_SAMPLES = 5


@dataclass
class _Line:
    index: int
    page: int
    original: str
    folded: str


@lru_cache(maxsize=1)
def _label_regex() -> Tuple["re.Pattern[str]", Dict[str, str]]:
    phrases = {phrase: name for name, values in LABELS.items() for phrase in values}
    alternation = "|".join(
        re.escape(phrase) for phrase in sorted(phrases, key=len, reverse=True)
    )
    return re.compile(rf"(?<![a-z])(?:{alternation})(?![a-z])"), phrases


@lru_cache(maxsize=1)
def _section_phrases() -> List[Tuple[str, str]]:
    return sorted(
        ((phrase, kind) for kind in ("credits", "debits") for phrase in SECTIONS[kind]),
        key=lambda item: len(item[0]),
        reverse=True,
    )


@lru_cache(maxsize=8)
def _row_regex(code: str) -> "re.Pattern[str]":
    locale = get_locale(code)
    when = date_pattern(locale.months, locale.month_first_text, named=False)
    amount = money_pattern(named=False)
    return re.compile(
        rf"(?P<date>{when})\s(?P<desc>.+?)\s(?P<money>{amount})(?=\s(?:{when})|\s*$)"
    )


def _lines(document: ExtractedDocument) -> List[_Line]:
    lines: List[_Line] = []
    for page_number, page in enumerate(document.pages, 1):
        for raw in page.splitlines():
            line = clean_line(raw)
            if line:
                lines.append(_Line(len(lines), page_number, line, fold(line)))
    return lines


def _section(folded: str) -> Optional[str]:
    """The section a header line opens, if the line is a header."""
    if any(phrase in folded for phrase in SECTIONS["future"]):
        return "future"
    if find_money(folded) or len(folded.split()) > MAX_HEADER_WORDS:
        return None
    for phrase, kind in _section_phrases():
        if folded.startswith(phrase) and (
            len(folded) == len(phrase) or not folded[len(phrase)].isalnum()
        ):
            return kind
    return None


@dataclass
class _RawRow:
    line: _Line
    date: DateToken
    description: str
    money: MoneyToken
    section: Optional[str]


def _match_rows(
    line: _Line, locale: InvoiceLocale
) -> List[Tuple[DateToken, str, MoneyToken]]:
    regex = _row_regex(locale.code)
    found = []
    position = 0
    while position < len(line.folded):
        match = regex.match(line.folded, position)
        if not match:
            break
        when = find_dates(match["date"], locale.months, locale.month_first_text)
        money = MONEY.fullmatch(line.folded, match.start("money"), match.end("money"))
        description = line.original[match.start("desc") : match.end("desc")].strip()
        if when and money and len(re.findall(r"[a-z]", fold(description))) >= 2:
            found.append((when[0], description, money_token(money)))
        position = match.end()
        while position < len(line.folded) and line.folded[position] == " ":
            position += 1
    return found


def _strip_leading_date(description: str, locale: InvoiceLocale) -> str:
    """Drop a posting date printed after the transaction date."""
    folded = fold(description)
    dates = find_dates(folded, locale.months, locale.month_first_text)
    if dates and dates[0].start == 0 and len(folded) > dates[0].end:
        return description[dates[0].end :].strip()
    return description


@dataclass
class _Scan:
    rows: List[_RawRow] = field(default_factory=list)
    row_lines: Set[int] = field(default_factory=set)
    skipped_future_rows: int = 0
    unparsed_line_count: int = 0
    unparsed_lines: List[str] = field(default_factory=list)

    def unparsed(self, line: str) -> None:
        self.unparsed_line_count += 1
        if len(self.unparsed_lines) < MAX_SAMPLES:
            self.unparsed_lines.append(line)

    def stats(self) -> Dict[str, object]:
        return dict(
            skipped_future_rows=self.skipped_future_rows,
            unparsed_line_count=self.unparsed_line_count,
            unparsed_lines=list(self.unparsed_lines),
        )


def _scan_rows(lines: Sequence[_Line], locale: InvoiceLocale) -> _Scan:
    scan = _Scan()
    section: Optional[str] = None
    for line in lines:
        matches = _match_rows(line, locale)
        if matches:
            scan.row_lines.add(line.index)
            if section == "future":
                scan.skipped_future_rows += len(matches)
                continue
            for when, description, money in matches:
                scan.rows.append(
                    _RawRow(
                        line,
                        when,
                        _strip_leading_date(description, locale),
                        money,
                        section,
                    )
                )
            continue
        opened = _section(line.folded)
        if opened:
            section = opened
            continue
        starts = find_dates(line.folded, locale.months, locale.month_first_text)
        if (
            starts
            and starts[0].start == 0
            and re.search(r"[a-z]{3}", line.folded[starts[0].end :])
            and section != "future"
        ):
            scan.unparsed(line.original)
    return scan


def _scan_labels(
    lines: Sequence[_Line], skip: Set[int], locale: InvoiceLocale
) -> Dict[str, list]:
    regex, phrases = _label_regex()
    found: Dict[str, list] = defaultdict(list)

    def dates(text: str) -> List[DateToken]:
        return find_dates(text, locale.months, locale.month_first_text)

    for position, line in enumerate(lines):
        if line.index in skip:
            continue
        hits = list(regex.finditer(line.folded))
        pending: Dict[str, List[str]] = defaultdict(list)
        for number, hit in enumerate(hits):
            name = phrases[hit.group(0)]
            end = (
                hits[number + 1].start() if number + 1 < len(hits) else len(line.folded)
            )
            segment = line.folded[hit.end() : end]
            if name in MONEY_FIELDS:
                values = find_money(line.folded, hit.end(), end)
                if values:
                    found[name].append(values[0].signed)
                    continue
                kind = "money"
            elif name == "due_date_weak":
                tokens = [t for t in dates(segment) if t.has_year and t.start <= 3]
                if tokens:
                    found[name].append(tokens[0])
                continue
            elif name in DATE_FIELDS:
                tokens = dates(segment)
                if tokens:
                    found[name].append(tokens[0])
                    continue
                kind = "date"
            else:
                tokens = dates(segment)
                if len(tokens) >= 2:
                    found[name].append((tokens[0], tokens[1]))
                    continue
                kind = "range"
            if not re.search(r"[a-z0-9]", segment):
                pending[kind].append(name)

        # Label printed above its value: take the value in the same column
        # order from the next line.
        if pending and position + 1 < len(lines):
            below = lines[position + 1]
            money_values = [t.signed for t in find_money(below.folded)]
            date_values = dates(below.folded)
            for rank, name in enumerate(pending.get("money", [])):
                if rank < len(money_values):
                    found[name].append(money_values[rank])
            for rank, name in enumerate(pending.get("date", [])):
                if rank < len(date_values):
                    found[name].append(date_values[rank])
            if pending.get("range") and len(date_values) >= 2:
                found[pending["range"][0]].append((date_values[0], date_values[1]))
    return found


def _first(values: Sequence[DateToken]) -> Optional[DateToken]:
    """The first date that prints its year, else the first date."""
    with_year = [token for token in values if token.has_year]
    candidates = with_year or list(values)
    return candidates[0] if candidates else None


def parse_with_rules(
    document: ExtractedDocument,
    language: str,
    categories: Sequence[str] = (),
    today: Optional[date] = None,
) -> ParsedInvoice:
    """Parse an invoice with the generic rules. Never raises on layout."""
    locale = get_locale(language)
    lines = _lines(document)
    all_dates = [
        token
        for line in lines
        for token in find_dates(line.folded, locale.months, locale.month_first_text)
    ]
    day_first = infer_day_first(all_dates, locale.day_first)
    scan = _scan_rows(lines, locale)
    labels = _scan_labels(lines, scan.row_lines, locale)
    warnings: List[str] = []

    explicit = [
        value
        for value in (
            resolve_date(token, day_first, today or date.today())
            for token in all_dates
            if token.has_year
        )
        if value is not None
    ]
    fallback_anchor = max(explicit) if explicit else (today or date.today())

    due_token = _first(labels.get("due_date", [])) or _first(
        labels.get("due_date_weak", [])
    )
    due = (
        resolve_date(due_token, day_first, fallback_anchor, mode="nearest")
        if due_token
        else None
    )
    closing_token = _first(labels.get("closing_date", []))
    closing = (
        resolve_date(closing_token, day_first, due or fallback_anchor, mode="past")
        if closing_token
        else None
    )
    anchor = due or closing or fallback_anchor
    if due is None:
        warnings.append("No due date was found in the invoice text.")

    period: Optional[Tuple[date, date]] = None
    for start_token, end_token in labels.get("period", []):
        end = resolve_date(end_token, day_first, anchor)
        start = resolve_date(start_token, day_first, end) if end else None
        if start and end and start <= end:
            period = (start, end)
            break

    suggester = CategorySuggester(locale, categories)
    rows: List[InvoiceRow] = []
    payments: List[InvoiceRow] = []
    for raw in scan.rows:
        when = resolve_date(raw.date, day_first, anchor)
        if when is None:
            scan.unparsed(raw.line.original)
            continue
        marker = raw.money.marker
        if marker in ("minus", "plus", "credit"):
            credit: Optional[bool] = True
            explicit_sign = True
        elif marker == "debit":
            credit, explicit_sign = False, True
        else:
            credit = {"credits": True, "debits": False}.get(raw.section or "")
            explicit_sign = False
        row = InvoiceRow(
            date=when,
            amount=raw.money.amount,
            row=classify_row(
                raw.description,
                credit=credit,
                explicit=explicit_sign,
                locale=locale,
                categories=suggester,
            ),
            page=raw.line.page,
        )
        (payments if row.is_payment else rows).append(row)

    if period is None and closing is not None:
        regular = [
            r.date
            for r in rows
            if r.row.installment_number is None and r.date <= closing
        ]
        if regular:
            period = (min(regular), closing)

    totals: List[Decimal] = list(labels.get("total_due", []))
    reconciliation = best_reconciliation(
        [r.amount for r in rows if not r.row.credit],
        [r.amount for r in rows if r.row.credit],
        [r.amount for r in payments],
        totals,
        list(labels.get("opening_balance", [])),
        next(iter(labels.get("payments_total", [])), None),
    )
    if not totals:
        warnings.append("No invoice total was found in the invoice text.")
    if scan.unparsed_line_count:
        warnings.append(
            f"{scan.unparsed_line_count} line(s) start with a date but could "
            "not be read as transactions."
        )
    if scan.skipped_future_rows:
        warnings.append(
            f"{scan.skipped_future_rows} future installment row(s) were "
            "left out: they belong to later invoices."
        )

    min_values = labels.get("min_payment", [])
    return ParsedInvoice(
        method="rules",
        language=locale.code,
        total_due=reconciliation.declared_total,
        due_date=due,
        period=period,
        min_payment=abs(min_values[0]) if min_values else None,
        rows=rows,
        payments=payments,
        reconciliation=reconciliation,
        warnings=warnings,
        stats=scan.stats(),
    )
