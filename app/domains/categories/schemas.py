from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

CategoryKind = Literal["expense", "income"]

# Groups inside groups stop here, so a tree can't grow without bounds.
MAX_GROUP_DEPTH = 10


def _clean_name(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("Name can't be empty")
    return value


class _Named(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value):
        return _clean_name(value)


class _Renamable(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value):
        return _clean_name(value)


class CategoryCreate(_Named):
    kind: CategoryKind
    group_id: Optional[UUID] = None


class CategoryUpdate(_Renamable):
    # null takes the category out of its group
    group_id: Optional[UUID] = None


class CategoryResponse(BaseModel):
    id: UUID
    name: str
    kind: CategoryKind
    group_id: Optional[UUID] = None
    transaction_count: int = 0

    class Config:
        from_attributes = True


class GroupCreate(_Named):
    kind: CategoryKind
    parent_id: Optional[UUID] = None


class GroupUpdate(_Renamable):
    # null moves the group to the top level
    parent_id: Optional[UUID] = None


class GroupResponse(BaseModel):
    id: UUID
    name: str
    kind: CategoryKind
    parent_id: Optional[UUID] = None

    class Config:
        from_attributes = True


class PersonCreate(_Named):
    pass


class PersonUpdate(_Named):
    pass


class PersonResponse(BaseModel):
    id: UUID
    name: str
    is_me: bool
    transaction_count: int = 0

    class Config:
        from_attributes = True


class ClassificationResponse(BaseModel):
    """Everything the pickers and the Spending page need, in one call."""

    categories: List[CategoryResponse]
    groups: List[GroupResponse]
    people: List[PersonResponse]


class TagCombination(BaseModel):
    """A set of old tags and the transactions that had exactly that set."""

    tag_names: List[str]
    transaction_count: int
    expense_count: int
    income_count: int
    sample_descriptions: List[str]


class MappingResponse(BaseModel):
    combinations: List[TagCombination]


class MappingApply(BaseModel):
    tag_names: List[str] = Field(min_length=1)
    category_id: Optional[UUID] = None
    person_id: Optional[UUID] = None


class MappingApplyResponse(BaseModel):
    updated_count: int
    # Transactions left for later: their type doesn't fit the category
    skipped_count: int
