from datetime import date, datetime
from enum import Enum
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.domains.vendors.schemas import VendorResponse


class InstallmentPlanStatus(str, Enum):
    active = "active"
    finished = "finished"
    cancelled = "cancelled"


class InstallmentStatus(str, Enum):
    pending = "pending"
    linked = "linked"


class InstallmentBase(BaseModel):
    number: int
    amount: float
    due_date: date
    # The month it counts in; empty on plans saved before months were kept
    competence_month: Optional[date] = None
    status: InstallmentStatus = InstallmentStatus.pending


class InstallmentUpdate(BaseModel):
    """Payload for updating an individual installment's projected data."""

    amount: Optional[float] = None
    due_date: Optional[date] = None
    status: Optional[InstallmentStatus] = None


class InstallmentPayment(BaseModel):
    """The transaction that paid an installment."""

    id: UUID
    description: str
    date: datetime
    amount: float

    class Config:
        from_attributes = True


class InstallmentResponse(InstallmentBase):
    id: UUID
    plan_id: UUID
    transaction_id: Optional[UUID] = None
    paid_by: Optional[InstallmentPayment] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class InstallmentPlanBase(BaseModel):
    name: str
    description: Optional[str] = None
    total_amount: float
    installment_count: int = Field(gt=0)
    start_date: date
    # The month installment 1 counts in; empty on plans saved before months
    # were kept
    first_competence_month: Optional[date] = None
    vendor_id: Optional[UUID] = None
    credit_card_id: Optional[UUID] = None
    # The expense category its installments count in; empty on plans saved
    # before plans had one
    category_id: Optional[UUID] = None
    status: InstallmentPlanStatus = InstallmentPlanStatus.active


class InstallmentPlanCreate(InstallmentPlanBase):
    # A new plan always says which month its first installment counts in,
    # and which category its installments count in
    first_competence_month: date
    category_id: UUID

    @field_validator("first_competence_month")
    @classmethod
    def first_day_of_month(cls, value: date) -> date:
        return value.replace(day=1)


class InstallmentPlanUpdate(BaseModel):
    """Partial update of a plan's details.

    Amounts and schedule (total_amount, installment_count, start_date) are not
    editable here: the generated installments would no longer add up. Adjust a
    single installment with PATCH /installments/{installment_id} instead.

    `description`, `vendor_id` and `credit_card_id` accept null to clear them.
    `category_id` can change, not be cleared.
    """

    name: Optional[str] = Field(default=None, min_length=1)
    description: Optional[str] = None
    status: Optional[InstallmentPlanStatus] = None
    vendor_id: Optional[UUID] = None
    credit_card_id: Optional[UUID] = None
    category_id: Optional[UUID] = None

    @field_validator("category_id")
    @classmethod
    def validate_category(cls, value: Optional[UUID]) -> UUID:
        if value is None:
            raise ValueError("category_id cannot be cleared")
        return value

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: Optional[str]) -> str:
        if value is None:
            raise ValueError("name cannot be null")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name cannot be empty")
        return cleaned

    @field_validator("status")
    @classmethod
    def validate_status(
        cls, value: Optional[InstallmentPlanStatus]
    ) -> InstallmentPlanStatus:
        if value is None:
            raise ValueError("status cannot be null")
        return value


class InstallmentPlanResponse(InstallmentPlanBase):
    id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime

    # Nested objects
    vendor: Optional[VendorResponse] = None
    # We include installments optionally to avoid massive payloads in lists
    installments: Optional[List[InstallmentResponse]] = None

    class Config:
        from_attributes = True


class InstallmentFilters(BaseModel):
    """Filters for installment plans."""

    status: Optional[InstallmentPlanStatus] = None
    vendor_id: Optional[UUID] = None
    credit_card_id: Optional[UUID] = None

    # Pagination
    page: int = 1
    per_page: int = 20


class InstallmentPlanListMeta(BaseModel):
    total: int
    page: int = 1
    per_page: int = 20
    has_next: bool = False
    has_previous: bool = False


class InstallmentPlanListResponse(BaseModel):
    data: List[InstallmentPlanResponse]
    meta: InstallmentPlanListMeta

    class Config:
        from_attributes = True


class LinkInstallmentRequest(BaseModel):
    """Payload for linking a transaction to a specific installment."""

    transaction_id: UUID
