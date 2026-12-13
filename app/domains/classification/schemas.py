from datetime import date
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.domains.transactions.schemas import TransactionBulkIn, TransactionBulkResponse


class TypeResponse(BaseModel):
    key: str
    label_en: str
    label_pt: str
    ambiguous: bool


class FamilyResponse(BaseModel):
    key: str
    kind: Literal["expense", "income", "none"]
    label_en: str
    label_pt: str
    types: List[TypeResponse]


class TaxonomyResponse(BaseModel):
    version: int
    families: List[FamilyResponse]


class MappingResponse(BaseModel):
    taxonomy_key: str
    category_id: UUID

    class Config:
        from_attributes = True


class MappingsResponse(BaseModel):
    mappings: List[MappingResponse]


class MappingUpdate(BaseModel):
    # null removes the mapping
    category_id: Optional[UUID] = None


class StarterCategoryPreview(BaseModel):
    name: str
    taxonomy_keys: List[str]


class StarterGroupPreview(BaseModel):
    name: str
    kind: Literal["expense", "income"]
    categories: List[StarterCategoryPreview]


class StarterSetResponse(BaseModel):
    groups: List[StarterGroupPreview]


# ---- suggestions ----

ImportKind = Literal["invoice", "statement"]
Source = Literal["vendor_rule", "vendor_history", "type_mapping", "ai"]
Confidence = Literal["high", "medium", "low"]
Section = Literal["needs_you", "suggested", "auto_filled", "not_spending"]
Teach = Literal["once", "vendor", "type"]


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


class SuggestionsRequest(BaseModel):
    import_ref: ImportRef = Field(alias="import")
    rows: List[SuggestionRowIn] = Field(max_length=1000)

    model_config = {"populate_by_name": True}


class Understanding(BaseModel):
    clean_text: str
    vendor_name: Optional[str] = None
    type_key: Optional[str] = None
    payment_method: Optional[str] = None
    marketplace: Optional[str] = None
    seller: Optional[str] = None
    counterparty: Optional[Literal["business", "person"]] = None
    special: Optional[str] = None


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


class SuggestionRowOut(BaseModel):
    key: str
    understanding: Understanding
    vendor: VendorSuggestion
    category: CategorySuggestion
    section: Section
    # Ask "Fill Uber automatically from now on?"
    offer_autopilot: bool = False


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
    # From the suggestion: what the row reads as. The bank text is learned as
    # the vendor's alias, and "type" teaching maps type_key.
    clean_text: Optional[str] = Field(default=None, max_length=255)
    type_key: Optional[str] = Field(default=None, max_length=50)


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
