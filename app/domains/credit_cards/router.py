import logging
from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Path,
    Query,
    UploadFile,
)
from sqlalchemy.orm import Session

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.core.dependencies import get_current_user_id, get_deprecated_ai_client
from app.db.connection_and_session import get_db_session
from app.domains.credit_cards.models import CreditCard
from app.domains.credit_cards.schemas import (
    CreditCardFilters,
    CreditCardIn,
    CreditCardListMeta,
    CreditCardListResponse,
    CreditCardResponse,
    CreditCardUpdate,
)
from app.domains.credit_cards.service import (
    AccountAccessDeniedError,
    AccountNotFoundError,
    CreditCardNameConflictError,
    CreditCardNotFoundError,
    CreditCardService,
)
from app.domains.invoices.schemas import (
    Invoice,
    InvoiceCompetenceUpdate,
    InvoiceFilters,
    InvoiceIn,
    InvoiceListResponse,
    PaginationMeta,
)
from app.domains.invoices.constants import InvoiceLanguage
from app.domains.invoices.service import (
    InvoiceService,
    InvoiceTransactionProcessingError,
)
from app.domains.transactions.schemas import TransactionFilters, TransactionListResponse
from app.domains.transactions.service import TransactionService

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/{credit_card_id}", response_model=CreditCardResponse)
def get_credit_card_by_id(
    credit_card_id: UUID,
    db: Session = Depends(get_db_session),
    current_user_id: UUID = Depends(get_current_user_id),
):
    """
    🎓 Single Credit Card Retrieval Using Filtering System

    This demonstrates how to use the same filtering infrastructure
    for single-item retrieval by filtering on credit_card_id.
    """
    try:
        service = CreditCardService(db)
        filters = CreditCardFilters(credit_card_id=credit_card_id)

        # Use the same filtering method but expect a single result
        credit_cards = service.get_user_unique_credit_card_with_filters(
            current_user_id, filters
        )

        if not credit_cards:
            raise HTTPException(
                status_code=404, detail=f"Credit card {credit_card_id} not found"
            )

        # Return the first (and should be only) result
        return CreditCardResponse.model_validate(credit_cards)

    except HTTPException:
        # Re-raise HTTP exceptions (like 404)
        raise
    except Exception as e:
        logger.error(f"❌ Error retrieving credit card {credit_card_id}: {e}")
        raise HTTPException(status_code=500, detail="Error retrieving credit card")


@router.get("", response_model=CreditCardListResponse)
def get_credit_cards_endpoint(
    account_id: Optional[UUID] = Query(
        None, description="Account ID (required for filtering)"
    ),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    is_deleted: Optional[bool] = Query(False, description="Include deleted cards"),
    card_brand: Optional[str] = Query(
        None, description="Filter by card brand (partial match)"
    ),
    name_contains: Optional[str] = Query(
        None, description="Filter by name (partial match)"
    ),
    sort_by: Optional[str] = Query(
        "name", description="Sort field: name, due_day, created_at"
    ),
    sort_order: Optional[str] = Query("asc", description="Sort order: asc, desc"),
    # Dependencies
    db: Session = Depends(get_db_session),
    current_user_id: UUID = Depends(get_current_user_id),
):
    """
    🎓 Flexible Credit Card Filtering (REUSABLE STRATEGY)

    This endpoint demonstrates the power of reusable filtering logic.
    The same underlying method handles ALL filtering scenarios.

    Examples:
    - GET /credit_cards?account_id=uuid → Cards for specific account
    - GET /credit_cards?account_id=uuid&is_active=true → Active cards only
    - GET /credit_cards?account_id=uuid&card_brand=visa → Visa cards
    - GET /credit_cards?account_id=uuid&sort_by=due_day&sort_order=desc → Sorted

    Benefits:
    - ✅ Single filtering method handles all scenarios
    - ✅ Consistent security (user-level filtering always applied)
    - ✅ Easy to extend (just add new filter parameters)
    - ✅ Same performance optimizations everywhere
    """
    try:
        filters = CreditCardFilters(
            is_active=is_active,
            is_deleted=is_deleted,
            account_id=account_id,
            card_brand=card_brand,
            name_contains=name_contains,
            sort_by=sort_by,
            sort_order=sort_order,
        )

        service = CreditCardService(db)

        credit_cards = service.get_user_credit_cards_filtered(current_user_id, filters)

        return CreditCardListResponse(
            data=[CreditCardResponse.model_validate(card) for card in credit_cards],
            meta=CreditCardListMeta(
                total=len(credit_cards),
                page=1,
                per_page=len(credit_cards),  # No pagination yet
                has_next=False,
                has_previous=False,
            ),
        )

    except Exception as e:
        logger.error(f"❌ Error retrieving credit cards: {e}")
        raise HTTPException(status_code=500, detail="Error retrieving credit cards")


@router.post("", response_model=CreditCardResponse, status_code=201)
def create_credit_card(
    credit_card_in: CreditCardIn,
    db: Session = Depends(get_db_session),
    current_user_id: UUID = Depends(get_current_user_id),
):
    try:
        service = CreditCardService(db)
        result = service.create_credit_card(credit_card_in, current_user_id)

        return CreditCardResponse.model_validate(result)

    except AccountNotFoundError as e:
        logger.warning(f"❌ Account not found: {e}")
        raise HTTPException(status_code=404, detail=str(e))

    except AccountAccessDeniedError as e:
        logger.warning(f"❌ Access denied: {e}")
        raise HTTPException(status_code=403, detail="Access denied to this account")

    except Exception as e:
        logger.error(f"❌ Unexpected error creating credit card: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.patch("/{credit_card_id}", response_model=CreditCardResponse)
def update_credit_card(
    credit_card_id: UUID,
    credit_card_update: CreditCardUpdate,
    db: Session = Depends(get_db_session),
    current_user_id: UUID = Depends(get_current_user_id),
):
    """Update a credit card's details. Only the fields sent are changed."""
    try:
        service = CreditCardService(db)
        result = service.update_credit_card(
            credit_card_id, credit_card_update, current_user_id
        )

        return CreditCardResponse.model_validate(result)

    except CreditCardNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    except CreditCardNameConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))

    except Exception as e:
        logger.error(f"❌ Unexpected error updating credit card {credit_card_id}: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/{credit_card_id}/invoices", response_model=Invoice, status_code=201)
def create_invoice(
    invoice_in: InvoiceIn,
    credit_card_id: UUID = Path(..., description="The ID of the credit card"),
    db: Session = Depends(get_db_session),
    current_user_id: UUID = Depends(get_current_user_id),
    ai_client: DeprecatedAIClient = Depends(get_deprecated_ai_client),
):
    """
    🎓 Create a new invoice for a specific credit card (NESTED RESOURCE PATTERN)

    This endpoint demonstrates RESTful nested resource design:
    - POST /credit_cards/{id}/invoices creates an invoice FOR that credit card
    - The credit_card_id comes from the URL path (not request body)
    - Validates credit card ownership before creating invoice

    Benefits:
    - ✅ Clear resource hierarchy
    - ✅ Intuitive URL structure
    - ✅ Automatic credit card validation
    - ✅ Consistent with GET /credit_cards/{id}/invoices
    """
    try:
        service = InvoiceService(db, ai_client)

        # Override credit_card_id from path parameter
        invoice_data = invoice_in.model_dump()
        invoice_data["credit_card_id"] = credit_card_id

        # Validate that path parameter matches body (if provided)
        if invoice_in.credit_card_id != credit_card_id:
            raise HTTPException(
                status_code=400,
                detail="Credit card ID in path must match credit card ID in request body",
            )

        # Create invoice using the existing service
        created_invoice = service.create_invoice(
            invoice_in=InvoiceIn(**invoice_data), user_id=current_user_id
        )

        logger.info(f"✅ Invoice created successfully for credit card {credit_card_id}")
        return Invoice.model_validate(created_invoice)

    except ValueError as e:
        logger.warning(f"❌ Validation error creating invoice: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"❌ Unexpected error creating invoice: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post(
    "/{credit_card_id}/invoices/parse-pdf", response_model=Invoice, status_code=201
)
async def parse_credit_card_invoice_pdf_endpoint(
    file: UploadFile = File(...),
    credit_card_id: UUID = Path(..., description="The ID of the credit card"),
    language: InvoiceLanguage = Query(
        "auto",
        description="Invoice language: 'pt', 'en', or 'auto' to detect it",
    ),
    db: Session = Depends(get_db_session),
    user_id: UUID = Depends(get_current_user_id),
    ai_client: DeprecatedAIClient = Depends(get_deprecated_ai_client),
):
    """
    🎯 Parse credit card invoice PDF - NO TIMEOUT LIMITS!

    This endpoint replaces the Netlify function that was timing out after 10 seconds.

    Benefits:
    - ✅ No serverless timeout constraints (can run as long as needed)
    - ✅ Direct database access (no API round-trips)
    - ✅ More CPU/memory available on Railway
    - ✅ Consistent error handling with backend architecture
    - ✅ Better logging and monitoring

    Process:
    1. Validate PDF file and credit card ownership
    2. Extract text from PDF using pdf parsing libraries
    3. Process with OpenAI GPT for structured data extraction
    4. Create invoice record directly in database
    5. Return complete invoice response
    """
    try:
        # Validate file type
        if not file.filename or not file.filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="File must be a PDF")

        if not file.content_type or file.content_type != "application/pdf":
            raise HTTPException(status_code=400, detail="Invalid file type")

        # Validate credit card ownership
        credit_card_service = CreditCardService(db)
        try:
            card_filters = CreditCardFilters(credit_card_id=credit_card_id)
            credit_card = credit_card_service.get_user_unique_credit_card_with_filters(
                user_id, card_filters
            )
            if not credit_card:
                raise HTTPException(status_code=404, detail="Credit card not found")
        except Exception:
            raise HTTPException(status_code=404, detail="Credit card not found")

        # Read PDF file
        pdf_content = await file.read()

        # Process PDF and create invoice
        invoice_service = InvoiceService(db, ai_client)
        invoice = await invoice_service.parse_pdf_and_create_invoice(
            pdf_content=pdf_content,
            filename=file.filename,
            credit_card_id=credit_card_id,
            user_id=user_id,
            language=language,
        )

        logger.info(
            f"✅ Invoice PDF parsed successfully for credit card {credit_card_id}"
        )
        return Invoice.model_validate(invoice)

    except InvoiceTransactionProcessingError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except HTTPException:
        raise  # Re-raise HTTP exceptions as-is
    except Exception as e:
        logger.error(f"❌ PDF parsing failed: {str(e)}")
        raise HTTPException(status_code=500, detail=f"PDF parsing failed: {str(e)}")


@router.get("/{credit_card_id}/invoices", response_model=InvoiceListResponse)
def get_invoices(
    credit_card_id: UUID,
    # 🎓 STRUCTURED FILTERING PARAMETERS
    page: int = Query(1, ge=1, description="Page number (1-based)"),
    per_page: int = Query(10, ge=1, le=100, description="Items per page (max 100)"),
    # Status filters
    is_paid: Optional[bool] = Query(None, description="Filter by payment status"),
    is_deleted: Optional[bool] = Query(False, description="Include deleted invoices"),
    # Date filters
    date_from: Optional[datetime] = Query(
        None, description="Filter invoices from this date"
    ),
    date_to: Optional[datetime] = Query(
        None, description="Filter invoices to this date"
    ),
    # Amount filters
    amount_min: Optional[float] = Query(None, description="Filter by minimum amount"),
    amount_max: Optional[float] = Query(None, description="Filter by maximum amount"),
    # Period filter
    period_contains: Optional[str] = Query(
        None, description="Filter by period (partial match)"
    ),
    # Sorting options
    sort_by: Optional[str] = Query(
        "created_at", description="Sort field: created_at, updated_at, is_paid"
    ),
    sort_order: Optional[str] = Query(
        "desc", description="Sort order: desc (newest first) or asc"
    ),
    # Dependencies
    db: Session = Depends(get_db_session),
    current_user_id: UUID = Depends(get_current_user_id),
):
    """
    🎓 Get paginated invoices for a specific credit card (STRUCTURED FILTERING PATTERN)

    This endpoint now uses the improved structured filtering approach:
    - Uses InvoiceFilters internally for type safety and consistency
    - Maintains backward compatibility with existing API clients
    - Supports enhanced filtering capabilities like amount ranges and period search
    - Follows the same filtering pattern as transaction endpoints

    Benefits:
    - ✅ Type-safe filter validation through Pydantic
    - ✅ Easy to extend with new filter options
    - ✅ Consistent filtering behavior across all endpoints
    - ✅ Self-documenting filter capabilities
    - ✅ Enhanced filtering options (amount ranges, period search, payment status)

    Enhanced filtering capabilities:
    - Date range (date_from, date_to)
    - Payment status (is_paid)
    - Deletion status (is_deleted)
    - Amount range (amount_min, amount_max) - NEW!
    - Period search (period_contains) - NEW!
    - Flexible sorting options - ENHANCED!
    """
    # Create structured filters from query parameters
    invoice_filters = InvoiceFilters(
        credit_card_id=credit_card_id,
        page=page,
        per_page=per_page,
        is_paid=is_paid,
        is_deleted=is_deleted,
        date_from=date_from,
        date_to=date_to,
        amount_min=amount_min,
        amount_max=amount_max,
        period_contains=period_contains,
        sort_by=sort_by,
        sort_order=sort_order,
    )

    # Get invoices using the new structured filtering method
    service = InvoiceService(db)
    try:
        return service.get_credit_card_invoices_with_filters(
            credit_card_id=credit_card_id,
            user_id=current_user_id,
            filters=invoice_filters,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail="Error retrieving invoices")


@router.patch("/{credit_card_id}/invoices/{invoice_id}", response_model=Invoice)
def update_invoice_competence(
    credit_card_id: UUID,
    invoice_id: UUID,
    changes: InvoiceCompetenceUpdate,
    db: Session = Depends(get_db_session),
    current_user_id: UUID = Depends(get_current_user_id),
):
    service = InvoiceService(db)
    invoice = service.get_invoice_by_id(invoice_id, current_user_id)
    if not invoice or invoice.credit_card_id != credit_card_id or invoice.is_deleted:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return service.update_competence(
        invoice_id, current_user_id, changes.competence_month
    )


@router.delete("/{credit_card_id}/invoices/{invoice_id}", status_code=204)
def delete_invoice_endpoint(
    credit_card_id: UUID = Path(..., description="The ID of the credit card"),
    invoice_id: UUID = Path(..., description="The ID of the invoice to delete"),
    db: Session = Depends(get_db_session),
    current_user_id: UUID = Depends(get_current_user_id),
):
    """
    🗑️ Delete an invoice by ID (NESTED RESOURCE PATTERN)

    This endpoint demonstrates RESTful nested resource deletion:
    - DELETE /credit_cards/{id}/invoices/{invoice_id} deletes a specific invoice
    - Validates both credit card and invoice ownership
    - Uses soft delete to preserve data integrity

    Benefits:
    - ✅ User ownership validation
    - ✅ Credit card ownership validation
    - ✅ Soft delete (preserves data)
    - ✅ Proper audit logging
    - ✅ Consistent with other delete endpoints
    """
    try:
        # First verify the credit card exists and belongs to the user
        credit_card_service = CreditCardService(db)
        try:
            card_filters = CreditCardFilters(credit_card_id=credit_card_id)
            credit_card = credit_card_service.get_user_unique_credit_card_with_filters(
                current_user_id, card_filters
            )
            if not credit_card:
                raise HTTPException(status_code=404, detail="Credit card not found")
        except Exception:
            raise HTTPException(status_code=404, detail="Credit card not found")

        # Delete the invoice
        invoice_service = InvoiceService(db)
        success = invoice_service.delete_invoice(invoice_id, current_user_id)

        if not success:
            raise HTTPException(status_code=404, detail="Invoice not found")

        logger.info(
            f"✅ Invoice {invoice_id} deleted successfully for credit card {credit_card_id}"
        )
        # 204 No Content - successful deletion
        return None

    except HTTPException:
        raise  # Re-raise HTTP exceptions as-is
    except Exception as e:
        logger.error(f"❌ Error deleting invoice {invoice_id}: {e}")
        raise HTTPException(status_code=500, detail="Error deleting invoice")


@router.get("/{credit_card_id}/transactions", response_model=TransactionListResponse)
def get_credit_card_transactions_endpoint(
    credit_card_id: UUID,
    # 🎓 STRUCTURED FILTERING PARAMETERS
    page: int = Query(1, ge=1, description="Page number (1-based)"),
    per_page: int = Query(20, ge=1, le=100, description="Items per page (max 100)"),
    # Date filters
    date_from: Optional[datetime] = Query(
        None, description="Filter transactions from this date"
    ),
    date_to: Optional[datetime] = Query(
        None, description="Filter transactions to this date"
    ),
    date_basis: Literal["transaction", "competence"] = Query("transaction"),
    invoice_id: Optional[UUID] = Query(None),
    # Content filters
    movement_type: Optional[List[str]] = Query(
        None, description="Filter by movement type (income/expense)"
    ),
    description_contains: Optional[str] = Query(
        None, description="Filter by description (partial match)"
    ),
    # Amount filters
    amount_min: Optional[float] = Query(None, description="Filter by minimum amount"),
    amount_max: Optional[float] = Query(None, description="Filter by maximum amount"),
    # Status filters
    is_paid: Optional[bool] = Query(None, description="Filter by payment status"),
    category_ids: Optional[List[UUID]] = Query(
        None, description="Only these categories"
    ),
    uncategorized: Optional[bool] = Query(
        None, description="true: also (or only) transactions with no category"
    ),
    person_ids: Optional[List[UUID]] = Query(
        None, description="Only these people; Me also matches no person"
    ),
    # Sorting options
    sort_by: Optional[str] = Query(
        "date", description="Sort field: date, amount, created_at"
    ),
    sort_order: Optional[str] = Query(
        "desc", description="Sort order: desc (newest first) or asc"
    ),
    # Dependencies
    db: Session = Depends(get_db_session),
    current_user_id: UUID = Depends(get_current_user_id),
):
    """
    🎓 Get paginated transactions for a specific credit card (STRUCTURED FILTERING PATTERN)

    This endpoint now demonstrates the improved structured filtering approach:
    - Uses TransactionFilters internally for type safety and consistency
    - Maintains backward compatibility with existing API clients
    - Supports enhanced filtering capabilities like amount ranges and description search
    - Follows the same filtering pattern as other domain endpoints

    Benefits:
    - ✅ Type-safe filter validation through Pydantic
    - ✅ Easy to extend with new filter options
    - ✅ Consistent filtering behavior across all transaction endpoints
    - ✅ Self-documenting filter capabilities
    - ✅ Enhanced filtering options (amount ranges, description search, payment status)

    Enhanced filtering capabilities:
    - Date range (date_from, date_to)
    - Movement type (income/expense)
    - Description (partial text match) - NEW!
    - Amount range (amount_min, amount_max) - NEW!
    - Payment status (is_paid) - NEW!
    - Flexible sorting options - ENHANCED!
    """
    # First verify the credit card exists and belongs to the user
    credit_card_service = CreditCardService(db)
    try:
        card_filters = CreditCardFilters(credit_card_id=credit_card_id)
        credit_card = credit_card_service.get_user_unique_credit_card_with_filters(
            current_user_id, card_filters
        )
        if not credit_card:
            raise HTTPException(status_code=404, detail="Credit card not found")
    except Exception as e:
        logger.error(f"❌ Error validating credit card {credit_card_id}: {e}")
        raise HTTPException(status_code=404, detail="Credit card not found")

    # Handle comma-separated values for movement_type if passed as a single string in a list
    final_movement_type = None
    if movement_type:
        final_movement_type = []
        for mt in movement_type:
            final_movement_type.extend([t.strip() for t in mt.split(",")])

    # Create structured filters from query parameters
    transaction_filters = TransactionFilters(
        page=page,
        per_page=per_page,
        date_from=date_from,
        date_basis=date_basis,
        invoice_id=invoice_id,
        date_to=date_to,
        movement_type=final_movement_type,
        description_contains=description_contains,
        amount_min=amount_min,
        amount_max=amount_max,
        is_paid=is_paid,
        category_ids=category_ids,
        uncategorized=uncategorized,
        person_ids=person_ids,
        sort_by=sort_by,
        sort_order=sort_order,
    )

    # Get transactions using the new structured filtering method
    transaction_service = TransactionService(db)
    try:
        return transaction_service.get_credit_card_transactions_with_filters(
            credit_card_id=credit_card_id,
            user_id=current_user_id,
            filters=transaction_filters,
        )
    except Exception as e:
        logger.error(
            f"❌ Error retrieving transactions for credit card {credit_card_id}: {e}"
        )
        raise HTTPException(
            status_code=500, detail=f"Error retrieving transactions: {str(e)}"
        )
