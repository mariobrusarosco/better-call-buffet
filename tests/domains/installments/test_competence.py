"""Every installment counts in a month (competência): the plan keeps the month
installment 1 counts in, and each next one counts a month later."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError as PydanticValidationError

from app.domains.installments.schemas import InstallmentPlanCreate
from app.domains.installments.service import InstallmentService


def plan(first_competence_month, count=4, start=date(2026, 10, 24)):
    return SimpleNamespace(
        id=uuid4(),
        installment_count=count,
        total_amount=400.0,
        start_date=start,
        first_competence_month=first_competence_month,
    )


def test_each_installment_counts_a_month_after_the_one_before():
    installments = InstallmentService(MagicMock())._generate_installments(
        plan(date(2026, 11, 1))
    )

    assert [i.competence_month for i in installments] == [
        date(2026, 11, 1),
        date(2026, 12, 1),
        date(2027, 1, 1),
        date(2027, 2, 1),
    ]
    # The due dates still follow the purchase date
    assert installments[0].due_date == date(2026, 10, 24)


def test_a_plan_saved_before_months_were_kept_leaves_them_empty():
    installments = InstallmentService(MagicMock())._generate_installments(
        plan(None, count=2)
    )

    assert [i.competence_month for i in installments] == [None, None]


def test_a_new_plan_must_say_which_month_it_starts_in():
    with pytest.raises(PydanticValidationError):
        InstallmentPlanCreate(
            name="Clothes",
            total_amount=400.0,
            installment_count=4,
            start_date="2026-10-24",
        )


def test_the_first_month_is_kept_as_the_first_of_the_month():
    created = InstallmentPlanCreate(
        name="Clothes",
        total_amount=400.0,
        installment_count=4,
        start_date="2026-10-24",
        first_competence_month="2026-11-17",
        category_id=uuid4(),
    )

    assert created.first_competence_month == date(2026, 11, 1)
