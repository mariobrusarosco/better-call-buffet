from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.domains.categories.models import Category, CategoryGroup, Person
from app.domains.transactions.models import Transaction


def normalize_name(name: str) -> str:
    return name.strip().casefold()


class CategoryRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---- categories ----

    def list_categories(self, user_id: UUID) -> List[Category]:
        return (
            self.db.query(Category)
            .filter(Category.user_id == user_id)
            .order_by(Category.kind, Category.name)
            .all()
        )

    def get_category(self, category_id: UUID, user_id: UUID) -> Optional[Category]:
        return (
            self.db.query(Category)
            .filter(Category.id == category_id, Category.user_id == user_id)
            .first()
        )

    def category_name_taken(
        self, user_id: UUID, name: str, exclude_id: Optional[UUID] = None
    ) -> bool:
        query = self.db.query(Category.id).filter(
            Category.user_id == user_id,
            Category.normalized_name == normalize_name(name),
        )
        if exclude_id:
            query = query.filter(Category.id != exclude_id)
        return query.first() is not None

    def move_category_transactions(
        self, user_id: UUID, from_id: UUID, to_id: Optional[UUID]
    ) -> None:
        self.db.query(Transaction).filter(
            Transaction.user_id == user_id, Transaction.category_id == from_id
        ).update({Transaction.category_id: to_id}, synchronize_session=False)

    # ---- groups ----

    def list_groups(self, user_id: UUID) -> List[CategoryGroup]:
        return (
            self.db.query(CategoryGroup)
            .filter(CategoryGroup.user_id == user_id)
            .order_by(CategoryGroup.kind, CategoryGroup.name)
            .all()
        )

    def get_group(self, group_id: UUID, user_id: UUID) -> Optional[CategoryGroup]:
        return (
            self.db.query(CategoryGroup)
            .filter(CategoryGroup.id == group_id, CategoryGroup.user_id == user_id)
            .first()
        )

    def group_name_taken(
        self, user_id: UUID, name: str, exclude_id: Optional[UUID] = None
    ) -> bool:
        query = self.db.query(CategoryGroup.id).filter(
            CategoryGroup.user_id == user_id,
            CategoryGroup.normalized_name == normalize_name(name),
        )
        if exclude_id:
            query = query.filter(CategoryGroup.id != exclude_id)
        return query.first() is not None

    def reparent_child_groups(
        self, group_id: UUID, new_parent_id: Optional[UUID]
    ) -> None:
        self.db.query(CategoryGroup).filter(CategoryGroup.parent_id == group_id).update(
            {CategoryGroup.parent_id: new_parent_id}, synchronize_session=False
        )

    # ---- people ----

    def list_people(self, user_id: UUID) -> List[Person]:
        return (
            self.db.query(Person)
            .filter(Person.user_id == user_id)
            .order_by(Person.is_me.desc(), Person.name)
            .all()
        )

    def get_person(self, person_id: UUID, user_id: UUID) -> Optional[Person]:
        return (
            self.db.query(Person)
            .filter(Person.id == person_id, Person.user_id == user_id)
            .first()
        )

    def get_me(self, user_id: UUID) -> Optional[Person]:
        return (
            self.db.query(Person)
            .filter(Person.user_id == user_id, Person.is_me.is_(True))
            .first()
        )

    def person_name_taken(
        self, user_id: UUID, name: str, exclude_id: Optional[UUID] = None
    ) -> bool:
        query = self.db.query(Person.id).filter(
            Person.user_id == user_id,
            Person.normalized_name == normalize_name(name),
        )
        if exclude_id:
            query = query.filter(Person.id != exclude_id)
        return query.first() is not None

    def move_person_transactions(
        self, user_id: UUID, from_id: UUID, to_id: Optional[UUID]
    ) -> None:
        self.db.query(Transaction).filter(
            Transaction.user_id == user_id, Transaction.person_id == from_id
        ).update({Transaction.person_id: to_id}, synchronize_session=False)

    # ---- usage counts ----

    def count_transactions_by(self, column: Any, user_id: UUID) -> Dict[UUID, int]:
        rows = (
            self.db.query(column, func.count())
            .filter(
                Transaction.user_id == user_id,
                Transaction.is_deleted.is_(False),
                column.isnot(None),
            )
            .group_by(column)
            .all()
        )
        return {key: count for key, count in rows}
