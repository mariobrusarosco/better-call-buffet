"""Every transaction has a competence month: typed ones say it, statement rows
take their date's month, invoice rows take the invoice's."""

from datetime import date, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.core.error_handlers import ValidationError
from app.domains.transactions.schemas import TransactionUpdate
from app.domains.transactions.service import TransactionService


def build_service():
    service = TransactionService(MagicMock())
    service.repository = MagicMock()
    return service


def test_a_typed_transaction_keeps_the_month_it_was_given():
    data = {"date": datetime(2026, 10, 28), "competence_month": date(2026, 11, 1)}

    build_service()._prepare_invoice_transaction(data, uuid4())

    assert data["competence_month"] == date(2026, 11, 1)


def test_a_typed_transaction_without_a_month_is_refused():
    data = {"date": datetime(2026, 10, 28), "competence_month": None}

    with pytest.raises(ValidationError) as error:
        build_service()._prepare_invoice_transaction(data, uuid4())

    assert error.value.error_code == "COMPETENCE_MONTH_REQUIRED"


def test_a_statement_row_counts_in_its_date_month():
    data = {
        "date": datetime(2026, 10, 28),
        "competence_month": None,
        "statement_id": uuid4(),
    }

    build_service()._prepare_invoice_transaction(data, uuid4())

    assert data["competence_month"] == date(2026, 10, 1)


def test_an_update_cannot_clear_the_month():
    with pytest.raises(ValidationError) as error:
        build_service().update_transaction(
            uuid4(), uuid4(), TransactionUpdate(competence_month=None)
        )

    assert error.value.error_code == "COMPETENCE_MONTH_REQUIRED"
