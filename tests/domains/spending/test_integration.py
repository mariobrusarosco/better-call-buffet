from datetime import date
from decimal import Decimal

import pytest

from app.core.error_handlers import ValidationError
from app.domains.categories.schemas import CategoryCreate, PersonCreate
from app.domains.categories.service import CategoryService
from app.domains.spending.service import SpendingService
from tests.domains.sample_world import close_session, make_world, open_session


@pytest.fixture
def db():
    connection, outer, session = open_session()
    try:
        yield session
    finally:
        close_session(connection, outer, session)


@pytest.fixture
def world(db):
    return make_world(db, "spending-integration@example.test")


def test_month_totals_add_up_by_category_and_person(db, world):
    user_id = world.user.id
    categories = CategoryService(db)
    me = categories.ensure_me(user_id)
    mother = categories.create_person(PersonCreate(name="Mother"), user_id)
    pharmacy = categories.create_category(
        CategoryCreate(name="Pharmacy", kind="expense"), user_id
    )
    salary = categories.create_category(
        CategoryCreate(name="Salary", kind="income"), user_id
    )

    world.add(180, category_id=pharmacy.id, person_id=mother.id)
    world.add(95, category_id=pharmacy.id)  # no person: Me
    world.add(5, category_id=pharmacy.id, person_id=me.id)  # Me, set explicitly
    world.add(20, movement_type="income", category_id=pharmacy.id)  # refund
    world.add(42)  # uncategorized
    world.add(5000, movement_type="income", category_id=salary.id)
    # Left out: ignored, deleted, another month, a transfer
    world.add(999, category_id=pharmacy.id, ignored=True)
    world.add(999, category_id=pharmacy.id, is_deleted=True)
    world.add(999, category_id=pharmacy.id, day=date(2026, 10, 31))
    world.add(999, movement_type="transfer")
    # Counted by competência: an October purchase on November's invoice
    world.add(
        7,
        category_id=pharmacy.id,
        day=date(2026, 10, 28),
        competence_month=date(2026, 11, 1),
    )

    result = SpendingService(db).get_month(user_id, "2026-11")

    expenses = {(c.category_id, c.person_id): c.total for c in result.expenses}
    assert expenses == {
        (pharmacy.id, mother.id): Decimal("180.00"),
        (pharmacy.id, me.id): Decimal("87.00"),  # 95 + 5 + 7 - 20
        (None, me.id): Decimal("42.00"),
    }
    assert result.total_expenses == Decimal("309.00")
    assert [(c.category_id, c.total) for c in result.income] == [
        (salary.id, Decimal("5000.00"))
    ]
    assert result.total_income == Decimal("5000.00")


def test_month_must_be_year_dash_month(db, world):
    with pytest.raises(ValidationError):
        SpendingService(db).get_month(world.user.id, "November")
