"""Suggest a vendor and a category for each import row (ADR 016).

The AI decides, with the user's own data in front of it:

- every row of the import, in one call;
- with each row, the user's most similar saved transactions (found by
  embedding), with the category and vendor the user saved them with;
- the user's categories, vendors and cards.

It answers each row's vendor, category (one of the user's, or a new one the
user approves), what kind of money it is, its confidence and why.

Code checks the answers and applies what the user set explicitly: a vendor's
usual category ("Always for Uber") wins, and fills itself in on autopilot.
Transfers and investments take no category: they go to "Not spending" without
asking. With the AI off or failing, rows wait in "Needs you".
"""

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional, Sequence, Set, Tuple, cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.core.ai.models.responses import RowClassification, TokenUsage
from app.domains.brokers.models import Broker
from app.domains.categories.models import Category
from app.domains.categories.repository import CategoryRepository
from app.domains.categories.service import category_fits
from app.domains.classification.clean_text import CleanedText, clean_bank_text, fold
from app.domains.classification.models import ClassificationEvent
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
from app.domains.classification.similar import SimilarRow, SimilarTransactions
from app.domains.classification.vendor_match import VendorMatch, VendorMatcher
from app.domains.credit_cards.models import CreditCard
from app.domains.vendors.models import Vendor

# Accepted vendor-rule suggestions in a row before offering autopilot
AUTOPILOT_STREAK = 3
# The whole import goes to the AI in one call; only a huge one is split
AI_BATCH_SIZE = 300

# What an AI writes when it means "nothing"
_EMPTY_ANSWERS = {"", "null", "none", "n a", "unknown", "nenhum", "nenhuma"}


def _answer(value: Optional[str], limit: int = 100) -> Optional[str]:
    text = (value or "").strip()
    return None if fold(text) in _EMPTY_ANSWERS else text[:limit]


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
    # No spending or income: a transfer, an investment, a card bill, a notice
    not_spending: bool = False

    @property
    def has_category(self) -> bool:
        return bool(self.category or self.proposed_name)


def _moves_money(row: SuggestionRowIn) -> bool:
    """Rows that can't take a category: transfers, investments, and an
    invoice's payment of the card itself."""
    return (
        row.movement_type in ("transfer", "investment") or (row.kind or "") == "payment"
    )


def _similar_json(row: SimilarRow) -> Dict[str, Any]:
    saved: Dict[str, Any] = {
        "description": row.description,
        "amount": f"{abs(row.amount):.2f}",
        "direction": "in" if row.movement_type == "income" else "out",
        "category": row.category,
    }
    if row.movement_type not in ("expense", "income"):
        saved["type"] = row.movement_type
    if row.vendor:
        saved["vendor"] = row.vendor
    if row.ignored:
        saved["ignored"] = True
    if row.date:
        saved["month"] = row.date.strftime("%Y-%m")
    return saved


class SuggestionService:
    def __init__(
        self,
        db: Session,
        ai_client: Optional[DeprecatedAIClient] = None,
        ai_enabled: bool = True,
        remember: bool = True,
        ai_model: Optional[str] = None,
        embedding_model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
    ):
        self.db = db
        self.ai_client = ai_client if ai_enabled else None
        # False: nothing is committed (new embeddings are rolled back)
        self.remember = remember
        # None: the AI client's own model
        self.ai_model = ai_model
        # None: the AI gets no similar saved rows
        self.embedding_model = embedding_model
        # None: the model's default
        self.reasoning_effort = reasoning_effort
        # Tokens the AI calls of this service used, as the provider reports them
        self.usage = TokenUsage()
        self.ai_calls = 0

    async def suggest(
        self,
        request: SuggestionsRequest,
        user_id: UUID,
        exclude: Optional[Sequence[Optional[UUID]]] = None,
    ) -> SuggestionsResponse:
        """`exclude[i]`: a saved transaction row i must not see as similar."""
        rows = request.rows
        cleaned = [clean_bank_text(row.description) for row in rows]
        matcher = VendorMatcher(self.db, user_id)
        categories = {
            cast(UUID, c.id): c
            for c in CategoryRepository(self.db).list_categories(user_id)
        }

        # The user's own rules first: a taught alias whose vendor has a usual
        # category needs no AI
        picks: List[_Pick] = []
        aliases: List[Optional[Vendor]] = []
        for row, text in zip(rows, cleaned):
            vendor = matcher.by_alias(text)
            aliases.append(vendor)
            if _moves_money(row):
                picks.append(_Pick(not_spending=True))
            else:
                picks.append(self._usual(vendor, row, categories) or _Pick())

        answers: Dict[int, RowClassification] = {}
        if self.ai_client:
            open_rows = [
                i
                for i, pick in enumerate(picks)
                if not pick.not_spending and not pick.has_category
            ]
            answers = await self._classify(
                user_id, rows, cleaned, aliases, open_rows, matcher, categories, exclude
            )

        matches: List[VendorMatch] = []
        proposals: Dict[str, Tuple[str, Literal["expense", "income"]]] = {}
        for i, row in enumerate(rows):
            answer = answers.get(i)
            match = matcher.match(cleaned[i], answer.vendor if answer else None)
            matches.append(match)
            if answer is None:
                continue
            picks[i] = self._from_ai(answer, row, categories, proposals)
            # The vendor the AI named may carry the user's rule
            usual = self._usual(match.vendor, row, categories)
            if usual and not picks[i].not_spending:
                picks[i] = usual

        vendor_ids = {cast(UUID, m.vendor.id) for m in matches if m.vendor}
        streaks = self._accepted_streaks(user_id, vendor_ids)
        out = []
        for i, (row, text, match, pick) in enumerate(
            zip(rows, cleaned, matches, picks)
        ):
            answer = answers.get(i)
            vendor = match.vendor
            offer = bool(
                vendor
                and not vendor.autopilot
                and pick.source == "vendor_rule"
                and streaks.get(cast(UUID, vendor.id), False)
            )
            out.append(
                SuggestionRowOut(
                    key=row.key,
                    understanding=Understanding(
                        clean_text=text.text,
                        vendor_name=(
                            cast(str, vendor.name) if vendor else match.proposed_name
                        ),
                        payment_method=text.payment_method,
                        marketplace=text.marketplace,
                        seller=text.seller,
                        counterparty=text.counterparty,
                        special=text.special,
                        nature=answer.nature if answer else None,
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
                    section=self._section(vendor, pick),
                    offer_autopilot=offer,
                )
            )
        return SuggestionsResponse(rows=out)

    @staticmethod
    def _usual(
        vendor: Optional[Vendor],
        row: SuggestionRowIn,
        categories: Dict[UUID, Category],
    ) -> Optional[_Pick]:
        """The vendor's usual category, set by the user, when it fits the row."""
        if vendor is None or vendor.usual_category_id is None:
            return None
        category = categories.get(cast(UUID, vendor.usual_category_id))
        if category is None or not category_fits(
            cast(str, category.kind), row.movement_type
        ):
            return None
        return _Pick(category, "vendor_rule", "high", f"{vendor.name}'s usual category")

    async def _classify(
        self,
        user_id: UUID,
        rows: List[SuggestionRowIn],
        cleaned: List[CleanedText],
        aliases: List[Optional[Vendor]],
        indexes: List[int],
        matcher: VendorMatcher,
        categories: Dict[UUID, Category],
        exclude: Optional[Sequence[Optional[UUID]]],
    ) -> Dict[int, RowClassification]:
        """The AI's answer for each row in `indexes`, by row position."""
        assert self.ai_client is not None
        if not indexes:
            return {}
        similar = await SimilarTransactions(
            self.db, self.ai_client, self.embedding_model, remember=self.remember
        ).find(
            user_id,
            [rows[i].description for i in indexes],
            exclude=[exclude[i] for i in indexes] if exclude else None,
        )
        lines = [
            self._ai_line(rows[i], cleaned[i], aliases[i], similar[n])
            for n, i in enumerate(indexes)
        ]
        context = self._context(user_id, categories, matcher)

        answers: Dict[int, RowClassification] = {}
        for start in range(0, len(indexes), AI_BATCH_SIZE):
            end = start + AI_BATCH_SIZE
            batch = indexes[start:end]
            response = await self.ai_client.classify_rows(
                lines[start:end],
                context,
                model=self.ai_model,
                reasoning_effort=self.reasoning_effort,
            )
            self.ai_calls += 1
            if response.usage:
                self.usage = self.usage.plus(response.usage)
            if not response.success:
                continue
            for answer in response.rows:
                if 0 <= answer.index < len(batch):
                    answers[batch[answer.index]] = answer
        return answers

    @staticmethod
    def _ai_line(
        row: SuggestionRowIn,
        text: CleanedText,
        alias: Optional[Vendor],
        similar: List[SimilarRow],
    ) -> str:
        """One import row for the AI, as JSON, with the user's similar rows."""
        line: Dict[str, Any] = {
            "direction": "in" if row.movement_type == "income" else "out",
            "amount": f"{abs(row.amount):.2f}",
            "description": row.description.strip(),
        }
        if text.installment:
            line["installment"] = f"{text.installment[0]}/{text.installment[1]}"
        if row.kind:
            line["row_kind"] = row.kind
        if alias is not None:
            line["known_vendor"] = alias.name
        line["similar_saved"] = [_similar_json(saved) for saved in similar]
        return json.dumps(line, ensure_ascii=False)

    def _context(
        self,
        user_id: UUID,
        categories: Dict[UUID, Category],
        matcher: VendorMatcher,
    ) -> str:
        """The user's categories, vendors and cards, for the AI's instructions."""
        groups = {
            cast(UUID, g.id): cast(str, g.name)
            for g in CategoryRepository(self.db).list_groups(user_id)
        }

        def category_line(category: Category) -> str:
            group = groups.get(cast(UUID, category.group_id))
            in_group = f", in {group}" if group else ""
            return f"- {category.name} ({category.kind}{in_group})"

        def vendor_line(vendor: Vendor) -> str:
            usual = categories.get(cast(UUID, vendor.usual_category_id))
            return f"- {vendor.name}" + (f" (usually {usual.name})" if usual else "")

        cards = (
            self.db.query(CreditCard.name, CreditCard.brand, Broker.name)
            .join(Broker, Broker.id == CreditCard.broker_id)
            .filter(CreditCard.user_id == user_id, CreditCard.is_deleted.isnot(True))
            .all()
        )
        parts = [
            "The user's categories:",
            *(sorted(category_line(c) for c in categories.values()) or ["- none yet"]),
            "",
            "The user's vendors:",
            *(sorted(vendor_line(v) for v in matcher.vendors) or ["- none yet"]),
            "",
            "The user's credit cards (name, brand, bank):",
            *(
                sorted(f"- {name} ({brand}, {bank})" for name, brand, bank in cards)
                or ["- none registered"]
            ),
        ]
        return "\n".join(parts)

    @staticmethod
    def _from_ai(
        answer: RowClassification,
        row: SuggestionRowIn,
        categories: Dict[UUID, Category],
        proposals: Dict[str, Tuple[str, Literal["expense", "income"]]],
    ) -> _Pick:
        reason = _answer(answer.reason, limit=200)
        if answer.nature in ("moves_money", "not_a_transaction"):
            # A guess isn't enough to take a row out of the review
            return _Pick(
                source="ai",
                confidence=answer.confidence,
                reason=reason,
                not_spending=answer.confidence != "low",
            )

        name = _answer(answer.category, limit=50)
        if not name:
            return _Pick(source="ai", confidence=answer.confidence, reason=reason)
        existing = next(
            (c for c in categories.values() if fold(cast(str, c.name)) == fold(name)),
            None,
        )
        if existing is not None:
            # A name the user has but that doesn't fit the row is dropped: it
            # can't be proposed again, names are unique
            if not category_fits(cast(str, existing.kind), row.movement_type):
                return _Pick(source="ai", confidence="low", reason=reason)
            return _Pick(
                existing,
                "ai",
                answer.confidence,
                reason or f"Looks like {existing.name}",
            )
        kind: Literal["expense", "income"] = (
            "income" if row.movement_type == "income" else "expense"
        )
        # One spelling and one kind per new name, so the user approves it once
        spelling, proposed_kind = proposals.setdefault(fold(name), (name, kind))
        if proposed_kind != kind:
            return _Pick(source="ai", confidence="low", reason=reason)
        return _Pick(
            source="ai",
            confidence=answer.confidence,
            reason=reason or f"A new category: {spelling}",
            proposed_name=spelling,
            proposed_kind=kind,
            proposed_group=_answer(answer.group, limit=50),
        )

    @staticmethod
    def _section(vendor: Optional[Vendor], pick: _Pick) -> Section:
        if pick.not_spending:
            return "not_spending"
        if not pick.has_category or pick.confidence == "low":
            return "needs_you"
        if vendor is not None and vendor.autopilot and pick.source == "vendor_rule":
            return "auto_filled"
        return "suggested"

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
