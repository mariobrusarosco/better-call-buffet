"""Money and date tokens in the formats banks commonly print.

Every pattern here runs on folded text (see ``text.fold``): lowercase, no
accents, same indices as the original line.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Callable, Iterable, List, Mapping, Optional

from .text import fold

CURRENCY = r"r\$|us\$|u\$|\$|€|£|brl|usd|eur|gbp"
# 1.234,56 / 1,234.56 / 1234,56 / 1234.56 — always two decimals.
NUMBER = r"(?:\d{1,3}(?:[.,]\d{3})+|\d+)[.,]\d{2}"

Group = Callable[[str], str]


def _group(named: bool) -> Group:
    return (lambda name: f"?P<{name}>") if named else (lambda name: "?:")


def money_pattern(named: bool = True) -> str:
    g = _group(named)
    return (
        r"(?<![\w.,/])"
        rf"({g('lead')}[-+]\s?)?"  # -R$ 5,00
        rf"({g('cur')}{CURRENCY})?\s?"
        rf"({g('inner')}[-+]\s?)?"  # R$ -5,00
        rf"({g('open')}\()?"  # (5,00)
        rf"({g('num')}{NUMBER})"
        rf"({g('close')}\))?"
        r"(?!\d)(?!\s?%)"  # not a percentage
        rf"(?:({g('dash')}-)(?![\w])|\s?({g('mark')}cr|c|d|db)(?![\w]))?"  # 5,00- / 5,00 C
    )


MONEY = re.compile(money_pattern())


@dataclass(frozen=True)
class MoneyToken:
    start: int
    end: int
    amount: Decimal  # always unsigned
    # How the document marked the value: "minus" (-, parentheses, trailing -),
    # "plus" (+), "credit" (C/CR) or "debit" (D/DB). None when unmarked.
    marker: Optional[str]

    @property
    def signed(self) -> Decimal:
        return -self.amount if self.marker in ("minus", "credit") else self.amount


def parse_number(number: str) -> Decimal:
    """Parse a NUMBER match: the last separator is always the decimal one."""
    integer = re.sub(r"[.,]", "", number[:-3])
    return Decimal(f"{integer or '0'}.{number[-2:]}")


def money_token(match: "re.Match[str]", offset: int = 0) -> MoneyToken:
    lead = (match["lead"] or "").strip()
    inner = (match["inner"] or "").strip()
    marker: Optional[str] = None
    if "-" in (lead, inner) or (match["open"] and match["close"]) or match["dash"]:
        marker = "minus"
    elif "+" in (lead, inner):
        marker = "plus"
    elif match["mark"] in ("c", "cr"):
        marker = "credit"
    elif match["mark"] in ("d", "db"):
        marker = "debit"
    return MoneyToken(
        start=match.start() + offset,
        end=match.end() + offset,
        amount=parse_number(match["num"]),
        marker=marker,
    )


def find_money(
    folded: str, start: int = 0, end: Optional[int] = None
) -> List[MoneyToken]:
    segment = folded[start:end]
    return [money_token(match, start) for match in MONEY.finditer(segment)]


def to_decimal(value: object) -> Optional[Decimal]:
    """Signed amount from any common money spelling, or None."""
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value)).quantize(Decimal("0.01"))
        except InvalidOperation:
            return None
    text = fold(str(value).strip())
    if not text:
        return None
    tokens = find_money(text)
    if tokens:
        return tokens[0].signed
    try:
        number = Decimal(text.replace(",", "."))
    except InvalidOperation:
        return None
    return number.quantize(Decimal("0.01")) if number.is_finite() else None


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DateToken:
    start: int
    end: int
    first: int  # day for textual dates; first number for numeric ones
    second: int  # month for textual dates; second number for numeric ones
    year: Optional[int]
    textual: bool

    @property
    def has_year(self) -> bool:
        return self.year is not None


def _numeric(g: Group) -> str:
    return (
        rf"(?<![\d.,/])({g('na')}\d{{1,2}})[/-]({g('nb')}\d{{1,2}})"
        rf"(?:[/-]({g('ny')}\d{{4}}|\d{{2}}))?(?![\d/])"
        rf"|(?<![\d.,/])({g('da')}\d{{1,2}})\.({g('db')}\d{{1,2}})"
        rf"\.({g('dy')}\d{{4}}|\d{{2}})(?![\d.])"
    )


def _textual(g: Group, months: Iterable[str], month_first: bool) -> str:
    names = "|".join(sorted((re.escape(m) for m in months), key=len, reverse=True))
    year = r"(?:19|20)\d{2}"
    pattern = (
        rf"(?<![\w])({g('td')}\d{{1,2}})(?:\s?de)?[\s/-]?({g('tm')}{names})\.?"
        rf"(?:(?:\s?de)?[\s/-]?({g('ty')}{year}))?(?![a-z])"
    )
    if month_first:
        pattern += (
            rf"|(?<![\w])({g('fm')}{names})\.?\s({g('fd')}\d{{1,2}})"
            rf"(?:,?\s({g('fy')}{year}))?(?![\w])"
        )
    return pattern


def date_pattern(months: Mapping[str, int], month_first: bool, named: bool) -> str:
    g = _group(named)
    return f"{_numeric(g)}|{_textual(g, months, month_first)}"


@lru_cache(maxsize=16)
def _date_regex(months: tuple, month_first: bool) -> "re.Pattern[str]":
    return re.compile(date_pattern(dict(months), month_first, named=True))


def _year(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    year = int(value)
    return year + 2000 if year < 100 else year


def find_dates(
    folded: str, months: Mapping[str, int], month_first: bool
) -> List[DateToken]:
    regex = _date_regex(tuple(sorted(months.items())), month_first)
    tokens = []
    for match in regex.finditer(folded):
        if match["na"]:
            first, second, year, textual = (
                int(match["na"]),
                int(match["nb"]),
                _year(match["ny"]),
                False,
            )
        elif match["da"]:
            first, second, year, textual = (
                int(match["da"]),
                int(match["db"]),
                _year(match["dy"]),
                False,
            )
        elif match["td"]:
            first, second, year, textual = (
                int(match["td"]),
                months[match["tm"]],
                _year(match["ty"]),
                True,
            )
        else:
            first, second, year, textual = (
                int(match["fd"]),
                months[match["fm"]],
                _year(match["fy"]),
                True,
            )
        tokens.append(
            DateToken(match.start(), match.end(), first, second, year, textual)
        )
    return tokens


def infer_day_first(tokens: Iterable[DateToken], default: bool) -> bool:
    """Decide DD/MM vs MM/DD from numbers that only fit one of them."""
    day_first = month_first = 0
    for token in tokens:
        if token.textual:
            continue
        if token.first > 12 >= token.second:
            day_first += 1
        elif token.second > 12 >= token.first:
            month_first += 1
    if day_first and not month_first:
        return True
    if month_first and not day_first:
        return False
    return default


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def resolve_date(
    token: DateToken, day_first: bool, anchor: date, mode: str = "past"
) -> Optional[date]:
    """Turn a token into a date, inferring a missing year from ``anchor``.

    ``past``: the latest date not after the anchor (plus a week of slack) —
    invoice rows happen before the invoice is due.
    ``nearest``: the date closest to the anchor, for summary dates.
    """
    if token.textual or day_first:
        day, month = token.first, token.second
    else:
        month, day = token.first, token.second
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    if token.year is not None:
        return _safe_date(token.year, month, day)
    candidates = [
        value
        for value in (
            _safe_date(year, month, day)
            for year in (anchor.year - 1, anchor.year, anchor.year + 1)
        )
        if value is not None
    ]
    if not candidates:
        return None
    if mode == "nearest":
        return min(candidates, key=lambda value: abs(value - anchor))
    limit = anchor + timedelta(days=7)
    past = [value for value in candidates if value <= limit]
    return max(past) if past else min(candidates)


ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def parse_any_date(
    value: object,
    months: Mapping[str, int],
    month_first: bool,
    day_first: bool,
    anchor: date,
) -> Optional[date]:
    """Date from an AI answer: ISO first, then any printed format."""
    text = str(value or "").strip()
    if not text:
        return None
    iso = ISO_DATE.search(text)
    if iso:
        return _safe_date(int(iso[1]), int(iso[2]), int(iso[3]))
    tokens = find_dates(fold(text), months, month_first)
    return resolve_date(tokens[0], day_first, anchor) if tokens else None
