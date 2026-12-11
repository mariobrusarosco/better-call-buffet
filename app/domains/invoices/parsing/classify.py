"""What an invoice row is: its kind, movement type, installment and category."""

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, Optional, Sequence, Tuple

from .locales import (
    CATEGORY_KEYWORDS,
    CATEGORY_SYNONYMS,
    KIND_PATTERNS,
    LOCALES,
    InvoiceLocale,
)
from .text import fold, phrase_pattern

CREDIT_KINDS = ("refund", "cashback", "payment", "credit")
CHARGE_KINDS = ("fee", "interest", "tax")

_CARD = re.compile(
    r"(?:[•●∙·*xX]{2,}\s?|\bfinal\s+|\bcart[aã]o\s+(?:final\s+)?)(\d{4})\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _kind_regexes() -> Dict[str, "re.Pattern[str]"]:
    return {
        kind: re.compile("|".join(patterns)) for kind, patterns in KIND_PATTERNS.items()
    }


@lru_cache(maxsize=1)
def _category_regexes() -> Dict[str, "re.Pattern[str]"]:
    return {
        key: re.compile(
            r"(?<![a-z0-9])(?:"
            + "|".join(
                phrase_pattern(word) for word in sorted(words, key=len, reverse=True)
            )
            + r")(?![a-z])"
        )
        for key, words in CATEGORY_KEYWORDS.items()
    }


@dataclass(frozen=True)
class RowClassification:
    kind: str
    movement_type: str  # "expense" | "income" | "transfer"
    description: str
    card_last4: Optional[str] = None
    installment_number: Optional[int] = None
    installment_total: Optional[int] = None
    category: Optional[str] = None
    category_key: Optional[str] = None
    category_source: Optional[str] = None

    @property
    def credit(self) -> bool:
        return self.kind in CREDIT_KINDS


def split_card(description: str) -> Tuple[str, Optional[str]]:
    """Remove a card marker ("•••• 1234", "final 1234") from a description."""
    match = _CARD.search(description)
    if not match:
        return description.strip(), None
    cleaned = (description[: match.start()] + " " + description[match.end() :]).strip()
    return re.sub(r"\s+", " ", cleaned).strip(" -"), match[1]


def find_installment(
    folded: str, locale: InvoiceLocale
) -> Tuple[Optional[int], Optional[int]]:
    for pattern in locale.installment_patterns:
        match = re.search(pattern, folded)
        if match:
            number, total = int(match[1]), int(match[2])
            if 1 <= number <= total <= 99 and total >= 2:
                return number, total
    return None, None


def category_key_for(folded: str) -> Optional[str]:
    """The category whose keyword covers the longest part of the text."""
    best: Tuple[int, Optional[str]] = (0, None)
    for key, regex in _category_regexes().items():
        for match in regex.finditer(folded):
            length = match.end() - match.start()
            if length > best[0]:
                best = (length, key)
    return best[1]


class CategorySuggester:
    """Suggest a category, preferring the user's own tags.

    The rule category ("food", "transport", ...) is mapped onto a user tag with
    the same meaning in any supported language ("Alimentação", "Food"). A tag
    named after the merchant ("Netflix") also wins. Otherwise the built-in
    category name in the invoice language is suggested.
    """

    def __init__(self, locale: InvoiceLocale, user_categories: Sequence[str] = ()):
        self.locale = locale
        self.user = [
            (name.strip(), fold(name).strip())
            for name in user_categories
            if name and name.strip()
        ]
        self._by_key: Dict[str, str] = {}
        for key in CATEGORY_SYNONYMS:
            names = set(CATEGORY_SYNONYMS[key])
            names.update(
                fold(other.category_labels[key])
                for other in LOCALES.values()
                if key in other.category_labels
            )
            for original, folded in self.user:
                if folded in names:
                    self._by_key[key] = original
                    break
        self._direct = [
            (original, re.compile(rf"(?<![a-z0-9]){phrase_pattern(folded)}(?![a-z])"))
            for original, folded in self.user
            if len(folded) >= 4
        ]

    def user_category(self, name: Optional[str]) -> Optional[str]:
        """The user's tag spelled like ``name``, if they have one."""
        if not name:
            return None
        folded = fold(name).strip()
        for original, candidate in self.user:
            if candidate == folded:
                return original
        return None

    def suggest(
        self, folded_description: str, kind: str
    ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """(category, category_key, source) for one row."""
        if kind == "payment":
            return None, None, None
        key = "fees" if kind in CHARGE_KINDS else category_key_for(folded_description)
        if key and key in self._by_key:
            return self._by_key[key], key, "user_tag"
        for original, regex in self._direct:
            if regex.search(folded_description):
                return original, key, "user_tag"
        if key:
            return self.locale.category_labels.get(key), key, "rule"
        return None, None, None


def _matches(kind: str, folded: str) -> bool:
    regex = _kind_regexes().get(kind)
    return bool(regex and regex.search(folded))


def classify_row(
    description: str,
    *,
    credit: Optional[bool],
    explicit: bool,
    locale: InvoiceLocale,
    categories: CategorySuggester,
) -> RowClassification:
    """Classify one row.

    ``credit``: what the document says about the sign (None when it says
    nothing). ``explicit``: the sign was printed (or decided by the AI), so
    words in the description must not flip it. Unsigned rows are debits unless
    their section or a strong refund word ("estorno", "refund") says otherwise.
    """
    text, card = split_card(description)
    folded = fold(text)
    strong_refund = _matches("refund_strong", folded)
    if credit is None:
        credit = strong_refund or _matches("cashback", folded)
    elif not credit and not explicit and strong_refund:
        credit = True

    if credit:
        if strong_refund or _matches("refund", folded):
            kind = "refund"
        elif _matches("cashback", folded):
            kind = "cashback"
        elif _matches("payment", folded):
            kind = "payment"
        else:
            kind = "credit"
        movement = "transfer" if kind == "payment" else "income"
    else:
        kind = next(
            (name for name in ("interest", "tax", "fee") if _matches(name, folded)),
            "purchase",
        )
        movement = "expense"

    number, total = find_installment(folded, locale)
    category, key, source = categories.suggest(folded, kind)
    return RowClassification(
        kind=kind,
        movement_type=movement,
        description=text,
        card_last4=card,
        installment_number=number,
        installment_total=total,
        category=category,
        category_key=key,
        category_source=source,
    )


def classification_from_ai(
    description: str,
    *,
    movement_type: Optional[str],
    kind: Optional[str],
    negative: bool,
    is_payment: bool,
    category: Optional[str],
    installment: Tuple[Optional[int], Optional[int]],
    locale: InvoiceLocale,
    categories: CategorySuggester,
) -> RowClassification:
    """Classify an AI row, keeping its judgment and checking it with the rules."""
    if is_payment or kind == "payment":
        credit: Optional[bool] = True
    elif kind in CREDIT_KINDS or movement_type == "income" or negative:
        credit = True
    else:
        credit = False
    row = classify_row(
        description,
        credit=credit,
        explicit=True,
        locale=locale,
        categories=categories,
    )
    if is_payment and row.kind != "payment":
        row = _replace(row, kind="payment", movement_type="transfer")
    elif kind in ("refund", "cashback", "credit") and row.kind == "credit":
        row = _replace(row, kind=kind)
    elif kind in CHARGE_KINDS and row.kind == "purchase":
        row = _replace(row, kind=kind)

    number, total = installment
    if row.installment_number is None and number and total and 1 <= number <= total:
        row = _replace(row, installment_number=number, installment_total=total)

    # A rule match on the user's own tags wins; then the AI's pick if it is one
    # of the user's tags; then the rule category; then the AI's free text.
    if row.category_source != "user_tag" and row.kind != "payment":
        user = categories.user_category(category)
        if user:
            row = _replace(row, category=user, category_source="user_tag")
        elif row.category is None and category:
            row = _replace(row, category=category.strip(), category_source="ai")
    return row


def _replace(row: RowClassification, **changes: object) -> RowClassification:
    values = dict(row.__dict__)
    values.update(changes)
    return RowClassification(**values)  # type: ignore[arg-type]
