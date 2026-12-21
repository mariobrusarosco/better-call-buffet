from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from app.domains.subscriptions.schemas import (
    SubscriptionCreate,
    SubscriptionFilters,
    SubscriptionUpdate,
)
from app.domains.subscriptions.service import SubscriptionService


def build_subscription(next_due_date):
    now = datetime.utcnow()
    return SimpleNamespace(
        id=uuid4(),
        user_id=uuid4(),
        name="Health plan",
        amount=100.0,
        billing_cycle="monthly",
        next_due_date=next_due_date,
        vendor_id=None,
        is_active=True,
        created_at=now,
        updated_at=now,
        vendor=None,
    )


def test_list_subscriptions_computes_response_only_paid_status():
    service = SubscriptionService(MagicMock())
    service.repository = MagicMock()
    subscription = build_subscription(date.today() + timedelta(days=1))
    service.repository.get_all_with_filters.return_value = ([subscription], 1)

    result = service.get_subscriptions(
        subscription.user_id,
        SubscriptionFilters(is_active=True),
    )

    assert result.data[0].is_paid_this_cycle is True


def test_list_subscriptions_marks_due_subscription_unpaid():
    service = SubscriptionService(MagicMock())
    service.repository = MagicMock()
    subscription = build_subscription(date.today())
    service.repository.get_all_with_filters.return_value = ([subscription], 1)

    result = service.get_subscriptions(subscription.user_id)

    assert result.data[0].is_paid_this_cycle is False


def build_service():
    service = SubscriptionService(MagicMock())
    service.repository = MagicMock()
    service.repository.create.side_effect = lambda subscription: subscription
    service.repository.update.side_effect = lambda subscription: subscription
    return service


def build_create_payload(**overrides):
    payload = {
        "name": "Netflix Family",
        "amount": 55.90,
        "billing_cycle": "monthly",
        "next_due_date": date.today() + timedelta(days=10),
        "next_competence_month": date.today().replace(day=1),
    }
    payload.update(overrides)
    return SubscriptionCreate(**payload)


def test_create_subscription_saves_it_for_the_user():
    service = build_service()
    user_id = uuid4()

    subscription = service.create_subscription(build_create_payload(), user_id)

    assert subscription.user_id == user_id
    assert subscription.name == "Netflix Family"
    service.repository.create.assert_called_once_with(subscription)


def test_update_subscription_changes_only_the_sent_fields():
    service = build_service()
    user_id = uuid4()
    subscription = build_subscription(date.today())
    service.repository.get_by_id.return_value = subscription

    result = service.update_subscription(
        subscription.id, SubscriptionUpdate(name="Renamed"), user_id
    )

    assert result.name == "Renamed"
    assert result.amount == 100.0
