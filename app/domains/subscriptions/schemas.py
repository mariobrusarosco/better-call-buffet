from datetime import date, datetime
from enum import Enum
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel

from app.domains.vendors.schemas import VendorResponse


class BillingCycle(str, Enum):
    weekly = "weekly"
    monthly = "monthly"
    quarterly = "quarterly"
    yearly = "yearly"


class SubscriptionBase(BaseModel):
    name: str
    amount: float
    billing_cycle: BillingCycle
    next_due_date: date
    vendor_id: Optional[UUID] = None
    # Paid from an account or a credit card, not both
    account_id: Optional[UUID] = None
    credit_card_id: Optional[UUID] = None
    is_active: bool = True


class SubscriptionCreate(SubscriptionBase):
    pass


class SubscriptionUpdate(BaseModel):
    name: Optional[str] = None
    amount: Optional[float] = None
    billing_cycle: Optional[BillingCycle] = None
    next_due_date: Optional[date] = None
    vendor_id: Optional[UUID] = None
    # Sending either one replaces the payment source: the one left out is cleared
    account_id: Optional[UUID] = None
    credit_card_id: Optional[UUID] = None
    is_active: Optional[bool] = None


class SubscriptionResponse(SubscriptionBase):
    id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime

    # Computed status
    is_paid_this_cycle: bool = False

    # Nested objects
    vendor: Optional[VendorResponse] = None

    class Config:
        from_attributes = True


class SubscriptionFilters(BaseModel):
    is_active: Optional[bool] = None
    vendor_id: Optional[UUID] = None

    # Pagination
    page: int = 1
    per_page: int = 20


class MonthlyForecastItem(BaseModel):
    month: str
    amount: float


class SubscriptionSummary(BaseModel):
    monthly_burn_rate: float
    yearly_projection: float
    due_next_30_days: float
    active_count: int
    monthly_forecast: List[MonthlyForecastItem]


class SubscriptionListMeta(BaseModel):
    total: int
    page: int = 1
    per_page: int = 20
    has_next: bool = False
    has_previous: bool = False
    summary: Optional[SubscriptionSummary] = None


class SubscriptionListResponse(BaseModel):
    data: List[SubscriptionResponse]
    meta: SubscriptionListMeta

    class Config:
        from_attributes = True


class LinkPaymentRequest(BaseModel):
    transaction_id: UUID


class UpcomingPaymentResponse(BaseModel):
    """Represents a single projected future payment (Subscription or Installment)."""

    id: UUID  # Original Subscription ID or Installment ID
    name: str  # Subscription name or Plan name
    vendor: Optional[VendorResponse] = None
    amount: float
    due_date: date
    source_type: str = "subscription"  # "subscription" or "installment"


class UpcomingPaymentsListResponse(BaseModel):
    """List of all projected future subscription payments."""

    data: List[UpcomingPaymentResponse]
    total: int
