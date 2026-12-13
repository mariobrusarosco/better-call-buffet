"""Suggest a vendor and a category for each import row.

For each row, the first source with an answer wins:

1. vendor_rule: the vendor's usual category, set by the user.
2. vendor_history: what the user chose for this vendor before.
3. type_mapping: the category the row's type (or its family) goes to.
4. ai: every other row is sent to the AI, whole (money in or out, amount, the
   bank's text). It recommends one of the user's categories, or a new one for
   the user to approve, with its own confidence.

The first three replay what the user already decided, so they win when they
have an answer. The AI covers everything else, including a fresh account with
no categories: high and medium recommendations are suggested like any other,
low ones wait in "Needs you" (ADR 016).
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Set, Tuple, cast
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.domains.categories.models import Category
from app.domains.categories.repository import CategoryRepository
from app.domains.categories.service import category_fits
from app.domains.classification.clean_text import fold
from app.domains.classification.models import ClassificationEvent
from app.domains.classification.repository import ClassificationRepository
from app.domains.classification.schemas import (
    CategorySuggestion,
    Confidence,
    Section,
    Source,
    SuggestionRowIn,
    SuggestionRowOut,
    SuggestionsRequest,
    SuggestionsResponse,
    Understanding,
    VendorSuggestion,
)
from app.domains.classification.taxonomy import TYPES_BY_KEY, family_of
from app.domains.classification.understanding import RowReader, RowUnderstanding
from app.domains.classification.vendor_match import VendorMatch, VendorMatcher
from app.domains.transactions.models import Transaction
from app.domains.vendors.models import Vendor

# Accepted vendor-rule suggestions in a row before offering autopilot
AUTOPILOT_STREAK = 3
AI_BATCH_SIZE = 50


@dataclass
class _Pick:
    category: Optional[Category] = None
    source: Optional[Source] = None
    confidence: Optional[Confidence] = None
    reason: Optional[str] = None
    # A new category the AI recommends, for the user to approve
    proposed_name: Optional[str] = None
    proposed_kind: Optional[Literal["expense", "income"]] = None
    proposed_group: Optional[str] = None

    @property
    def has_category(self) -> bool:
        return bool(self.category or self.proposed_name)


# What an AI writes when it means "nothing"
_EMPTY_ANSWERS = {"", "null", "none", "n a", "unknown", "nenhum", "nenhuma"}


def _answer(value: Optional[str], limit: int = 100) -> Optional[str]:
    text = (value or "").strip()
    return None if fold(text) in _EMPTY_ANSWERS else text[:limit]


def _is_not_spending(row: SuggestionRowIn, reading: RowUnderstanding) -> bool:
    # Money moved, not spent: transfers, investments, card bill payments
    if row.movement_type in ("transfer", "investment") or (row.kind or "") == "payment":
        return True
    family = family_of(reading.type_key) if reading.type_key else None
    return bool(
        family and family.kind == "none" and reading.type_key != "sent_to_person"
    )


def _type_label(key: str) -> str:
    type_ = TYPES_BY_KEY.get(key)
    if type_:
        return type_.label_en
    family = family_of(key)
    return family.label_en if family else key


class SuggestionService:
    def __init__(
        self,
        db: Session,
        ai_client: Optional[DeprecatedAIClient] = None,
        ai_enabled: bool = True,
        use_cache: bool = True,
        remember: bool = True,
        ai_model: Optional[str] = None,
    ):
        self.db = db
        self.ai_client = ai_client if ai_enabled else None
        self.use_cache = use_cache
        self.remember = remember
        # None: the AI client's own model
        self.ai_model = ai_model

    async def suggest(
        self, request: SuggestionsRequest, user_id: UUID
    ) -> SuggestionsResponse:
        rows = request.rows
        readings = await RowReader(
            self.db,
            self.ai_client,
            use_cache=self.use_cache,
            remember=self.remember,
            model=self.ai_model,
        ).read([row.description for row in rows])
        matcher = VendorMatcher(self.db, user_id)
        matches = [matcher.match(reading) for reading in readings]

        categories = {
            cast(UUID, c.id): c
            for c in CategoryRepository(self.db).list_categories(user_id)
        }
        mappings = {
            cast(str, m.taxonomy_key): cast(UUID, m.category_id)
            for m in ClassificationRepository(self.db).list_mappings(user_id)
        }
        vendor_ids = {cast(UUID, m.vendor.id) for m in matches if m.vendor}
        history = self._history(user_id, vendor_ids)
        streaks = self._accepted_streaks(user_id, vendor_ids)

        picks: List[_Pick] = []
        not_spending: List[bool] = []
        for row, reading, match in zip(rows, readings, matches):
            skip = _is_not_spending(row, reading)
            not_spending.append(skip)
            picks.append(
                _Pick()
                if skip
                else self._rule_pick(row, reading, match, categories, mappings, history)
            )

        if self.ai_client:
            await self._ai_recommendations(
                user_id, rows, readings, picks, not_spending, categories
            )

        out = []
        for row, reading, match, pick, skip in zip(
            rows, readings, matches, picks, not_spending
        ):
            vendor = match.vendor
            section = self._section(reading, vendor, pick, skip)
            offer = bool(
                vendor
                and not vendor.autopilot
                and pick.source == "vendor_rule"
                and streaks.get(cast(UUID, vendor.id), False)
            )
            cleaned = reading.cleaned
            out.append(
                SuggestionRowOut(
                    key=row.key,
                    understanding=Understanding(
                        clean_text=cleaned.text,
                        vendor_name=reading.vendor_name,
                        type_key=reading.type_key,
                        payment_method=cleaned.payment_method,
                        marketplace=cleaned.marketplace,
                        seller=cleaned.seller,
                        counterparty=cleaned.counterparty,
                        special=cleaned.special,
                    ),
                    vendor=VendorSuggestion(
                        id=cast(UUID, vendor.id) if vendor else None,
                        name=cast(str, vendor.name) if vendor else match.proposed_name,
                        proposed_name=match.proposed_name,
                        match=match.match,
                    ),
                    category=CategorySuggestion(
                        id=cast(UUID, pick.category.id) if pick.category else None,
                        source=pick.source,
                        confidence=pick.confidence,
                        reason=pick.reason,
                        proposed_name=pick.proposed_name,
                        proposed_kind=pick.proposed_kind,
                        proposed_group=pick.proposed_group,
                    ),
                    section=section,
                    offer_autopilot=offer,
                )
            )
        return SuggestionsResponse(rows=out)

    def _rule_pick(
        self,
        row: SuggestionRowIn,
        reading: RowUnderstanding,
        match: VendorMatch,
        categories: Dict[UUID, Category],
        mappings: Dict[str, UUID],
        history: Dict[UUID, List[Tuple[UUID, int]]],
    ) -> _Pick:
        def fitting(category_id: Optional[UUID]) -> Optional[Category]:
            category = categories.get(category_id) if category_id else None
            if category and category_fits(cast(str, category.kind), row.movement_type):
                return category
            return None

        vendor = match.vendor
        if vendor:
            name = cast(str, vendor.name)
            usual = fitting(cast(Optional[UUID], vendor.usual_category_id))
            if usual:
                return _Pick(usual, "vendor_rule", "high", f"{name}'s usual category")

            counts = history.get(cast(UUID, vendor.id), [])
            total = sum(count for _, count in counts)
            for category_id, count in counts:
                category = fitting(category_id)
                if not category:
                    continue
                share = count / total
                if count >= 3 and share >= 0.8:
                    confidence: Confidence = "high"
                elif count >= 2 and share >= 0.6:
                    confidence = "medium"
                else:
                    break
                return _Pick(
                    category,
                    "vendor_history",
                    confidence,
                    f"You put {name} under {category.name} {count} of {total} times",
                )

        key = reading.type_key
        type_ = TYPES_BY_KEY.get(key) if key else None
        if key and not (type_ and type_.ambiguous):
            family = family_of(key)
            for mapped_key in (key, family.key if family else None):
                category = fitting(mappings.get(mapped_key)) if mapped_key else None
                if not category:
                    continue
                levels: Dict[str, Confidence] = {"text": "high", "keywords": "low"}
                confidence = levels.get(reading.source or "", "medium")
                return _Pick(
                    category,
                    "type_mapping",
                    confidence,
                    f"{_type_label(key)} goes to {category.name}",
                )
        return _Pick()

    async def _ai_recommendations(
        self,
        user_id: UUID,
        rows: List[SuggestionRowIn],
        readings: List[RowUnderstanding],
        picks: List[_Pick],
        not_spending: List[bool],
        categories: Dict[UUID, Category],
    ) -> None:
        """The AI recommends a category for every row the user's own rules left
        open: one of theirs when it fits, else a new one to approve."""
        assert self.ai_client is not None
        indexes = [
            i
            for i, (row, pick) in enumerate(zip(rows, picks))
            if not pick.has_category
            and not not_spending[i]
            and row.movement_type in ("expense", "income")
        ]
        if not indexes:
            return

        groups = {
            cast(UUID, g.id): cast(str, g.name)
            for g in CategoryRepository(self.db).list_groups(user_id)
        }
        by_name = {fold(cast(str, c.name)): c for c in categories.values()}

        def describe(category: Category) -> str:
            group = groups.get(cast(UUID, category.group_id))
            in_group = f", in {group}" if group else ""
            return f"{category.name} ({category.kind}{in_group})"

        listed = sorted(describe(c) for c in categories.values())
        # One spelling and one kind per new name, so the user approves it once
        proposals: Dict[str, Tuple[str, Literal["expense", "income"]]] = {}

        for start in range(0, len(indexes), AI_BATCH_SIZE):
            batch = indexes[start : start + AI_BATCH_SIZE]  # noqa: E203
            lines = [self._ai_line(rows[i], readings[i]) for i in batch]
            response = await self.ai_client.recommend_categories(
                lines, listed, model=self.ai_model
            )
            if not response.success:
                continue
            for answer in response.recommendations:
                if not 0 <= answer.index < len(batch):
                    continue
                name = _answer(answer.category, limit=50)
                if not name:
                    continue
                i = batch[answer.index]
                row = rows[i]
                reason = _answer(answer.reason, limit=200)
                existing = by_name.get(fold(name))
                if existing is not None:
                    # A name the user has but that doesn't fit the row is dropped:
                    # it can't be proposed again, names are unique
                    if category_fits(cast(str, existing.kind), row.movement_type):
                        picks[i] = _Pick(
                            existing,
                            "ai",
                            answer.confidence,
                            reason or f"Looks like {existing.name}",
                        )
                    continue
                kind: Literal["expense", "income"] = (
                    "income" if row.movement_type == "income" else "expense"
                )
                spelling, proposed_kind = proposals.setdefault(fold(name), (name, kind))
                if proposed_kind != kind:
                    continue
                picks[i] = _Pick(
                    source="ai",
                    confidence=answer.confidence,
                    reason=reason or f"A new category: {spelling}",
                    proposed_name=spelling,
                    proposed_kind=kind,
                    proposed_group=_answer(answer.group, limit=50),
                )

    @staticmethod
    def _ai_line(row: SuggestionRowIn, reading: RowUnderstanding) -> str:
        cleaned = reading.cleaned
        direction = "money in" if row.movement_type == "income" else "money out"
        parts = [direction, f"{row.amount:.2f}", row.description.strip()]
        if row.kind:
            parts.append(f"row kind: {row.kind}")
        if cleaned.seller and cleaned.marketplace:
            parts.append(f"seller {cleaned.seller} on {cleaned.marketplace}")
        if reading.type_key:
            parts.append(f"reads as {_type_label(reading.type_key)}")
        return " | ".join(parts)

    @staticmethod
    def _section(
        reading: RowUnderstanding,
        vendor: Optional[Vendor],
        pick: _Pick,
        not_spending: bool,
    ) -> Section:
        if not_spending:
            return "not_spending"
        if not pick.has_category or pick.confidence == "low":
            return "needs_you"
        # Money to or from a person is the user's call, unless the AI saw what
        # it is (the text rules also take a business with no CNPJ for a person)
        if reading.cleaned.counterparty == "person" and pick.source != "ai":
            return "needs_you"
        if vendor is not None and vendor.autopilot and pick.source == "vendor_rule":
            return "auto_filled"
        return "suggested"

    def _history(
        self, user_id: UUID, vendor_ids: Set[UUID]
    ) -> Dict[UUID, List[Tuple[UUID, int]]]:
        """Each vendor's categories on the user's transactions, most used first."""
        if not vendor_ids:
            return {}
        rows = (
            self.db.query(Transaction.vendor_id, Transaction.category_id, func.count())
            .filter(
                Transaction.user_id == user_id,
                Transaction.vendor_id.in_(vendor_ids),
                Transaction.category_id.isnot(None),
                Transaction.is_deleted.isnot(True),
            )
            .group_by(Transaction.vendor_id, Transaction.category_id)
            .all()
        )
        history: Dict[UUID, List[Tuple[UUID, int]]] = defaultdict(list)
        for vendor_id, category_id, count in rows:
            history[vendor_id].append((category_id, count))
        for counts in history.values():
            counts.sort(key=lambda pair: pair[1], reverse=True)
        return history

    def _accepted_streaks(
        self, user_id: UUID, vendor_ids: Set[UUID]
    ) -> Dict[UUID, bool]:
        """Vendors whose last few usual-category suggestions were all kept."""
        streaks: Dict[UUID, bool] = {}
        for vendor_id in vendor_ids:
            last = (
                self.db.query(ClassificationEvent.source, ClassificationEvent.outcome)
                .filter(
                    ClassificationEvent.user_id == user_id,
                    ClassificationEvent.vendor_id == vendor_id,
                )
                .order_by(ClassificationEvent.created_at.desc())
                .limit(AUTOPILOT_STREAK)
                .all()
            )
            streaks[vendor_id] = len(last) == AUTOPILOT_STREAK and all(
                source == "vendor_rule" and outcome == "accepted"
                for source, outcome in last
            )
        return streaks
