from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.domains.invoices.constants import CategorySource, InvoiceRowKind

# Import unified transaction schema from transactions domain
from app.domains.transactions.schemas import TransactionData


# Credit Card Installment Option
class CreditCardInstallmentOption(BaseModel):
    months: int
    total: str


# Credit Card Next Due Info
class CreditCardNextDueInfo(BaseModel):
    amount: str
    balance: str


# One invoice row with what the parser understood about it. Every extra field
# is optional, so invoices stored before these fields existed still validate.
class InvoiceTransactionData(TransactionData):
    kind: Optional[InvoiceRowKind] = None
    category: Optional[str] = None  # suggestion: a user tag name or a generic one
    category_key: Optional[str] = None  # stable id: "food", "transport", ...
    category_source: Optional[CategorySource] = None
    installment_number: Optional[int] = Field(default=None, ge=1)
    installment_total: Optional[int] = Field(default=None, ge=1)
    card_last4: Optional[str] = None
    invoice_row: Optional[int] = Field(default=None, ge=1)
    source_page: Optional[int] = Field(default=None, ge=1)


# Credit Card Raw Invoice (unified input/output)
class CreditCardRawInvoice(BaseModel):
    total_due: str
    due_date: str
    period: str
    min_payment: str
    installment_options: List[CreditCardInstallmentOption]
    transactions: List[InvoiceTransactionData]
    # Payments of previous invoices. Kept apart so they are never imported as
    # spending or income: they move money from an account to the card.
    payments: List[InvoiceTransactionData] = Field(default_factory=list)
    opening_balance: Optional[str] = None
    language: Optional[str] = None
    next_due_info: Optional[CreditCardNextDueInfo] = None
    import_audit: Optional[Dict[str, Any]] = None


# Schema for creating an invoice (what frontend/AI sends)
class InvoiceIn(BaseModel):
    competence_month: Optional[date] = None
    source_hash: Optional[str] = None
    credit_card_id: UUID
    raw_invoice: CreditCardRawInvoice


class InvoiceCompetenceUpdate(BaseModel):
    competence_month: date


# Schema for updating an invoice (partial fields)
class InvoiceUpdateIn(BaseModel):
    competence_month: Optional[date] = None
    credit_card_id: Optional[UUID] = None
    raw_invoice: Optional[CreditCardRawInvoice] = None
    is_paid: Optional[bool] = None


# 🎓 STRUCTURED FILTERING SCHEMA
class InvoiceFilters(BaseModel):
    """
    Structured filter schema for invoice queries.

    Benefits over individual parameters:
    - ✅ Type safety through Pydantic validation
    - ✅ Easy to extend without breaking existing code
    - ✅ Self-documenting filter capabilities
    - ✅ Consistent with other domain filtering patterns
    - ✅ Reusable across multiple service methods
    """

    # Resource filters
    credit_card_id: Optional[UUID] = None  # Filter by specific credit card
    broker_id: Optional[UUID] = None  # Filter by specific broker

    # Status filters
    is_paid: Optional[bool] = None  # Filter by payment status
    is_deleted: Optional[bool] = False  # Include deleted invoices (default: exclude)

    # Date range filters (for created_at)
    date_from: Optional[datetime] = None  # Created after this date
    date_to: Optional[datetime] = None  # Created before this date

    # Amount filters (from raw_invoice total_due)
    amount_min: Optional[float] = None  # Minimum total due amount
    amount_max: Optional[float] = None  # Maximum total due amount

    # Period filter (from raw_invoice period)
    period_contains: Optional[str] = None  # Partial match in period field

    # Sorting options
    sort_by: Optional[str] = "created_at"  # created_at, updated_at, is_paid
    sort_order: Optional[str] = "desc"  # desc (newest first) or asc

    # Pagination (embedded in filter for convenience)
    page: int = 1
    per_page: int = 10


# Schema for API responses (what users see)
class Invoice(BaseModel):
    competence_month: Optional[date] = None
    id: UUID
    credit_card_id: UUID
    broker_id: UUID
    raw_invoice: CreditCardRawInvoice
    is_deleted: bool
    is_paid: bool
    user_id: UUID
    # Missing fields from model
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    due_date: Optional[datetime] = None
    total_amount: Optional[float] = None
    created_at: datetime
    updated_at: datetime
    # Rows already saved as transactions
    saved_row_count: int = 0

    class Config:
        from_attributes = True


# Pagination metadata
class PaginationMeta(BaseModel):
    has_next: bool
    has_previous: bool
    page: int
    per_page: int
    total: int


# Response with pagination
class InvoiceListResponse(BaseModel):
    data: List[Invoice]
    meta: PaginationMeta
