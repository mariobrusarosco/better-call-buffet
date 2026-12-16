from datetime import date
from datetime import date as date_type
from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.domains.transactions.schemas import TransactionBulkIn, TransactionBulkResponse


class StarterCategoryPreview(BaseModel):
    name: str


class StarterGroupPreview(BaseModel):
    name: str
    kind: Literal["expense", "income"]
    categories: List[StarterCategoryPreview]


class StarterSetResponse(BaseModel):
    groups: List[StarterGroupPreview]


class StarterSetCreated(BaseModel):
    # How many categories were created
    categories: int


# ---- suggestions ----

ImportKind = Literal["invoice", "statement"]
# Suggestions now come from "vendor_rule" or "ai"; the other two are kept for
# rows saved before (ADR 016)
Source = Literal["vendor_rule", "vendor_history", "type_mapping", "ai"]
Confidence = Literal["high", "medium", "low"]
Section = Literal["needs_you", "suggested", "auto_filled"]
Teach = Literal["once", "vendor"]


class SourceStats(BaseModel):
    # None: nothing was suggested, the user picked (or left) the category
    source: Optional[Source] = None
    confidence: Optional[Confidence] = None
    accepted: int = 0
    changed: int = 0
    dismissed: int = 0
    manual: int = 0
    total: int = 0


class StatsResponse(BaseModel):
    """How the suggestions did on saved rows, by where they came from."""

    since: Optional[date] = None
    rows: List[SourceStats]


class SavedRowsResponse(BaseModel):
    # Row numbers of the import already saved as transactions
    rows: List[int]


class ImportRef(BaseModel):
    kind: ImportKind
    # The invoice or statement; null for rows not saved anywhere yet
    id: Optional[UUID] = None


class SuggestionRowIn(BaseModel):
    # Echoed back, to match answers to rows
    key: str = Field(min_length=1, max_length=100)
    description: str = Field(max_length=500)
    amount: float
    movement_type: Literal["expense", "income", "transfer", "investment"] = "expense"
    # Invoice rows: "purchase", "payment", "fee", ...
    kind: Optional[str] = None
    # When the row happened; a new installment plan is dated from it
    date: Optional[date_type] = None


class SuggestionsRequest(BaseModel):
    import_ref: ImportRef = Field(alias="import")
    rows: List[SuggestionRowIn] = Field(max_length=1000)

    model_config = {"populate_by_name": True}


class VendorSuggestion(BaseModel):
    id: Optional[UUID] = None
    # The vendor's name, or the proposed name for a new one
    name: Optional[str] = None
    # For a vendor that doesn't exist yet
    proposed_name: Optional[str] = None
    match: Optional[Literal["alias", "name", "new"]] = None


class CategorySuggestion(BaseModel):
    id: Optional[UUID] = None
    source: Optional[Source] = None
    confidence: Optional[Confidence] = None
    # One line saying why, e.g. "Uber's usual category"
    reason: Optional[str] = None
    # A new category the AI recommends (id is null): created only if the user
    # approves it
    proposed_name: Optional[str] = None
    proposed_kind: Optional[Literal["expense", "income"]] = None
    proposed_group: Optional[str] = None


class InstallmentSuggestion(BaseModel):
    """The row pays installment `number` of `count`. "link": of the user's
    plan, still pending. "new_plan": of a purchase with no plan yet, to create
    with the row as that installment. Linked only when the user accepts."""

    kind: Literal["link", "new_plan"]
    number: int
    count: int
    reason: Optional[str] = None
    plan_id: Optional[UUID] = None
    plan_name: Optional[str] = None
    installment_id: Optional[UUID] = None
    # The plan to create: its installment `number` falls on the row's date
    name: Optional[str] = None
    amount: Optional[float] = None
    start_date: Optional[date_type] = None
    # The month installment 1 counts in: the import's month, `number - 1`
    # months back
    first_competence_month: Optional[date_type] = None
    credit_card_id: Optional[UUID] = None


class SavedInstallmentPayment(BaseModel):
    """A saved transaction, as the user will recognize it."""

    id: UUID
    description: str
    date: datetime
    amount: float

    model_config = {"from_attributes": True}


class SavedInstallmentMatch(BaseModel):
    """A saved transaction that looks like it paid an open installment."""

    transaction: SavedInstallmentPayment
    installment: InstallmentSuggestion


class SavedInstallmentMatchesResponse(BaseModel):
    matches: List[SavedInstallmentMatch]


class SuggestionRowOut(BaseModel):
    key: str
    vendor: VendorSuggestion
    category: CategorySuggestion
    section: Section
    # Who the row is for: copied from the saved row the AI followed. None is Me
    person_id: Optional[UUID] = None
    # Ask "Fill Uber automatically from now on?"
    offer_autopilot: bool = False
    # Set when the row pays an installment
    installment: Optional[InstallmentSuggestion] = None


class SuggestionsResponse(BaseModel):
    rows: List[SuggestionRowOut]


# ---- save review ----


class ReviewVendor(BaseModel):
    """An existing vendor, or a new one to create."""

    id: Optional[UUID] = None
    new_name: Optional[str] = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def one_of(self):
        if bool(self.id) == bool(self.new_name):
            raise ValueError("Give a vendor id or a new vendor name")
        return self


class SuggestionEcho(BaseModel):
    """What was suggested for the row, to record what the user did with it."""

    category_id: Optional[UUID] = None
    source: Optional[Source] = None
    confidence: Optional[Confidence] = None


class ReviewRow(TransactionBulkIn):
    key: str = Field(min_length=1, max_length=100)
    vendor: Optional[ReviewVendor] = None
    suggestion: Optional[SuggestionEcho] = None
    teach: Optional[Teach] = None
    # A pending installment the user accepted: linked once the row is saved
    installment_id: Optional[UUID] = None


class SaveReviewRequest(BaseModel):
    import_ref: ImportRef = Field(alias="import")
    rows: List[ReviewRow] = Field(min_length=1, max_length=1000)
    autopilot_vendor_ids: List[UUID] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class CreatedVendor(BaseModel):
    id: UUID
    name: str


class SaveReviewResponse(TransactionBulkResponse):
    created_vendors: List[CreatedVendor] = Field(default_factory=list)
