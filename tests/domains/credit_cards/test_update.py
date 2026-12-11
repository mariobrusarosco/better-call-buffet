from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.domains.credit_cards.schemas import CreditCardIn, CreditCardUpdate
from app.domains.credit_cards.service import (
    CreditCardNameConflictError,
    CreditCardNotFoundError,
    CreditCardService,
)


def build_service(card=None, name_taken=False):
    service = CreditCardService(MagicMock())
    service.repository = MagicMock()
    service.repository.get_user_unique_credit_card_with_filters.return_value = card
    service.repository.name_taken_in_account.return_value = name_taken
    service.repository.update_credit_card.side_effect = lambda c, changes: c
    return service


def build_card(**overrides):
    fields = {
        "id": uuid4(),
        "name": "Nubank Ultra",
        "account_id": uuid4(),
        "broker_id": uuid4(),
    }
    fields.update(overrides)
    return SimpleNamespace(**fields)


def test_update_applies_only_the_fields_sent():
    card = build_card()
    service = build_service(card)

    service.update_credit_card(card.id, CreditCardUpdate(credit_limit=5000), uuid4())

    service.repository.update_credit_card.assert_called_once_with(
        card, {"credit_limit": 5000}
    )


def test_update_raises_when_card_is_missing():
    service = build_service(card=None)

    with pytest.raises(CreditCardNotFoundError):
        service.update_credit_card(uuid4(), CreditCardUpdate(name="New"), uuid4())

    service.repository.update_credit_card.assert_not_called()


def test_update_rejects_a_name_already_used_in_the_account():
    card = build_card()
    service = build_service(card, name_taken=True)

    with pytest.raises(CreditCardNameConflictError):
        service.update_credit_card(card.id, CreditCardUpdate(name="Itaú"), uuid4())

    service.repository.update_credit_card.assert_not_called()


def test_update_skips_the_name_check_when_the_name_is_unchanged():
    card = build_card()
    service = build_service(card, name_taken=True)

    service.update_credit_card(card.id, CreditCardUpdate(name=card.name), uuid4())

    service.repository.name_taken_in_account.assert_not_called()
    service.repository.update_credit_card.assert_called_once()


def test_update_can_clear_the_due_day():
    assert CreditCardUpdate(due_day=None).model_dump(exclude_unset=True) == {
        "due_day": None
    }


@pytest.mark.parametrize(
    "payload", [{"name": None}, {"brand": None}, {"is_active": None}]
)
def test_update_rejects_null_for_required_columns(payload):
    with pytest.raises(ValidationError):
        CreditCardUpdate(**payload)


@pytest.mark.parametrize("due_day", [0, 32])
def test_due_day_must_be_a_day_of_the_month(due_day):
    with pytest.raises(ValidationError):
        CreditCardUpdate(due_day=due_day)
    with pytest.raises(ValidationError):
        CreditCardIn(
            account_id=uuid4(),
            name="Card",
            brand="visa",
            due_day=due_day,
            last_four_digits="1234",
        )
