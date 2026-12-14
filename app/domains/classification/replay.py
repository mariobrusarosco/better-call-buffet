"""Replay saved transactions through today's suggestions, to measure them.

Takes the user's most recent saved spending and income rows that have a
category, and asks for a suggestion as if each were being imported now. Each
row is hidden from its own similar rows, so the AI can't copy the answer; its
other installments and other purchases at the same store still count, as they
would in a real import. Run it before and after changing the AI instructions
and compare.

A vendor's usual category still applies: it is the user's own rule, so rows
it decides are reported apart ("vendor_rule").

Nothing is written: new embeddings are rolled back with the session.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.core.ai.models.responses import TokenUsage
from app.core.config import get_settings
from app.domains.categories.models import Category
from app.domains.classification.schemas import (
    ImportRef,
    SuggestionRowIn,
    SuggestionsRequest,
)
from app.domains.classification.suggestions import AI_BATCH_SIZE, SuggestionService
from app.domains.transactions.models import Transaction

MAX_EXAMPLES = 25


@dataclass
class ReplayReport:
    compared: int = 0
    # The suggested category is the one the user saved
    agreed: int = 0
    # A category was suggested (in Suggested or Auto-filled)
    suggested: int = 0
    agreed_suggested: int = 0
    # Source of the suggestion -> [rows, agreed]
    by_source: Dict[str, List[int]] = field(default_factory=dict)
    # Section -> rows
    by_section: Dict[str, int] = field(default_factory=dict)
    # Suggested but wrong: (description, saved, suggested, reason)
    misses: List[Tuple[str, str, str, str]] = field(default_factory=list)
    # What the AI was asked with, and the tokens its calls used
    model: Optional[str] = None
    reasoning_effort: Optional[str] = None
    ai_calls: int = 0
    usage: TokenUsage = field(default_factory=TokenUsage)

    def lines(self) -> List[str]:
        if not self.compared:
            return ["No saved rows with a category to replay."]

        def pct(n: int, total: int) -> str:
            return f"{100 * n / total:.0f}%" if total else "-"

        out = [
            f"Model:                   {self.model or '-'} "
            f"(reasoning effort: {self.reasoning_effort or 'default'})",
            f"Rows compared:           {self.compared}",
            f"Same category as saved:  {self.agreed} "
            f"({pct(self.agreed, self.compared)})",
            f"Suggested (not Needs you): {self.suggested}, right "
            f"{self.agreed_suggested} ({pct(self.agreed_suggested, self.suggested)})",
            "",
            "By section:",
        ]
        for section, rows in sorted(self.by_section.items()):
            out.append(f"  {section:<15} {rows}")
        out += ["", "By source:"]
        for source, (rows, agreed) in sorted(self.by_source.items()):
            out.append(f"  {source:<15} {agreed}/{rows} ({pct(agreed, rows)})")
        if self.ai_calls:
            usage = self.usage
            out += [
                "",
                f"AI calls: {self.ai_calls}",
                f"  input tokens     {usage.input_tokens} "
                f"({usage.cached_input_tokens} cached)",
                f"  output tokens    {usage.output_tokens} "
                f"({usage.reasoning_tokens} reasoning)",
            ]
        if self.misses:
            out += ["", "Suggested but not what was saved (saved | suggested):"]
            out += [
                f"  {text[:40]:<40} {saved} | {suggested} — {reason}"
                for text, saved, suggested, reason in self.misses
            ]
        return out


async def replay(
    db: Session,
    user_id: UUID,
    ai_client: Optional[DeprecatedAIClient] = None,
    ai_enabled: bool = False,
    limit: int = 200,
    ai_model: Optional[str] = None,
    reasoning_effort: Optional[str] = None,
) -> ReplayReport:
    """`ai_model` and `reasoning_effort`: None takes the app's settings."""
    try:
        return await _replay(
            db, user_id, ai_client, ai_enabled, limit, ai_model, reasoning_effort
        )
    finally:
        db.rollback()


async def _replay(
    db, user_id, ai_client, ai_enabled, limit, ai_model, reasoning_effort
) -> ReplayReport:
    saved = (
        db.query(Transaction)
        .filter(
            Transaction.user_id == user_id,
            Transaction.is_deleted.isnot(True),
            Transaction.category_id.isnot(None),
            Transaction.movement_type.in_(["expense", "income"]),
        )
        .order_by(Transaction.date.desc(), Transaction.id)
        .limit(limit)
        .all()
    )
    names = {
        category.id: str(category.name)
        for category in db.query(Category).filter(Category.user_id == user_id)
    }

    def name(category_id) -> str:
        return names.get(category_id, "—") if category_id else "—"

    settings = get_settings()
    service = SuggestionService(
        db,
        ai_client,
        ai_enabled=ai_enabled,
        remember=False,
        ai_model=ai_model or settings.classification_ai_model,
        embedding_model=settings.classification_embedding_model,
        reasoning_effort=reasoning_effort or settings.classification_reasoning_effort,
    )
    report = ReplayReport(
        model=service.ai_model if ai_enabled else None,
        reasoning_effort=service.reasoning_effort if ai_enabled else None,
    )
    for start in range(0, len(saved), AI_BATCH_SIZE):
        batch = saved[start : start + AI_BATCH_SIZE]  # noqa: E203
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
                    for i, transaction in enumerate(batch)
                ],
            }
        )
        response = await service.suggest(
            request, user_id, exclude=[transaction.id for transaction in batch]
        )
        for transaction, row in zip(batch, response.rows):
            kept = transaction.category_id
            now = row.category.id
            agreed = now == kept
            source = row.category.source or "none"
            report.compared += 1
            report.agreed += int(agreed)
            report.by_section[row.section] = report.by_section.get(row.section, 0) + 1
            counts = report.by_source.setdefault(source, [0, 0])
            counts[0] += 1
            counts[1] += int(agreed)
            if row.section in ("suggested", "auto_filled"):
                report.suggested += 1
                report.agreed_suggested += int(agreed)
                if not agreed and len(report.misses) < MAX_EXAMPLES:
                    report.misses.append(
                        (
                            transaction.description,
                            name(kept),
                            name(now) if now else f"new: {row.category.proposed_name}",
                            row.category.reason or "",
                        )
                    )
    report.ai_calls = service.ai_calls
    report.usage = service.usage
    return report
