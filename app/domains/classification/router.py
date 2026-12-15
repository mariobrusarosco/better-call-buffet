from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.core.config import get_settings
from app.core.dependencies import get_current_user_id, get_deprecated_ai_client
from app.db.connection_and_session import get_db_session
from app.domains.classification.installments import InstallmentFinder
from app.domains.classification.review import ReviewService
from app.domains.classification.schemas import (
    ImportKind,
    SavedInstallmentMatch,
    SavedInstallmentMatchesResponse,
    SavedInstallmentPayment,
    SavedRowsResponse,
    SaveReviewRequest,
    SaveReviewResponse,
    StarterSetCreated,
    StarterSetResponse,
    StatsResponse,
    SuggestionsRequest,
    SuggestionsResponse,
)
from app.domains.classification.service import ClassificationService, get_starter_set
from app.domains.classification.suggestions import SuggestionService
from app.domains.transactions.repository import TransactionRepository

router = APIRouter()


@router.get("/starter-set", response_model=StarterSetResponse)
def preview_starter_set():
    """The ready-made categories, to show before creating them."""
    return get_starter_set()


@router.post("/starter-set", response_model=StarterSetCreated, status_code=201)
def create_starter_set(
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    count = ClassificationService(db).create_starter_set(user_id)
    return StarterSetCreated(categories=count)


@router.post("/suggestions", response_model=SuggestionsResponse)
async def suggest(
    data: SuggestionsRequest,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
    ai_client: DeprecatedAIClient = Depends(get_deprecated_ai_client),
):
    """A vendor, a category and a review section for each import row, and
    the installment it pays, if any."""
    settings = get_settings()
    service = SuggestionService(
        db,
        ai_client,
        ai_enabled=settings.CLASSIFICATION_AI_ENABLED,
        ai_model=settings.classification_ai_model,
        embedding_model=settings.classification_embedding_model,
        reasoning_effort=settings.classification_reasoning_effort,
        find_installments=True,
    )
    return await service.suggest(data, user_id)


@router.post("/installment-matches", response_model=SavedInstallmentMatchesResponse)
async def installment_matches(
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
    ai_client: DeprecatedAIClient = Depends(get_deprecated_ai_client),
):
    """Saved transactions that look like they paid an open installment. Runs
    the AI, so it is asked for, never loaded with a page."""
    settings = get_settings()
    if not settings.CLASSIFICATION_AI_ENABLED:
        return SavedInstallmentMatchesResponse(matches=[])
    matches, _ = await InstallmentFinder(
        db,
        ai_client,
        settings.classification_ai_model,
        settings.classification_reasoning_effort,
    ).find_in_saved(user_id)
    return SavedInstallmentMatchesResponse(
        matches=[
            SavedInstallmentMatch(
                transaction=SavedInstallmentPayment.model_validate(transaction),
                installment=suggestion,
            )
            for transaction, suggestion in matches
        ]
    )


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
