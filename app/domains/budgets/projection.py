"""What is already committed to a month: installments still pending and
subscription charges still to come, each by the month it counts in."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.utils.date import add_months
from app.domains.installments.models import (
    Installment,
    InstallmentPlan,
    InstallmentPlanStatus,
    InstallmentStatus,
)
from app.domains.subscriptions.models import BillingCycle, Subscription


@dataclass(frozen=True)
class Committed:
    # Pending installments by their plan's category; None: a plan with none
    installments: Dict[Optional[UUID], Decimal]
    subscriptions: Decimal


def next_due(due: date, cycle: BillingCycle) -> date:
    """The charge after `due`: the same step `link_payment` takes."""
    if cycle == BillingCycle.weekly:
        return due + timedelta(weeks=1)
    months = {
        BillingCycle.monthly: 1,
        BillingCycle.quarterly: 3,
        BillingCycle.yearly: 12,
    }[cycle]
    return add_months(due, months)


def charge_months(
    due: date, competence: date, cycle: BillingCycle, until: date
) -> List[date]:
    """The month each charge counts in, from the next one through `until`.
    Each charge's month moves as many months as its due date did, the way
    `link_payment` moves it."""
    months: List[date] = []
    while competence <= until:
        months.append(competence)
        following = next_due(due, cycle)
        competence = add_months(
            competence,
            (following.year - due.year) * 12 + following.month - due.month,
        )
        due = following
    return months


def committed(db: Session, user_id: UUID, month: date) -> Committed:
    """What `month` already owes. Installments and subscriptions saved
    without a month aren't placed, so they're left out."""
    installments: Dict[Optional[UUID], Decimal] = defaultdict(Decimal)
    rows = (
        db.query(InstallmentPlan.category_id, Installment.amount)
        .join(Installment, Installment.plan_id == InstallmentPlan.id)
        .filter(
            InstallmentPlan.user_id == user_id,
            InstallmentPlan.status != InstallmentPlanStatus.cancelled,
            Installment.status == InstallmentStatus.pending,
            Installment.competence_month == month,
        )
        .all()
    )
    for category_id, amount in rows:
        installments[category_id] += Decimal(amount)

    subscriptions = Decimal(0)
    for subscription in db.query(Subscription).filter(
        Subscription.user_id == user_id,
        Subscription.is_active.is_(True),
        Subscription.next_competence_month.isnot(None),
    ):
        charges = charge_months(
            cast(date, subscription.next_due_date),
            cast(date, subscription.next_competence_month),
            cast(BillingCycle, subscription.billing_cycle),
            month,
        )
        count = sum(1 for each in charges if each == month)
        subscriptions += Decimal(subscription.amount) * count

    return Committed(installments=dict(installments), subscriptions=subscriptions)
