from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


# Input schemas
class CreditCardIn(BaseModel):
    account_id: UUID
    name: str
    brand: str
    due_day: Optional[int] = Field(default=None, ge=1, le=31)
    last_four_digits: str
    credit_limit: float = 0.0
    is_active: bool = True


class CreditCardUpdate(BaseModel):
    """Partial update: only the fields sent are changed."""

    name: Optional[str] = Field(default=None, min_length=1)
    brand: Optional[str] = Field(default=None, min_length=1)
    last_four_digits: Optional[str] = Field(default=None, max_length=4)
    credit_limit: Optional[float] = Field(default=None, ge=0)
    # null clears the due day
    due_day: Optional[int] = Field(default=None, ge=1, le=31)
    is_active: Optional[bool] = None

    @field_validator("name", "brand", "is_active")
    @classmethod
    def reject_null(cls, value):
        # These columns are NOT NULL: they can be omitted, but not cleared
        if value is None:
            raise ValueError("can't be null")
        return value


# Response schemas
class CreditCardResponse(BaseModel):
    """Single credit card response schema"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_id: UUID
    broker_id: UUID
    user_id: UUID
    name: str
    brand: str
    last_four_digits: str
    credit_limit: float = 0.0
    due_day: Optional[int] = None
    is_active: bool = True
    is_deleted: bool = False
    invoices: List[UUID] = []


class CreditCardListMeta(BaseModel):
    total: int
    page: int = 1
    per_page: int = 20
    has_next: bool = False
    has_previous: bool = False


class CreditCardListResponse(BaseModel):
    data: List[CreditCardResponse]
    meta: CreditCardListMeta


# Future: Enhanced filtering schemas
class CreditCardFilters(BaseModel):
    credit_card_id: Optional[UUID] = None
    is_active: Optional[bool] = None
    is_deleted: Optional[bool] = False  # Default: don't show deleted
    account_id: Optional[UUID] = None
    card_brand: Optional[str] = None
    name_contains: Optional[str] = None  # Partial name search

    # Sorting options
    sort_by: Optional[str] = "name"  # name, due_day, created_at
    sort_order: Optional[str] = "asc"  # asc, desc


class CreditCardSort(BaseModel):
    """Sorting options for credit cards"""

    field: str = "name"  # name, due_day, created_at
    order: str = "asc"  # asc, desc
