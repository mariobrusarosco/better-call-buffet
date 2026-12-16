"""What a month already owes: pending installments by their plan's category,
and subscription charges by the month they count in."""

from datetime import date
from decimal import Decimal

import pytest

from app.core.error_handlers import ValidationError
from app.domains.budgets.projection import charge_months
from app.domains.categories.schemas import CategoryCreate
from app.domains.categories.service import CategoryService
from app.domains.installments.models import InstallmentPlan, InstallmentStatus
from app.domains.installments.schemas import (
    InstallmentPlanCreate,
    InstallmentPlanStatus,
    InstallmentPlanUpdate,
)
from app.domains.installments.service import InstallmentService
from app.domains.subscriptions.models import BillingCycle, Subscription
from tests.domains.budgets.conftest import DEC, JAN
from tests.domains.budgets.test_integration import get


def test_each_charge_counts_as_many_months_later_as_its_due_date_moved():
    # Due on the 20th, counted a month later (a card invoice)
    assert charge_months(
        date(2026, 12, 20), JAN, BillingCycle.monthly, date(2027, 3, 1)
    ) == [JAN, date(2027, 2, 1), date(2027, 3, 1)]
    assert charge_months(
        date(2026, 12, 20), DEC, BillingCycle.quarterly, date(2027, 6, 1)
    ) == [DEC, date(2027, 3, 1), date(2027, 6, 1)]
    assert charge_months(
        date(2026, 12, 20), DEC, BillingCycle.yearly, date(2027, 6, 1)
    ) == [DEC]
    # Weekly: four or five charges a month
    weekly = charge_months(date(2026, 12, 1), DEC, BillingCycle.weekly, DEC)
    assert weekly == [DEC] * 5
    assert charge_months(JAN, JAN, BillingCycle.monthly, DEC) == []


def expense(db, world, name, kind="expense"):
    return CategoryService(db).create_category(
        CategoryCreate(name=name, kind=kind), world.user.id
    )


def new_plan(db, world, category, first_month=DEC, count=3, total=300):
    return InstallmentService(db).create_plan(
        InstallmentPlanCreate(
            name="Sofa",
            total_amount=total,
            installment_count=count,
            start_date=date(2026, 11, 20),
            first_competence_month=first_month,
            category_id=category.id,
        ),
        world.user.id,
    )


def test_a_plan_needs_an_expense_category_of_the_users_own(db, world):
    salary = expense(db, world, "Salary", kind="income")

    with pytest.raises(ValidationError) as error:
        new_plan(db, world, salary)
    assert error.value.error_code == "PLAN_CATEGORY_EXPENSE_ONLY"

    home = expense(db, world, "Home")
    furniture = expense(db, world, "Furniture")
    plan = new_plan(db, world, home)
    assert plan.category_id == home.id
    updated = InstallmentService(db).update_plan(
        plan.id, InstallmentPlanUpdate(category_id=furniture.id), world.user.id
    )
    assert updated.category_id == furniture.id


def test_deleting_a_category_moves_its_plans_or_leaves_them_without_one(db, world):
    home = expense(db, world, "Home")
    furniture = expense(db, world, "Furniture")
    plan = new_plan(db, world, home)
    categories = CategoryService(db)

    categories.delete_category(home.id, world.user.id, move_to=furniture.id)
    db.expire_all()
    assert db.get(InstallmentPlan, plan.id).category_id == furniture.id

    categories.delete_category(furniture.id, world.user.id)
    db.expire_all()
    assert db.get(InstallmentPlan, plan.id).category_id is None


def test_a_month_owes_its_pending_installments_and_subscription_charges(
    db, world, today
):
    home = expense(db, world, "Home")
    sofa = new_plan(db, world, home)  # 100 in Dec, Jan and Feb
    # December's installment is paid already: it's in spending, not owed
    december = next(i for i in sofa.installments if i.number == 1)
    december.status = InstallmentStatus.linked
    # A cancelled plan owes nothing
    cancelled = new_plan(db, world, home, first_month=JAN, count=1, total=999)
    cancelled.status = InstallmentPlanStatus.cancelled
    db.add(
        Subscription(
            user_id=world.user.id,
            name="Streaming",
            amount=Decimal("50"),
            billing_cycle=BillingCycle.monthly,
            next_due_date=date(2026, 12, 20),
            next_competence_month=JAN,
        )
    )
    # Saved before charges had a month: not placed
    db.add(
        Subscription(
            user_id=world.user.id,
            name="Old",
            amount=Decimal("70"),
            billing_cycle=BillingCycle.monthly,
            next_due_date=date(2026, 12, 20),
        )
    )
    db.flush()

    december_owes = get(db, world, "2026-12").committed
    assert december_owes.total == 0

    january = get(db, world, "2027-01").committed
    assert [(i.category_id, i.amount) for i in january.installments] == [
        (home.id, Decimal("100.00"))
    ]
    assert january.subscriptions == Decimal("50")
    assert january.total == Decimal("150.00")

    # A month that ended owes nothing more
    today(JAN)
    assert get(db, world, "2026-12").committed is None
