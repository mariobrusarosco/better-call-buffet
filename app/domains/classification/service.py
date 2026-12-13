from datetime import date, datetime, time
from typing import Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.error_handlers import NotFoundError, ValidationError
from app.domains.categories.models import Category, CategoryGroup
from app.domains.categories.repository import CategoryRepository, normalize_name
from app.domains.categories.service import CategoryService
from app.domains.classification.models import CategoryTypeMapping, ClassificationEvent
from app.domains.classification.repository import ClassificationRepository
from app.domains.classification.schemas import (
    FamilyResponse,
    SourceStats,
    StarterCategoryPreview,
    StarterGroupPreview,
    StarterSetResponse,
    StatsResponse,
    TaxonomyResponse,
    TypeResponse,
)
from app.domains.classification.starter_set import STARTER_SET
from app.domains.classification.taxonomy import (
    FAMILIES,
    TAXONOMY_VERSION,
    family_of,
    is_known_key,
)

# The order rows are suggested in: the user's own rules first, AI last
SOURCE_ORDER = ("vendor_rule", "vendor_history", "type_mapping", "ai")


def get_taxonomy() -> TaxonomyResponse:
    return TaxonomyResponse(
        version=TAXONOMY_VERSION,
        families=[
            FamilyResponse(
                key=family.key,
                kind=family.kind,
                label_en=family.label_en,
                label_pt=family.label_pt,
                types=[
                    TypeResponse(
                        key=type_.key,
                        label_en=type_.label_en,
                        label_pt=type_.label_pt,
                        ambiguous=type_.ambiguous,
                    )
                    for type_ in family.types
                ],
            )
            for family in FAMILIES
        ],
    )


def get_starter_set() -> StarterSetResponse:
    return StarterSetResponse(
        groups=[
            StarterGroupPreview(
                name=group.name,
                kind=group.kind,
                categories=[
                    StarterCategoryPreview(
                        name=category.name,
                        taxonomy_keys=list(category.taxonomy_keys),
                    )
                    for category in group.categories
                ],
            )
            for group in STARTER_SET
        ]
    )


class ClassificationService:
    def __init__(self, db: Session):
        self.db = db
        self.repository = ClassificationRepository(db)
        self.categories = CategoryService(db)

    def list_mappings(self, user_id: UUID) -> List[CategoryTypeMapping]:
        return self.repository.list_mappings(user_id)

    def set_mapping(
        self,
        user_id: UUID,
        taxonomy_key: str,
        category_id: Optional[UUID],
        commit: bool = True,
    ) -> Optional[CategoryTypeMapping]:
        """Point a type or family at one category, or clear it with None.

        commit=False only flushes, for callers saving more in one transaction.
        """
        family = family_of(taxonomy_key)
        if not family or not is_known_key(taxonomy_key):
            raise NotFoundError(
                message=f"Unknown type '{taxonomy_key}'", error_code="TYPE_NOT_FOUND"
            )
        mapping = self.repository.get_mapping(user_id, taxonomy_key)

        if category_id is None:
            if mapping:
                self.db.delete(mapping)
                self._done(commit)
            return None

        category = self.categories.get_category(category_id, user_id)
        # Stricter than a single row: one income row may go to an expense
        # category (a refund), but every salary may not.
        if category.kind != family.kind:
            raise ValidationError(
                message=(
                    f"'{taxonomy_key}' can't go to the {category.kind} "
                    f"category '{category.name}'"
                ),
                error_code="CATEGORY_KIND_MISMATCH",
            )
        if mapping:
            mapping.category_id = category.id
        else:
            mapping = CategoryTypeMapping(
                user_id=user_id, taxonomy_key=taxonomy_key, category_id=category.id
            )
            self.db.add(mapping)
        self._done(commit)
        self.db.refresh(mapping)
        return mapping

    def stats(self, user_id: UUID, since: Optional[date] = None) -> StatsResponse:
        """Outcomes of saved rows by source and confidence, best sources first."""
        query = self.db.query(
            ClassificationEvent.source,
            ClassificationEvent.confidence,
            ClassificationEvent.outcome,
            func.count(),
        ).filter(ClassificationEvent.user_id == user_id)
        if since:
            query = query.filter(
                ClassificationEvent.created_at >= datetime.combine(since, time.min)
            )
        groups: Dict[Tuple[Optional[str], Optional[str]], SourceStats] = {}
        for source, confidence, outcome, count in query.group_by(
            ClassificationEvent.source,
            ClassificationEvent.confidence,
            ClassificationEvent.outcome,
        ):
            row = groups.setdefault(
                (source, confidence),
                SourceStats(source=source, confidence=confidence),
            )
            if outcome in ("accepted", "changed", "dismissed", "manual"):
                setattr(row, outcome, getattr(row, outcome) + count)
            row.total += count
        order = {s: i for i, s in enumerate(SOURCE_ORDER)}
        levels = {c: i for i, c in enumerate(("high", "medium", "low"))}
        rows = sorted(
            groups.values(),
            key=lambda r: (
                order.get(r.source or "", len(order)),
                levels.get(r.confidence or "", len(levels)),
            ),
        )
        return StatsResponse(since=since, rows=rows)

    def _done(self, commit: bool) -> None:
        if commit:
            self.db.commit()
        else:
            self.db.flush()

    def create_starter_set(self, user_id: UUID) -> List[CategoryTypeMapping]:
        """Create the starter groups, categories and their mappings at once.

        Only for a user with no categories: merging into a set the user built
        would guess at names that already mean something to them.
        """
        if CategoryRepository(self.db).list_categories(user_id):
            raise ValidationError(
                message="The starter set is only for an account with no categories",
                error_code="CATEGORIES_ALREADY_EXIST",
            )
        for group_spec in STARTER_SET:
            group = CategoryGroup(
                user_id=user_id,
                name=group_spec.name,
                normalized_name=normalize_name(group_spec.name),
                kind=group_spec.kind,
            )
            self.db.add(group)
            self.db.flush()
            for spec in group_spec.categories:
                category = Category(
                    user_id=user_id,
                    name=spec.name,
                    normalized_name=normalize_name(spec.name),
                    kind=group_spec.kind,
                    group_id=group.id,
                )
                self.db.add(category)
                self.db.flush()
                for key in spec.taxonomy_keys:
                    self.db.add(
                        CategoryTypeMapping(
                            user_id=user_id, taxonomy_key=key, category_id=category.id
                        )
                    )
        self.db.commit()
        return self.repository.list_mappings(user_id)
