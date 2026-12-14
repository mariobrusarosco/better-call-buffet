from datetime import date, datetime, time
from typing import Dict, Optional, Tuple
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.error_handlers import ValidationError
from app.domains.categories.models import Category, CategoryGroup
from app.domains.categories.repository import CategoryRepository, normalize_name
from app.domains.categories.service import CategoryService
from app.domains.classification.models import ClassificationEvent
from app.domains.classification.schemas import (
    SourceStats,
    StarterCategoryPreview,
    StarterGroupPreview,
    StarterSetResponse,
    StatsResponse,
)
from app.domains.classification.starter_set import STARTER_SET

# Stats order: the user's own rules, then the AI. The middle two only appear
# on rows saved before the AI decided everything (ADR 016).
SOURCE_ORDER = ("vendor_rule", "vendor_history", "type_mapping", "ai")


def get_starter_set() -> StarterSetResponse:
    return StarterSetResponse(
        groups=[
            StarterGroupPreview(
                name=group.name,
                kind=group.kind,
                categories=[
                    StarterCategoryPreview(name=category.name)
                    for category in group.categories
                ],
            )
            for group in STARTER_SET
        ]
    )


class ClassificationService:
    def __init__(self, db: Session):
        self.db = db
        self.categories = CategoryService(db)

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

    def create_starter_set(self, user_id: UUID) -> int:
        """Create the starter groups and categories at once; how many categories.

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
        self.db.commit()
        return sum(len(group.categories) for group in STARTER_SET)
