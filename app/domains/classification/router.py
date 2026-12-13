from datetime import date
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.core.config import get_settings
from app.core.dependencies import get_current_user_id, get_deprecated_ai_client
from app.db.connection_and_session import get_db_session
from app.domains.classification.models import CategoryTypeMapping
from app.domains.classification.review import ReviewService
from app.domains.classification.schemas import (
    ImportKind,
    MappingResponse,
    MappingsResponse,
    MappingUpdate,
    SavedRowsResponse,
    SaveReviewRequest,
    SaveReviewResponse,
    StarterSetResponse,
    StatsResponse,
    SuggestionsRequest,
    SuggestionsResponse,
    TaxonomyResponse,
)
from app.domains.classification.service import (
    ClassificationService,
    get_starter_set,
    get_taxonomy,
)
from app.domains.classification.suggestions import SuggestionService
from app.domains.transactions.repository import TransactionRepository

router = APIRouter()


def _mappings(rows: List[CategoryTypeMapping]) -> MappingsResponse:
    return MappingsResponse(
        mappings=[MappingResponse.model_validate(row) for row in rows]
    )


@router.get("/types", response_model=TaxonomyResponse)
def list_types():
    """Every family and type a transaction can be. The same for all users."""
    return get_taxonomy()


@router.get("/mappings", response_model=MappingsResponse)
def list_mappings(
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    return _mappings(ClassificationService(db).list_mappings(user_id))


@router.put("/mappings/{taxonomy_key}", response_model=None)
def set_mapping(
    taxonomy_key: str,
    data: MappingUpdate,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    """Send a type or family to one category; a null category removes it."""
    mapping = ClassificationService(db).set_mapping(
        user_id, taxonomy_key, data.category_id
    )
    if mapping is None:
        return Response(status_code=204)
    return MappingResponse.model_validate(mapping)


@router.get("/starter-set", response_model=StarterSetResponse)
def preview_starter_set():
    """The ready-made categories, to show before creating them."""
    return get_starter_set()


@router.post("/starter-set", response_model=MappingsResponse, status_code=201)
def create_starter_set(
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    return _mappings(ClassificationService(db).create_starter_set(user_id))


@router.post("/suggestions", response_model=SuggestionsResponse)
async def suggest(
    data: SuggestionsRequest,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
    ai_client: DeprecatedAIClient = Depends(get_deprecated_ai_client),
):
    """A vendor, a category and a review section for each import row."""
    settings = get_settings()
    service = SuggestionService(
        db,
        ai_client,
        ai_enabled=settings.CLASSIFICATION_AI_ENABLED,
        ai_model=settings.classification_ai_model,
    )
    return await service.suggest(data, user_id)


@router.post("/save-review", response_model=SaveReviewResponse)
def save_review(
    data: SaveReviewRequest,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    """Save reviewed rows with their vendors, and what the user taught."""
    return ReviewService(db).save(data, user_id)


@router.get("/stats", response_model=StatsResponse)
def stats(
    since: Optional[date] = Query(None, description="Only rows saved from this day"),
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    """How often each source's suggestions were kept, changed or dismissed."""
    return ClassificationService(db).stats(user_id, since)


@router.get("/imports/{kind}/{import_id}/saved-rows", response_model=SavedRowsResponse)
def saved_rows(
    kind: ImportKind,
    import_id: UUID,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    """Rows of an invoice or statement already saved: a reopened review skips them."""
    rows = TransactionRepository(db).saved_rows(kind, import_id, user_id)
    return SavedRowsResponse(rows=rows)
