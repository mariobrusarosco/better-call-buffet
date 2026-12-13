"""Run the generic rules, fall back to AI when they cannot explain the total."""

import logging
from datetime import date
from decimal import Decimal
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence

from .classify import CategorySuggester, classification_from_ai
from .extraction import ExtractedDocument, InvoiceParsingError
from .locales import get_locale, resolve_language
from .model import InvoiceRow, ParsedInvoice
from .reconcile import best_reconciliation
from .rules import parse_with_rules
from .text import fold
from .tokens import ISO_DATE, find_dates, parse_any_date, to_decimal

logger = logging.getLogger(__name__)

# (page-labelled text, language, user category names) -> CreditCardInvoiceData dict
AIInvoiceParser = Callable[[str, str, List[str]], Awaitable[Mapping[str, Any]]]

MAX_TAGS = 20


def _int(value: Any) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def parse_ai_payload(
    payload: Mapping[str, Any],
    language: str,
    categories: Sequence[str] = (),
    reference: Optional[ParsedInvoice] = None,
    today: Optional[date] = None,
) -> ParsedInvoice:
    """Normalize an AI answer and classify it with the same rules."""
    locale = get_locale(language)
    suggester = CategorySuggester(locale, categories)
    warnings: List[str] = []
    fallback = (reference.due_date if reference else None) or today or date.today()

    def when(value: Any, anchor: date) -> Optional[date]:
        return parse_any_date(
            value, locale.months, locale.month_first_text, locale.day_first, anchor
        )

    due = when(payload.get("due_date"), fallback)
    anchor = due or fallback

    rows: List[InvoiceRow] = []
    payments: List[InvoiceRow] = []
    skipped = 0
    for items, is_payment in (
        (payload.get("transactions") or [], False),
        (payload.get("payments") or [], True),
    ):
        for item in items:
            amount = to_decimal(item.get("amount"))
            row_date = when(item.get("date"), anchor)
            description = str(item.get("description") or "").strip()
            if amount is None or row_date is None or not description:
                skipped += 1
                continue
            classification = classification_from_ai(
                description,
                movement_type=str(item.get("movement_type") or "").lower() or None,
                kind=item.get("kind"),
                negative=amount < 0,
                is_payment=is_payment,
                category=item.get("category"),
                installment=(
                    _int(item.get("installment_number")),
                    _int(item.get("installment_total")),
                ),
                locale=locale,
                categories=suggester,
            )
            row = InvoiceRow(
                date=row_date,
                amount=abs(amount),
                row=classification,
                tags=[str(tag) for tag in (item.get("tags") or [])][:MAX_TAGS],
            )
            (payments if row.is_payment else rows).append(row)
    if skipped:
        warnings.append(
            f"{skipped} AI row(s) without a readable date, amount or description "
            "were left out."
        )

    period = None
    period_text = str(payload.get("period") or "")
    iso = ISO_DATE.findall(period_text)
    if len(iso) >= 2:
        start, end = (when("-".join(parts), anchor) for parts in iso[:2])
        period = (start, end) if start and end and start <= end else None
    else:
        tokens = find_dates(fold(period_text), locale.months, locale.month_first_text)
        if len(tokens) >= 2:
            end = when(period_text[tokens[1].start : tokens[1].end], anchor)
            start = when(period_text[tokens[0].start : tokens[0].end], end or anchor)
            period = (start, end) if start and end and start <= end else None

    total = to_decimal(payload.get("total_due"))
    opening = to_decimal(payload.get("opening_balance"))
    reconciliation = best_reconciliation(
        [r.amount for r in rows if not r.row.credit],
        [r.amount for r in rows if r.row.credit],
        [r.amount for r in payments],
        [total] if total is not None else [],
        [opening] if opening is not None else [],
    )
    minimum = to_decimal(payload.get("min_payment"))
    next_due = payload.get("next_due_info") or None
    return ParsedInvoice(
        method="ai",
        language=locale.code,
        total_due=total,
        due_date=due,
        period=period,
        min_payment=abs(minimum) if minimum is not None else None,
        rows=rows,
        payments=payments,
        installment_options=[
            dict(option) for option in (payload.get("installment_options") or [])
        ],
        next_due_info=dict(next_due) if next_due else None,
        reconciliation=reconciliation,
        warnings=warnings,
    )


def _rank(parsed: ParsedInvoice) -> tuple:
    difference = parsed.difference
    return (
        not parsed.usable,
        not parsed.reconciled,
        abs(difference) if difference is not None else Decimal("Infinity"),
        -len(parsed.rows),
    )


def _choose(rules: ParsedInvoice, ai: ParsedInvoice) -> ParsedInvoice:
    """Keep whichever parse explains the total best; rules win ties."""
    chosen, other = (ai, rules) if _rank(ai) < _rank(rules) else (rules, ai)
    # Summary fields one source missed can come from the other.
    chosen.min_payment = (
        chosen.min_payment if chosen.min_payment is not None else other.min_payment
    )
    chosen.period = chosen.period or other.period
    chosen.installment_options = chosen.installment_options or other.installment_options
    chosen.next_due_info = chosen.next_due_info or other.next_due_info
    chosen.stats.setdefault("alternative", _summary(other))
    return chosen


def _summary(parsed: ParsedInvoice) -> Dict[str, Any]:
    difference = parsed.difference
    return dict(
        method=parsed.method,
        transaction_count=len(parsed.rows),
        reconciled=parsed.reconciled,
        difference=None if difference is None else f"{difference:.2f}",
    )


async def parse_invoice(
    document: ExtractedDocument,
    *,
    language: str = "auto",
    categories: Sequence[str] = (),
    ai_parser: Optional[AIInvoiceParser] = None,
) -> Dict[str, Any]:
    """Parse an invoice into a ``CreditCardRawInvoice`` payload.

    1. The generic rules read summary fields and rows. If the rows add up to
       the declared total, that is the answer: no AI call.
    2. Otherwise the AI reads the whole page-labelled text. Its rows go
       through the same normalization and classification.
    3. The parse that explains the total best wins. An unreconciled result is
       still returned, with warnings, so the user can review it.
    """
    code = resolve_language(language, document.pages)
    categories = [name for name in categories if name and name.strip()]
    chosen = parse_with_rules(document, code, categories)

    if not (chosen.usable and chosen.reconciled):
        if ai_parser is None:
            if not chosen.usable:
                raise InvoiceParsingError(
                    "Could not find the invoice's "
                    + ", ".join(chosen.missing())
                    + " and AI parsing is not configured."
                )
        else:
            try:
                payload = await ai_parser(
                    document.labelled_text, code, list(categories)
                )
                ai = parse_ai_payload(payload, code, categories, reference=chosen)
            except Exception as exc:
                logger.warning("AI invoice parsing failed: %s", exc)
                if not chosen.usable:
                    raise InvoiceParsingError(
                        "Could not find the invoice's "
                        + ", ".join(chosen.missing())
                        + f", and AI parsing failed: {exc}"
                    ) from exc
                chosen.warnings.append(f"AI parsing was tried and failed: {exc}")
            else:
                chosen = _choose(chosen, ai)

    if not chosen.usable:
        raise InvoiceParsingError(
            "Could not find the invoice's " + ", ".join(chosen.missing()) + "."
        )
    if not chosen.reconciled and chosen.reconciliation:
        audit = chosen.reconciliation
        chosen.warnings.append(
            f"The rows add up to {audit.calculated_total:.2f} but the invoice "
            f"declares {audit.declared_total:.2f} (difference "
            f"{audit.difference:.2f}). Review before saving."
        )
    chosen.warnings[:0] = document.warnings
    return chosen.to_raw_invoice(page_count=len(document.pages))
