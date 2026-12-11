import pytest
from sqlalchemy import text

from app.core.error_handlers import ValidationError
from app.domains.categories.schemas import (
    CategoryCreate,
    CategoryUpdate,
    GroupCreate,
    GroupUpdate,
    MappingApply,
    PersonCreate,
)
from app.domains.categories.service import CategoryService
from app.domains.transactions.models import Transaction
from app.domains.transactions.schemas import TransactionUpdate
from app.domains.transactions.service import TransactionService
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
    return make_world(db, "categories-integration@example.test")


@pytest.fixture
def service(db):
    return CategoryService(db)


def test_me_is_created_once_and_counts_transactions_with_no_person(db, world, service):
    world.add(10)
    world.add(20)

    first = service.get_classification(world.user.id)
    second = service.get_classification(world.user.id)

    assert [p.name for p in second.people] == ["Me"]
    assert first.people[0].id == second.people[0].id
    assert second.people[0].transaction_count == 2


def test_category_names_are_unique_ignoring_case(world, service):
    service.create_category(
        CategoryCreate(name="Pharmacy", kind="expense"), world.user.id
    )

    with pytest.raises(ValidationError):
        service.create_category(
            CategoryCreate(name=" pharmacy ", kind="income"), world.user.id
        )


def test_a_category_only_goes_in_a_group_of_its_kind(world, service):
    health = service.create_group(
        GroupCreate(name="Health", kind="expense"), world.user.id
    )
    salary = service.create_category(
        CategoryCreate(name="Salary", kind="income"), world.user.id
    )

    with pytest.raises(ValidationError):
        service.update_category(
            salary.id, CategoryUpdate(group_id=health.id), world.user.id
        )


def test_groups_cannot_loop_or_nest_past_ten_levels(world, service):
    user_id = world.user.id
    top = service.create_group(GroupCreate(name="G1", kind="expense"), user_id)
    parent = top
    for level in range(2, 11):
        parent = service.create_group(
            GroupCreate(name=f"G{level}", kind="expense", parent_id=parent.id), user_id
        )

    with pytest.raises(ValidationError):  # an 11th level
        service.create_group(
            GroupCreate(name="G11", kind="expense", parent_id=parent.id), user_id
        )
    with pytest.raises(ValidationError):  # G1 inside its own descendant
        service.update_group(top.id, GroupUpdate(parent_id=parent.id), user_id)


def test_deleting_a_group_keeps_its_categories_and_lifts_its_groups(world, service):
    user_id = world.user.id
    essentials = service.create_group(
        GroupCreate(name="Essentials", kind="expense"), user_id
    )
    health = service.create_group(
        GroupCreate(name="Health", kind="expense", parent_id=essentials.id), user_id
    )
    pharmacy = service.create_category(
        CategoryCreate(name="Pharmacy", kind="expense", group_id=essentials.id), user_id
    )

    service.delete_group(essentials.id, user_id)

    result = service.get_classification(user_id)
    assert {g.name: g.parent_id for g in result.groups} == {"Health": None}
    assert [(c.id, c.group_id) for c in result.categories] == [(pharmacy.id, None)]
    assert health.id in {g.id for g in result.groups}


def test_deleting_a_category_moves_or_uncategorizes_its_transactions(
    db, world, service
):
    user_id = world.user.id
    pharmacy = service.create_category(
        CategoryCreate(name="Pharmacy", kind="expense"), user_id
    )
    health = service.create_category(
        CategoryCreate(name="Health plan", kind="expense"), user_id
    )
    salary = service.create_category(
        CategoryCreate(name="Salary", kind="income"), user_id
    )
    moved = world.add(50, category_id=pharmacy.id)

    with pytest.raises(ValidationError):  # other kind
        service.delete_category(pharmacy.id, user_id, move_to=salary.id)

    service.delete_category(pharmacy.id, user_id, move_to=health.id)
    db.refresh(moved)
    assert moved.category_id == health.id

    service.delete_category(health.id, user_id)
    db.refresh(moved)
    assert moved.category_id is None


def test_deleting_a_person_moves_their_transactions_and_me_stays(db, world, service):
    user_id = world.user.id
    me = service.ensure_me(user_id)
    mother = service.create_person(PersonCreate(name="Mother"), user_id)
    sister = service.create_person(PersonCreate(name="Sister"), user_id)
    to_sister = world.add(30, person_id=mother.id)
    to_me = world.add(40, person_id=sister.id)

    service.delete_person(mother.id, user_id, move_to=sister.id)
    db.refresh(to_sister)
    assert to_sister.person_id == sister.id

    service.delete_person(sister.id, user_id)
    db.refresh(to_me)
    assert to_me.person_id is None  # no person means Me

    with pytest.raises(ValidationError):
        service.delete_person(me.id, user_id)


def _tag(db, transaction, *names):
    for name in names:
        db.execute(
            text(
                "INSERT INTO legacy_transaction_tags (transaction_id, tag_name) "
                "VALUES (:id, :name)"
            ),
            {"id": transaction.id, "name": name},
        )


def test_mapping_gives_exact_tag_sets_a_category_and_person(db, world, service):
    user_id = world.user.id
    uber = world.add(25, description="Uber trip")
    uber_refund = world.add(5, movement_type="income", description="Uber refund")
    home = world.add(100, description="Condo")
    _tag(db, uber, "personal", "uber")
    _tag(db, uber_refund, "uber", "personal")
    _tag(db, home, "home", "personal")

    combos = service.get_mapping(user_id).combinations
    assert [(c.tag_names, c.expense_count, c.income_count) for c in combos] == [
        (["personal", "uber"], 1, 1),
        (["home", "personal"], 1, 0),
    ]

    transport = service.create_category(
        CategoryCreate(name="Transport", kind="expense"), user_id
    )
    mother = service.create_person(PersonCreate(name="Mother"), user_id)
    result = service.apply_mapping(
        MappingApply(
            tag_names=["uber", "personal"],
            category_id=transport.id,
            person_id=mother.id,
        ),
        user_id,
    )

    assert (result.updated_count, result.skipped_count) == (2, 0)
    db.refresh(uber)
    db.refresh(uber_refund)
    db.refresh(home)
    assert (uber.category_id, uber.person_id) == (transport.id, mother.id)
    # Income with an expense category is a refund of that category.
    assert uber_refund.category_id == transport.id
    assert home.category_id is None
    assert [c.tag_names for c in service.get_mapping(user_id).combinations] == [
        ["home", "personal"]
    ]


def test_mapping_leaves_expenses_when_the_category_is_for_income(db, world, service):
    user_id = world.user.id
    expense = world.add(10)
    income = world.add(1000, movement_type="income")
    _tag(db, expense, "job")
    _tag(db, income, "job")
    salary = service.create_category(
        CategoryCreate(name="Salary", kind="income"), user_id
    )

    result = service.apply_mapping(
        MappingApply(tag_names=["job"], category_id=salary.id), user_id
    )

    assert (result.updated_count, result.skipped_count) == (1, 1)
    combos = service.get_mapping(user_id).combinations
    assert [(c.tag_names, c.expense_count) for c in combos] == [(["job"], 1)]


def test_transactions_reject_a_category_of_the_wrong_kind(db, world, service):
    salary = service.create_category(
        CategoryCreate(name="Salary", kind="income"), world.user.id
    )
    expense = world.add(10)

    with pytest.raises(ValidationError):
        TransactionService(db).update_transaction(
            expense.id, world.user.id, TransactionUpdate(category_id=salary.id)
        )


def test_changing_the_type_drops_a_category_that_no_longer_fits(db, world, service):
    salary = service.create_category(
        CategoryCreate(name="Salary", kind="income"), world.user.id
    )
    income = world.add(1000, movement_type="income", category_id=salary.id)

    TransactionService(db).update_transaction(
        income.id, world.user.id, TransactionUpdate(movement_type="expense")
    )

    refreshed = db.get(Transaction, income.id)
    db.refresh(refreshed)
    assert refreshed.movement_type == "expense"
    assert refreshed.category_id is None
