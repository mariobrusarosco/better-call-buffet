from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session
from app.domains.classification.models import CategoryTypeMapping
from app.domains.classification.schemas import (
    MappingResponse,
    MappingsResponse,
    MappingUpdate,
    StarterSetResponse,
    TaxonomyResponse,
)
from app.domains.classification.service import (
    ClassificationService,
    get_starter_set,
    get_taxonomy,
)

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
