from abc import ABC
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

# Import transaction schema from transactions domain
from app.domains.invoices.constants import InvoiceRowKind
from app.domains.transactions.schemas import TransactionData


class AIResponse(BaseModel, ABC):
    """Base class for all AI responses"""

    provider: str = Field(description="AI provider used")
    model: str = Field(description="Model used for generation")
    success: bool = Field(description="Whether the request was successful")
    error: Optional[str] = Field(default=None, description="Error message if failed")


# ============================================================================
# CREDIT CARD INVOICE MODELS (Credit card specific)
# ============================================================================


class InstallmentOption(BaseModel):
    """Credit card installment option"""

    months: int = Field(description="Number of months")
    total: str = Field(description="Total amount for installment")


class NextDueInfo(BaseModel):
    """Next payment due information for credit cards"""

    amount: str = Field(description="Next payment amount")
    balance: str = Field(description="Current balance")


class InvoiceRowSuggestion(TransactionData):
    """One invoice row as the AI reads it. The parser re-checks every field."""

    kind: InvoiceRowKind = Field(
        description="purchase | refund | cashback | payment | fee | interest | tax | credit"
    )
    category: Optional[str] = Field(
        default=None,
        description="Suggested category, preferably one of the user's categories",
    )
    installment_number: Optional[int] = Field(
        default=None, description="Current installment, e.g. 2 in 'PARC 02/10'"
    )
    installment_total: Optional[int] = Field(
        default=None, description="Number of installments, e.g. 10 in 'PARC 02/10'"
    )


class CreditCardInvoiceData(BaseModel):
    """Structured credit card invoice data"""

    total_due: str = Field(description="Total amount due on the credit card")
    due_date: str = Field(description="Payment due date")
    period: str = Field(description="Billing period")
    min_payment: str = Field(description="Minimum payment amount")
    opening_balance: Optional[str] = Field(
        default=None, description="Previous invoice balance, when printed"
    )
    installment_options: List[InstallmentOption] = Field(
        default_factory=list, description="Available installment payment options"
    )
    payments: List[InvoiceRowSuggestion] = Field(
        default_factory=list,
        description="Payments of previous invoices; never purchases",
    )
    transactions: List[InvoiceRowSuggestion] = Field(
        default_factory=list, description="List of transactions"
    )
    next_due_info: Optional[NextDueInfo] = Field(
        default=None, description="Information about next payment due"
    )


# ============================================================================
# BANK STATEMENT MODELS (Bank account specific)
# ============================================================================


class BankStatementData(BaseModel):
    """Structured bank account statement data"""

    period: str = Field(
        description="Statement period (e.g., '01/01/2025 - 31/01/2025')"
    )
    opening_balance: str = Field(
        default="", description="Opening balance at start of period"
    )
    closing_balance: str = Field(description="Closing balance at end of period")
    transactions: List[TransactionData] = Field(
        default_factory=list, description="List of transactions with signed amounts"
    )


# ============================================================================
# LEGACY/COMPATIBILITY MODEL (For backward compatibility)
# ============================================================================


class FinancialData(BaseModel):
    """
    Legacy financial document data model.

    DEPRECATED: Use CreditCardInvoiceData or BankStatementData instead.
    Kept for backward compatibility with existing code.
    """

    period: str = Field(description="Billing/statement period")

    # Credit card fields (optional for bank statements)
    total_due: str = Field(default="", description="Total amount due")
    due_date: str = Field(default="", description="Payment due date")
    min_payment: str = Field(default="", description="Minimum payment amount")
    installment_options: List[InstallmentOption] = Field(default_factory=list)
    next_due_info: Optional[NextDueInfo] = Field(default=None)

    # Bank statement fields (optional for credit cards)
    opening_balance: str = Field(
        default="", description="Opening balance (bank statements)"
    )
    closing_balance: str = Field(
        default="", description="Closing balance (bank statements)"
    )

    # Common fields
    transactions: List[TransactionData] = Field(default_factory=list)


# ============================================================================
# RESPONSE MODELS
# ============================================================================


class FinancialParsingResponse(AIResponse):
    """Response from financial document parsing"""

    data: Optional[FinancialData] = Field(
        default=None, description="Parsed financial data"
    )
    invoice: Optional[CreditCardInvoiceData] = Field(
        default=None, description="Credit card invoice as parsed, with every field"
    )
    raw_response: Optional[str] = Field(default=None, description="Raw AI response")


# ============================================================================
# IMPORT CLASSIFICATION
# ============================================================================


class RowClassification(BaseModel):
    """What the AI decides for one import row: its vendor and its category (one
    of the user's, or a new one for the user to approve)."""

    index: int = Field(description="Position of the row in the request")
    followed: Optional[int] = Field(
        description=(
            'The "n" of the similar_saved row whose answer you follow, or null '
            "when none is the same payee"
        )
    )
    vendor: Optional[str] = Field(
        description=(
            "Who the money went to or came from: one of the user's vendors "
            "written exactly as listed, or a short name. null when unknown"
        )
    )
    category: Optional[str] = Field(
        description=(
            "One of the user's categories written exactly as listed, or a short "
            "new one. null when nothing fits"
        )
    )
    group: Optional[str] = Field(
        description="For a new category, the group it would sit in, or null"
    )
    confidence: Literal["high", "medium", "low"] = Field(
        description="high: clear; medium: likely; low: a guess"
    )
    reason: str = Field(
        description=(
            "One short sentence the user will read; name the saved transaction "
            "you followed, if any"
        )
    )


class RowClassifications(BaseModel):
    rows: List[RowClassification]


class InstallmentMatch(BaseModel):
    """One import row that pays an installment, and the plan it pays."""

    index: int = Field(description="Position of the row in the request")
    number: int = Field(
        description='Which installment the row is: the 2 in "Parcela 2/8"'
    )
    count: int = Field(
        description='How many installments the purchase has: the 8 in "Parcela 2/8"'
    )
    plan: Optional[int] = Field(
        description=(
            'The "n" of the user\'s plan that is the same purchase, or null when '
            "none is"
        )
    )
    name: Optional[str] = Field(
        description=(
            "When plan is null: a short name for a new plan, the store and what "
            "was bought when the description says. null otherwise"
        )
    )
    reason: str = Field(description="One short sentence the user will read")


class InstallmentMatches(BaseModel):
    rows: List[InstallmentMatch]


class TokenUsage(BaseModel):
    """Tokens one AI call used. Reasoning tokens are billed as output and are
    already counted in output_tokens; cached input is counted in input_tokens."""

    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0

    def plus(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            cached_input_tokens=self.cached_input_tokens + other.cached_input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            reasoning_tokens=self.reasoning_tokens + other.reasoning_tokens,
        )


class RowClassificationResponse(AIResponse):
    rows: List[RowClassification] = Field(default_factory=list)
    # None: the provider doesn't report it
    usage: Optional[TokenUsage] = None


class InstallmentMatchResponse(AIResponse):
    rows: List[InstallmentMatch] = Field(default_factory=list)
    # None: the provider doesn't report it
    usage: Optional[TokenUsage] = None
