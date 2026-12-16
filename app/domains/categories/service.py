from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.error_handlers import NotFoundError, ValidationError
from app.domains.budgets.freezing import freeze_ended_months, release
from app.domains.categories.models import Category, CategoryGroup, Person
from app.domains.categories.repository import CategoryRepository, normalize_name
from app.domains.categories.schemas import (
    MAX_GROUP_DEPTH,
    CategoryCreate,
    CategoryResponse,
    CategoryUpdate,
    ClassificationResponse,
    GroupCreate,
    GroupResponse,
    GroupUpdate,
    PersonCreate,
    PersonResponse,
    PersonUpdate,
)
from app.domains.transactions.constants import MovementType

ME = "Me"


def category_fits(category_kind: str, movement_type: Optional[str]) -> bool:
    """Expenses take expense categories. Income takes either kind: an expense
    category on income is a refund, and lowers that category's spending.
    Transfers and investments take either kind too; spending doesn't count
    them."""
    if movement_type == MovementType.EXPENSE.value:
        return category_kind == "expense"
    return True


class CategoryService:
    def __init__(self, db: Session):
        self.db = db
        self.repository = CategoryRepository(db)

    # ---- everything at once ----

    def get_classification(self, user_id: UUID) -> ClassificationResponse:
        self.ensure_me(user_id)
        return ClassificationResponse(
            categories=[
                CategoryResponse.model_validate(c)
                for c in self.repository.list_categories(user_id)
            ],
            groups=[
                GroupResponse.model_validate(g)
                for g in self.repository.list_groups(user_id)
            ],
            people=[
                PersonResponse.model_validate(p)
                for p in self.repository.list_people(user_id)
            ],
        )

    # ---- categories ----

    def get_category(self, category_id: UUID, user_id: UUID) -> Category:
        category = self.repository.get_category(category_id, user_id)
        if not category:
            raise NotFoundError(
                message="Category not found", error_code="CATEGORY_NOT_FOUND"
            )
        return category

    def create_category(self, data: CategoryCreate, user_id: UUID) -> Category:
        # Ended budget months keep the tree they had
        freeze_ended_months(self.db, user_id)
        self._check_category_name(user_id, data.name)
        if data.group_id:
            self._check_group_for(data.group_id, data.kind, user_id)
        category = Category(
            user_id=user_id,
            name=data.name,
            normalized_name=normalize_name(data.name),
            kind=data.kind,
            group_id=data.group_id,
            icon=data.icon,
            color=data.color,
        )
        return self._save(category)

    def update_category(
        self, category_id: UUID, data: CategoryUpdate, user_id: UUID
    ) -> Category:
        category = self.get_category(category_id, user_id)
        freeze_ended_months(self.db, user_id)
        changes = data.model_dump(exclude_unset=True)
        if changes.get("name"):
            self._check_category_name(user_id, changes["name"], category.id)
            category.name = changes["name"]
            category.normalized_name = normalize_name(changes["name"])
        if "group_id" in changes:
            if changes["group_id"]:
                self._check_group_for(changes["group_id"], category.kind, user_id)
            category.group_id = changes["group_id"]
        if "icon" in changes:
            category.icon = changes["icon"]
        if "color" in changes:
            category.color = changes["color"]
        return self._save(category)

    def delete_category(
        self, category_id: UUID, user_id: UUID, move_to: Optional[UUID] = None
    ) -> None:
        """Delete a category. Its transactions move to `move_to`, or become
        uncategorized when it's not given."""
        category = self.get_category(category_id, user_id)
        if move_to:
            if move_to == category.id:
                raise ValidationError(
                    message="Pick another category to move the transactions to",
                    error_code="CATEGORY_MOVE_TO_ITSELF",
                )
            target = self.get_category(move_to, user_id)
            if target.kind != category.kind:
                raise ValidationError(
                    message="Transactions can only move to a category of the same kind",
                    error_code="CATEGORY_KIND_MISMATCH",
                )
        # Its limits go back to the total; ended months keep them
        release(self.db, user_id, str(category.name), category_id=category.id)
        self.repository.move_category_transactions(user_id, category.id, move_to)
        self.db.delete(category)
        self.db.commit()

    def _check_category_name(
        self, user_id: UUID, name: str, exclude_id: Optional[UUID] = None
    ) -> None:
        if self.repository.category_name_taken(user_id, name, exclude_id):
            raise ValidationError(
                message=f"A category named '{name}' already exists",
                error_code="CATEGORY_ALREADY_EXISTS",
            )

    def _check_group_for(self, group_id: UUID, kind: str, user_id: UUID) -> None:
        group = self.get_group(group_id, user_id)
        if group.kind != kind:
            raise ValidationError(
                message=f"An {kind} category can't go in an {group.kind} group",
                error_code="GROUP_KIND_MISMATCH",
            )

    # ---- groups ----

    def get_group(self, group_id: UUID, user_id: UUID) -> CategoryGroup:
        group = self.repository.get_group(group_id, user_id)
        if not group:
            raise NotFoundError(message="Group not found", error_code="GROUP_NOT_FOUND")
        return group

    def create_group(self, data: GroupCreate, user_id: UUID) -> CategoryGroup:
        # Ended budget months keep the tree they had
        freeze_ended_months(self.db, user_id)
        self._check_group_name(user_id, data.name)
        group = CategoryGroup(
            user_id=user_id,
            name=data.name,
            normalized_name=normalize_name(data.name),
            kind=data.kind,
            parent_id=None,
            icon=data.icon,
            color=data.color,
        )
        if data.parent_id:
            self._check_parent(group, data.parent_id, user_id)
            group.parent_id = data.parent_id
        return self._save(group)

    def update_group(
        self, group_id: UUID, data: GroupUpdate, user_id: UUID
    ) -> CategoryGroup:
        group = self.get_group(group_id, user_id)
        freeze_ended_months(self.db, user_id)
        changes = data.model_dump(exclude_unset=True)
        if changes.get("name"):
            self._check_group_name(user_id, changes["name"], group.id)
            group.name = changes["name"]
            group.normalized_name = normalize_name(changes["name"])
        if "parent_id" in changes:
            if changes["parent_id"]:
                self._check_parent(group, changes["parent_id"], user_id)
            group.parent_id = changes["parent_id"]
        if "icon" in changes:
            group.icon = changes["icon"]
        if "color" in changes:
            group.color = changes["color"]
        return self._save(group)

    def delete_group(self, group_id: UUID, user_id: UUID) -> None:
        """Delete a group. Its categories leave the group, and the groups
        inside it move up to its parent."""
        group = self.get_group(group_id, user_id)
        # Its limits go back to the total; ended months keep them
        release(self.db, user_id, str(group.name), group_id=group.id)
        self.repository.reparent_child_groups(group.id, group.parent_id)
        self.db.delete(group)
        self.db.commit()

    def _check_group_name(
        self, user_id: UUID, name: str, exclude_id: Optional[UUID] = None
    ) -> None:
        if self.repository.group_name_taken(user_id, name, exclude_id):
            raise ValidationError(
                message=f"A group named '{name}' already exists",
                error_code="GROUP_ALREADY_EXISTS",
            )

    def _check_parent(
        self, group: CategoryGroup, parent_id: UUID, user_id: UUID
    ) -> None:
        parent = self.get_group(parent_id, user_id)
        if parent.kind != group.kind:
            raise ValidationError(
                message=f"An {group.kind} group can't go in an {parent.kind} group",
                error_code="GROUP_KIND_MISMATCH",
            )
        groups = {g.id: g for g in self.repository.list_groups(user_id)}
        parents = {gid: g.parent_id for gid, g in groups.items()}

        # The parent can't be the group itself or one of the groups inside it.
        ancestor: Optional[UUID] = parent.id
        depth_above = 0
        while ancestor is not None:
            if group.id is not None and ancestor == group.id:
                raise ValidationError(
                    message="A group can't go inside itself",
                    error_code="GROUP_CYCLE",
                )
            depth_above += 1
            ancestor = parents.get(ancestor)

        if depth_above + self._height(group.id, parents) > MAX_GROUP_DEPTH:
            raise ValidationError(
                message=f"Groups can nest at most {MAX_GROUP_DEPTH} levels deep",
                error_code="GROUP_TOO_DEEP",
            )

    @staticmethod
    def _height(group_id: Optional[UUID], parents: Dict[UUID, Any]) -> int:
        """Levels from this group down to its deepest descendant, itself included."""
        if group_id is None:
            return 1
        children: Dict[Any, List[UUID]] = {}
        for gid, pid in parents.items():
            children.setdefault(pid, []).append(gid)

        def height(gid: UUID) -> int:
            return 1 + max((height(c) for c in children.get(gid, [])), default=0)

        return height(group_id)

    # ---- people ----

    def ensure_me(self, user_id: UUID) -> Person:
        """Every user has a "Me", created the first time it's needed."""
        me = self.repository.get_me(user_id)
        if me:
            return me
        name = ME
        if self.repository.person_name_taken(user_id, name):
            name = f"{ME} (you)"
        me = Person(
            user_id=user_id,
            name=name,
            normalized_name=normalize_name(name),
            is_me=True,
        )
        self.db.add(me)
        try:
            self.db.commit()
        except IntegrityError:
            # Another request created it first.
            self.db.rollback()
            existing = self.repository.get_me(user_id)
            if existing is None:
                raise
            return existing
        self.db.refresh(me)
        return me

    def get_person(self, person_id: UUID, user_id: UUID) -> Person:
        person = self.repository.get_person(person_id, user_id)
        if not person:
            raise NotFoundError(
                message="Person not found", error_code="PERSON_NOT_FOUND"
            )
        return person

    def create_person(self, data: PersonCreate, user_id: UUID) -> Person:
        self.ensure_me(user_id)
        self._check_person_name(user_id, data.name)
        person = Person(
            user_id=user_id,
            name=data.name,
            normalized_name=normalize_name(data.name),
            icon=data.icon,
            color=data.color,
        )
        return self._save(person)

    def update_person(
        self, person_id: UUID, data: PersonUpdate, user_id: UUID
    ) -> Person:
        person = self.get_person(person_id, user_id)
        changes = data.model_dump(exclude_unset=True)
        if changes.get("name"):
            self._check_person_name(user_id, changes["name"], person.id)
            person.name = changes["name"]
            person.normalized_name = normalize_name(changes["name"])
        if "icon" in changes:
            person.icon = changes["icon"]
        if "color" in changes:
            person.color = changes["color"]
        return self._save(person)

    def delete_person(
        self, person_id: UUID, user_id: UUID, move_to: Optional[UUID] = None
    ) -> None:
        """Delete a person. Their transactions move to `move_to`, or to Me."""
        person = self.get_person(person_id, user_id)
        if person.is_me:
            raise ValidationError(
                message="Me can't be deleted", error_code="PERSON_IS_ME"
            )
        target: Optional[UUID] = None  # no person means Me
        if move_to:
            if move_to == person.id:
                raise ValidationError(
                    message="Pick another person to move the transactions to",
                    error_code="PERSON_MOVE_TO_ITSELF",
                )
            target_person = self.get_person(move_to, user_id)
            target = None if target_person.is_me else target_person.id
        self.repository.move_person_transactions(user_id, person.id, target)
        self.db.delete(person)
        self.db.commit()

    def _check_person_name(
        self, user_id: UUID, name: str, exclude_id: Optional[UUID] = None
    ) -> None:
        if self.repository.person_name_taken(user_id, name, exclude_id):
            raise ValidationError(
                message=f"A person named '{name}' already exists",
                error_code="PERSON_ALREADY_EXISTS",
            )

    # ---- transactions ----

    def check_transaction_classification(
        self,
        user_id: UUID,
        movement_type: Optional[str],
        category_id: Optional[UUID],
        person_id: Optional[UUID],
    ) -> None:
        """Category and person on a transaction must be the user's, and the
        category must fit the transaction's type."""
        if isinstance(movement_type, MovementType):
            movement_type = movement_type.value
        if category_id:
            category = self.repository.get_category(category_id, user_id)
            if not category:
                raise ValidationError(
                    message="Category not found", error_code="CATEGORY_NOT_FOUND"
                )
            if not category_fits(category.kind, movement_type):
                raise ValidationError(
                    message=(
                        f"An {category.kind} category can't go on "
                        f"a {movement_type} transaction"
                    ),
                    error_code="CATEGORY_KIND_MISMATCH",
                )
        if person_id and not self.repository.get_person(person_id, user_id):
            raise ValidationError(
                message="Person not found", error_code="PERSON_NOT_FOUND"
            )

    # ---- helpers ----

    def _save(self, entity: Any) -> Any:
        self.db.add(entity)
        try:
            self.db.commit()
        except IntegrityError as error:
            self.db.rollback()
            raise ValidationError(
                message="That name is already used", error_code="NAME_ALREADY_EXISTS"
            ) from error
        self.db.refresh(entity)
        return entity
