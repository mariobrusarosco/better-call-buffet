"""A subscription keeps the month its next charge counts in (competência), and
moves it forward when a payment is linked, as far as the due date moved."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from pydantic import ValidationError as PydanticValidationError

from app.core.error_handlers import ValidationError
from app.domains.subscriptions.models import BillingCycle
from app.domains.subscriptions.schemas import SubscriptionCreate, SubscriptionUpdate
from app.domains.subscriptions.service import SubscriptionService


def build_service(subscription=None):
    service = SubscriptionService(MagicMock())
    service.repository = MagicMock()
    service.repository.get_by_id.return_value = subscription
    service.repository.update.side_effect = lambda s: s
    return service


def link(cycle, due, month):
    subscription = SimpleNamespace(
        billing_cycle=cycle,
        next_due_date=due,
        next_competence_month=month,
    )
    with patch("app.domains.transactions.service.TransactionService"):
        return build_service(subscription).link_payment(uuid4(), uuid4(), uuid4())


def test_a_new_subscription_must_say_which_month_its_next_charge_counts_in():
    with pytest.raises(PydanticValidationError):
        SubscriptionCreate(
            name="Netflix",
            amount=55.9,
            billing_cycle="monthly",
            next_due_date="2026-12-20",
        )


def test_the_month_is_kept_as_the_first_of_the_month():
    created = SubscriptionCreate(
        name="Netflix",
        amount=55.9,
        billing_cycle="monthly",
        next_due_date="2026-12-20",
        next_competence_month="2027-01-15",
    )

    assert created.next_competence_month == date(2027, 1, 1)


@pytest.mark.parametrize(
    "cycle, due, month, next_due, next_month",
    [
        # A card charge on Dec 20 that counts in January's invoice
        (
            BillingCycle.monthly,
            date(2026, 12, 20),
            date(2027, 1, 1),
            date(2027, 1, 20),
            date(2027, 2, 1),
        ),
        (
            BillingCycle.quarterly,
            date(2026, 12, 20),
            date(2026, 12, 1),
            date(2027, 3, 20),
            date(2027, 3, 1),
        ),
        (
            BillingCycle.yearly,
            date(2026, 12, 20),
            date(2026, 12, 1),
            date(2027, 12, 20),
            date(2027, 12, 1),
        ),
        # A week later, still in December: same month
        (
            BillingCycle.weekly,
            date(2026, 12, 3),
            date(2026, 12, 1),
            date(2026, 12, 10),
            date(2026, 12, 1),
        ),
        # A week later, in January: one month on
        (
            BillingCycle.weekly,
            date(2026, 12, 28),
            date(2026, 12, 1),
            date(2027, 1, 4),
            date(2027, 1, 1),
        ),
    ],
)
def test_linking_a_payment_moves_the_month_as_far_as_the_due_date(
    cycle, due, month, next_due, next_month
):
    subscription = link(cycle, due, month)

    assert subscription.next_due_date == next_due
    assert subscription.next_competence_month == next_month


def test_a_subscription_saved_before_months_were_kept_stays_without_one():
    subscription = link(BillingCycle.monthly, date(2026, 12, 20), None)

    assert subscription.next_due_date == date(2027, 1, 20)
    assert subscription.next_competence_month is None


def test_an_update_cannot_clear_the_month():
    subscription = SimpleNamespace(vendor_id=None, next_competence_month=None)
    service = build_service(subscription)

    with pytest.raises(ValidationError) as error:
        service.update_subscription(
            uuid4(), SubscriptionUpdate(next_competence_month=None), uuid4()
        )

    assert error.value.error_code == "COMPETENCE_MONTH_REQUIRED"


def test_an_update_keeps_the_month_as_the_first_of_the_month():
    subscription = SimpleNamespace(vendor_id=None, next_competence_month=None)
    service = build_service(subscription)

    updated = service.update_subscription(
        uuid4(), SubscriptionUpdate(next_competence_month="2027-02-14"), uuid4()
    )

    assert updated.next_competence_month == date(2027, 2, 1)
