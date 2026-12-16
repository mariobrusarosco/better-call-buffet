"""Which import rows pay an installment, and the plan each one pays.

The AI reads every row of the import with the user's open installment plans.
For each row that pays an installment it answers which one it is ("Parcela
2/8") and the plan it belongs to, or a name for a new plan.

Code checks every answer before the user sees it: the plan is one it was
shown, the plan has that many installments, that installment is still open
(no payment linked to it), and no two rows claim it. Nothing is linked
here: the user accepts a suggestion, and the link is made when the row is
saved.
"""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set, Tuple, cast
from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.core.ai.models.responses import InstallmentMatch, TokenUsage
from app.core.utils.date import add_months
from app.domains.classification.schemas import (
    ImportRef,
    InstallmentSuggestion,
    SuggestionRowIn,
)
from app.domains.classification.text import fold
from app.domains.credit_cards.models import CreditCard
from app.domains.installments.models import (
    Installment,
    InstallmentPlan,
    InstallmentPlanStatus,
)
from app.domains.invoices.models import Invoice
from app.domains.transactions.models import Transaction

# Saved transactions read at most, most recent first
SAVED_ROWS_LIMIT = 300

# What an AI writes when it means "nothing"
_EMPTY_ANSWERS = {"", "null", "none", "n a", "unknown"}


@dataclass
class _OpenPlan:
    plan: InstallmentPlan
    # Open installments by number: no payment linked, even if marked paid
    pending: Dict[int, Installment]


@dataclass
class InstallmentResult:
    # Row position -> what the row pays
    suggestions: Dict[int, InstallmentSuggestion]
    usage: Optional[TokenUsage] = None
    ai_calls: int = 0


class InstallmentFinder:
    def __init__(
        self,
        db: Session,
        ai_client: DeprecatedAIClient,
        ai_model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
    ):
        self.db = db
        self.ai_client = ai_client
        self.ai_model = ai_model
        self.reasoning_effort = reasoning_effort

    async def find(
        self, user_id: UUID, import_ref: ImportRef, rows: List[SuggestionRowIn]
    ) -> InstallmentResult:
        if not rows:
            return InstallmentResult({})
        plans = self._open_plans(user_id)
        card_id = self._import_card(user_id, import_ref)
        import_month = self._import_month(user_id, import_ref)
        response = await self.ai_client.match_installments(
            [self._ai_line(row) for row in rows],
            self._context(user_id, plans, card_id),
            model=self.ai_model,
            reasoning_effort=self.reasoning_effort,
        )
        if not response.success:
            return InstallmentResult({}, response.usage, ai_calls=1)

        suggestions: Dict[int, InstallmentSuggestion] = {}
        claimed: Set[UUID] = set()
        for answer in response.rows:
            if not 0 <= answer.index < len(rows) or answer.index in suggestions:
                continue
            suggestion = self._check(
                answer, rows[answer.index], plans, card_id, claimed, import_month
            )
            if suggestion is not None:
                suggestions[answer.index] = suggestion
        return InstallmentResult(suggestions, response.usage, ai_calls=1)

    async def find_in_saved(
        self, user_id: UUID
    ) -> Tuple[List[Tuple[Transaction, InstallmentSuggestion]], InstallmentResult]:
        """Saved imported expenses not linked to an installment, matched to the
        user's open installments. Only links: a purchase from months ago is no
        reason to start a plan now."""
        transactions = (
            self.db.query(Transaction)
            .filter(
                Transaction.user_id == user_id,
                Transaction.is_deleted.isnot(True),
                Transaction.installment_id.is_(None),
                Transaction.movement_type == "expense",
                or_(
                    Transaction.invoice_id.isnot(None),
                    Transaction.statement_id.isnot(None),
                ),
            )
            .order_by(Transaction.date.desc(), Transaction.created_at.desc())
            .limit(SAVED_ROWS_LIMIT)
            .all()
        )
        rows = [
            SuggestionRowIn(
                key=str(t.id),
                description=cast(str, t.description)[:500],
                amount=float(cast(Decimal, t.amount)),
                movement_type="expense",
                date=cast(Any, t.date).date(),
            )
            for t in transactions
        ]
        result = await self.find(user_id, ImportRef(kind="statement"), rows)
        matches = [
            (transactions[i], suggestion)
            for i, suggestion in sorted(result.suggestions.items())
            if suggestion.kind == "link"
        ]
        return matches, result

    def _open_plans(self, user_id: UUID) -> List[_OpenPlan]:
        """The user's active plans with an installment still open."""
        plans = (
            self.db.query(InstallmentPlan)
            .options(
                selectinload(InstallmentPlan.installments).selectinload(
                    Installment.transaction
                )
            )
            .filter(
                InstallmentPlan.user_id == user_id,
                InstallmentPlan.status == InstallmentPlanStatus.active,
            )
            .order_by(InstallmentPlan.start_date, InstallmentPlan.created_at)
            .all()
        )
        out = []
        for plan in plans:
            pending = {
                cast(int, i.number): i for i in plan.installments if i.paid_by is None
            }
            if pending:
                out.append(_OpenPlan(plan, pending))
        return out

    def _import_card(self, user_id: UUID, import_ref: ImportRef) -> Optional[UUID]:
        """The card of an invoice import; statements have none."""
        if import_ref.kind != "invoice" or import_ref.id is None:
            return None
        invoice = (
            self.db.query(Invoice.credit_card_id)
            .filter(Invoice.id == import_ref.id, Invoice.user_id == user_id)
            .first()
        )
        return cast(UUID, invoice[0]) if invoice else None

    def _import_month(self, user_id: UUID, import_ref: ImportRef) -> Optional[date]:
        """The month an invoice import counts in; statements have none (each
        row counts in its own date's month)."""
        if import_ref.kind != "invoice" or import_ref.id is None:
            return None
        invoice = (
            self.db.query(Invoice.competence_month)
            .filter(Invoice.id == import_ref.id, Invoice.user_id == user_id)
            .first()
        )
        return cast(date, invoice[0]) if invoice else None

    @staticmethod
    def _ai_line(row: SuggestionRowIn) -> str:
        line: Dict[str, Any] = {
            "direction": "in" if row.movement_type == "income" else "out",
            "amount": f"{abs(row.amount):.2f}",
            "description": row.description.strip(),
        }
        if row.date:
            line["date"] = row.date.isoformat()
        return json.dumps(line, ensure_ascii=False)

    def _context(
        self, user_id: UUID, plans: List[_OpenPlan], card_id: Optional[UUID]
    ) -> str:
        cards = {
            cast(UUID, card_id_): cast(str, name)
            for card_id_, name in self.db.query(CreditCard.id, CreditCard.name)
            .filter(CreditCard.user_id == user_id)
            .all()
        }
        card = cards.get(card_id) if card_id else None
        parts = [f"This import is the invoice of the card {card}." if card else ""]
        parts.append("The user's installment plans with installments still open:")
        if not plans:
            parts.append("- none")
        for n, open_plan in enumerate(plans, 1):
            plan = open_plan.plan
            details = []
            if plan.vendor is not None:
                details.append(f"store {plan.vendor.name}")
            plan_card = cards.get(cast(UUID, plan.credit_card_id))
            if plan_card:
                details.append(f"card {plan_card}")
            amount = Decimal(str(plan.total_amount)) / cast(int, plan.installment_count)
            details.append(f"{plan.installment_count} x {amount:.2f}")
            details.append(f"bought {plan.start_date.isoformat()}")
            pending = ", ".join(
                f"#{number} due {cast(Any, i.due_date).isoformat()}"
                for number, i in sorted(open_plan.pending.items())
            )
            parts.append(f"{n}. {plan.name} ({'; '.join(details)}). Open: {pending}")
        return "\n".join(part for part in parts if part)

    @staticmethod
    def _check(
        answer: InstallmentMatch,
        row: SuggestionRowIn,
        plans: List[_OpenPlan],
        card_id: Optional[UUID],
        claimed: Set[UUID],
        import_month: Optional[date] = None,
    ) -> Optional[InstallmentSuggestion]:
        """The AI's answer as a suggestion, or None when it doesn't hold."""
        number, count = answer.number, answer.count
        if not 1 <= number <= count or count < 2:
            return None
        reason = (answer.reason or "").strip()[:200] or None

        if answer.plan is not None:
            if not 1 <= answer.plan <= len(plans):
                return None
            open_plan = plans[answer.plan - 1]
            plan = open_plan.plan
            installment = open_plan.pending.get(number)
            if (
                cast(int, plan.installment_count) != count
                or installment is None
                or cast(UUID, installment.id) in claimed
            ):
                return None
            claimed.add(cast(UUID, installment.id))
            return InstallmentSuggestion(
                kind="link",
                number=number,
                count=count,
                reason=reason,
                plan_id=cast(UUID, plan.id),
                plan_name=cast(str, plan.name),
                installment_id=cast(UUID, installment.id),
            )

        name = (answer.name or "").strip()[:100]
        if fold(name) in _EMPTY_ANSWERS or row.date is None:
            return None
        return InstallmentSuggestion(
            kind="new_plan",
            number=number,
            count=count,
            reason=reason,
            name=name,
            amount=round(abs(row.amount), 2),
            start_date=add_months(row.date, 1 - number),
            first_competence_month=add_months(
                import_month or row.date.replace(day=1), 1 - number
            ),
            credit_card_id=card_id,
        )
