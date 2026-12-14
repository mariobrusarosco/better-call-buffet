from typing import Annotated, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

CategoryKind = Literal["expense", "income"]

# Groups inside groups stop here, so a tree can't grow without bounds.
MAX_GROUP_DEPTH = 10

# A category's, group's or person's icon or color: a key from the frontend's lists, such as
# "shopping-cart" or "amber". The API only checks its shape, so the lists can change
# without a deploy.
AppearanceKey = Annotated[
    str, Field(max_length=50, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
]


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
    icon: Optional[AppearanceKey] = None
    color: Optional[AppearanceKey] = None


class CategoryUpdate(_Renamable):
    # null takes the category out of its group
    group_id: Optional[UUID] = None
    # null clears the icon or color
    icon: Optional[AppearanceKey] = None
    color: Optional[AppearanceKey] = None


class CategoryResponse(BaseModel):
    id: UUID
    name: str
    kind: CategoryKind
    group_id: Optional[UUID] = None
    icon: Optional[str] = None
    color: Optional[str] = None

    class Config:
        from_attributes = True


class GroupCreate(_Named):
    kind: CategoryKind
    parent_id: Optional[UUID] = None
    icon: Optional[AppearanceKey] = None
    color: Optional[AppearanceKey] = None


class GroupUpdate(_Renamable):
    # null moves the group to the top level
    parent_id: Optional[UUID] = None
    # null clears the icon or color
    icon: Optional[AppearanceKey] = None
    color: Optional[AppearanceKey] = None


class GroupResponse(BaseModel):
    id: UUID
    name: str
    kind: CategoryKind
    parent_id: Optional[UUID] = None
    icon: Optional[str] = None
    color: Optional[str] = None

    class Config:
        from_attributes = True


class PersonCreate(_Named):
    icon: Optional[AppearanceKey] = None
    color: Optional[AppearanceKey] = None


class PersonUpdate(_Renamable):
    # null clears the icon or color
    icon: Optional[AppearanceKey] = None
    color: Optional[AppearanceKey] = None


class PersonResponse(BaseModel):
    id: UUID
    name: str
    is_me: bool
    icon: Optional[str] = None
    color: Optional[str] = None

    class Config:
        from_attributes = True


class ClassificationResponse(BaseModel):
    """Everything the pickers and the Spending page need, in one call."""

    categories: List[CategoryResponse]
    groups: List[GroupResponse]
    people: List[PersonResponse]
