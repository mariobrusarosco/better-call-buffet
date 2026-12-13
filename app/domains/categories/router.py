from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user_id
from app.db.connection_and_session import get_db_session
from app.domains.categories.schemas import (
    CategoryCreate,
    CategoryResponse,
    CategoryUpdate,
    ClassificationResponse,
    GroupCreate,
    GroupResponse,
    GroupUpdate,
    MappingApply,
    MappingApplyResponse,
    MappingResponse,
    PersonCreate,
    PersonResponse,
    PersonUpdate,
)
from app.domains.categories.service import CategoryService

router = APIRouter()


@router.get("", response_model=ClassificationResponse)
def get_classification(
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    """All categories, groups and people, with how many transactions use each."""
    return CategoryService(db).get_classification(user_id)


@router.post("", response_model=CategoryResponse, status_code=201)
def create_category(
    data: CategoryCreate,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    return CategoryService(db).create_category(data, user_id)


@router.patch("/{category_id}", response_model=CategoryResponse)
def update_category(
    category_id: UUID,
    data: CategoryUpdate,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    return CategoryService(db).update_category(category_id, data, user_id)


@router.delete("/{category_id}", status_code=204)
def delete_category(
    category_id: UUID,
    move_to: Optional[UUID] = Query(
        None,
        description="Category its transactions move to; none leaves them uncategorized",
    ),
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    CategoryService(db).delete_category(category_id, user_id, move_to)


@router.post("/groups", response_model=GroupResponse, status_code=201)
def create_group(
    data: GroupCreate,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    return CategoryService(db).create_group(data, user_id)


@router.patch("/groups/{group_id}", response_model=GroupResponse)
def update_group(
    group_id: UUID,
    data: GroupUpdate,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    return CategoryService(db).update_group(group_id, data, user_id)


@router.delete("/groups/{group_id}", status_code=204)
def delete_group(
    group_id: UUID,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    """Its categories leave the group; groups inside it move up a level."""
    CategoryService(db).delete_group(group_id, user_id)


@router.post("/people", response_model=PersonResponse, status_code=201)
def create_person(
    data: PersonCreate,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    return CategoryService(db).create_person(data, user_id)


@router.patch("/people/{person_id}", response_model=PersonResponse)
def update_person(
    person_id: UUID,
    data: PersonUpdate,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    return CategoryService(db).update_person(person_id, data, user_id)


@router.delete("/people/{person_id}", status_code=204)
def delete_person(
    person_id: UUID,
    move_to: Optional[UUID] = Query(
        None, description="Person their transactions move to; none moves them to Me"
    ),
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    CategoryService(db).delete_person(person_id, user_id, move_to)


@router.get("/mapping", response_model=MappingResponse)
def get_mapping(
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    """Old tag combinations still waiting for a category and a person."""
    return CategoryService(db).get_mapping(user_id)


@router.post("/mapping", response_model=MappingApplyResponse)
def apply_mapping(
    data: MappingApply,
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
):
    return CategoryService(db).apply_mapping(data, user_id)
