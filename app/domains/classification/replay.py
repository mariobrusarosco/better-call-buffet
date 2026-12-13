"""Replay saved rows against the current rules and AI instructions.

Run it before and after changing either: it reports how often the suggestion
would be the category the user kept. Only rows the user saved with a category
count. The current rules already include what those saves taught (a vendor's
usual category, a type mapping), so the "now" agreement reads high: compare
runs with each other, not with the "then" column.

With the AI on, every text is read afresh, to test the AI instructions; with
it off, texts the AI read before come from the shared cache, as in an import.
Nothing is written: no new readings are cached, and the session is rolled back.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.ai.deprecated_client import DeprecatedAIClient
from app.domains.categories.models import Category
from app.domains.classification.models import ClassificationEvent
from app.domains.classification.schemas import (
    ImportRef,
    SuggestionRowIn,
    SuggestionsRequest,
)
from app.domains.classification.suggestions import SuggestionService
from app.domains.transactions.models import Transaction

BATCH = 500
MAX_EXAMPLES = 20


@dataclass
class ReplayReport:
    compared: int = 0
    # The suggestion at the time was the kept category
    agreed_then: int = 0
    # The suggestion now is the kept category
    agreed_now: int = 0
    # Source of today's suggestion -> (rows, agreed)
    by_source: Dict[str, List[int]] = field(default_factory=dict)
    # Rows where now and then differ: (description, kept, then, now)
    differences: List[Tuple[str, str, str, str]] = field(default_factory=list)

    def lines(self) -> List[str]:
        if not self.compared:
            return ["No saved rows with a category to replay."]

        def pct(n: int, total: int) -> str:
            return f"{100 * n / total:.0f}%" if total else "-"

        out = [
            f"Rows compared: {self.compared}",
            f"Agreed then:   {self.agreed_then} "
            f"({pct(self.agreed_then, self.compared)})",
            f"Agreed now:    {self.agreed_now} ({pct(self.agreed_now, self.compared)})",
            "",
            "By source now:",
        ]
        for source, (rows, agreed) in sorted(self.by_source.items()):
            out.append(f"  {source:<15} {agreed}/{rows} ({pct(agreed, rows)})")
        if self.differences:
            out += ["", "Changed since (kept | then | now):"]
            out += [
                f"  {text[:40]:<40} {kept} | {then} | {now}"
                for text, kept, then, now in self.differences
            ]
        return out


async def replay(
    db: Session,
    user_id: UUID,
    ai_client: Optional[DeprecatedAIClient] = None,
    ai_enabled: bool = False,
    limit: int = 1000,
) -> ReplayReport:
    try:
        return await _replay(db, user_id, ai_client, ai_enabled, limit)
    finally:
        db.rollback()


async def _replay(db, user_id, ai_client, ai_enabled, limit) -> ReplayReport:
    saved = (
        db.query(ClassificationEvent, Transaction)
        .join(Transaction, Transaction.id == ClassificationEvent.transaction_id)
        .filter(
            ClassificationEvent.user_id == user_id,
            ClassificationEvent.final_category_id.isnot(None),
            Transaction.is_deleted.is_(False),
        )
        .order_by(ClassificationEvent.created_at.desc())
        .limit(limit)
        .all()
    )
    names = {
        category.id: category.name
        for category in db.query(Category).filter(Category.user_id == user_id)
    }

    def name(category_id) -> str:
        return str(names.get(category_id, "—")) if category_id else "—"

    service = SuggestionService(
        db,
        ai_client,
        ai_enabled=ai_enabled,
        use_cache=not ai_enabled,
        remember=False,
        ai_model=get_settings().classification_ai_model,
    )
    report = ReplayReport()
    for start in range(0, len(saved), BATCH):
        batch = saved[start : start + BATCH]  # noqa: E203
        request = SuggestionsRequest.model_validate(
            {
                "import": ImportRef(kind="statement"),
                "rows": [
                    SuggestionRowIn(
                        key=str(i),
                        description=transaction.description,
                        amount=abs(float(transaction.amount)),
                        movement_type=transaction.movement_type,
                    )
                    for i, (_, transaction) in enumerate(batch)
                ],
            }
        )
        response = await service.suggest(request, user_id)
        for (event, transaction), row in zip(batch, response.rows):
            kept = event.final_category_id
            now = row.category.id
            source = row.category.source or "none"
            report.compared += 1
            report.agreed_then += int(event.suggested_category_id == kept)
            report.agreed_now += int(now == kept)
            counts = report.by_source.setdefault(source, [0, 0])
            counts[0] += 1
            counts[1] += int(now == kept)
            if now != event.suggested_category_id and (
                len(report.differences) < MAX_EXAMPLES
            ):
                report.differences.append(
                    (
                        transaction.description,
                        name(kept),
                        name(event.suggested_category_id),
                        name(now),
                    )
                )
    return report
