import asyncio
import hashlib
import json
import os
import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.core.logging_config import get_logger
from app.core.utils import safe_parse_date, safe_parse_float
from app.domains.brokers.service import BrokersService
from app.domains.credit_cards.schemas import CreditCardFilters
from app.domains.credit_cards.service import CreditCardService
from app.domains.invoices.models import Invoice
from app.domains.invoices.parsing import extract_pdf, parse_nubank, reconcile
from app.domains.invoices.repository import InvoiceRepository
from app.domains.invoices.schemas import Invoice as InvoiceSchema
from app.domains.invoices.schemas import (
    InvoiceFilters,
    InvoiceIn,
    InvoiceListResponse,
    PaginationMeta,
)
from app.domains.transactions.schemas import TransactionIn
from app.domains.transactions.service import TransactionService

# Configure logger for this service
logger = get_logger(__name__)


class InvoiceCreditCardNotFoundError(Exception):
    pass


class InvoiceBrokerNotFoundError(Exception):
    pass


class InvoiceRawInvoiceEmptyError(Exception):
    pass


class InvoiceTransactionProcessingError(Exception):
    """Raised when transaction processing fails during invoice creation"""

    pass


class InvoiceService:
    def __init__(self, db: Session, ai_client: Optional[DeprecatedAIClient] = None):
        self.repository = InvoiceRepository(db)
        self.broker_service = BrokersService(db)
        self.credit_card_service = CreditCardService(db)
        self.transaction_service = TransactionService(db)
        self.ai_client = ai_client

    # 🗑️ REMOVED: Transaction creation methods
    # Frontend now decides which transactions to keep via bulk endpoint
    # _prepare_transactions_from_raw_invoice() - REMOVED
    # _create_invoice_transactions() - REMOVED

    def create_invoice(self, invoice_in: InvoiceIn, user_id: UUID) -> Invoice:
        # Validate credit card ownership using the filtering pattern
        filters = CreditCardFilters(credit_card_id=invoice_in.credit_card_id)
        credit_card = self.credit_card_service.get_user_unique_credit_card_with_filters(
            user_id, filters
        )
        if not credit_card:
            raise InvoiceCreditCardNotFoundError(
                f"Credit card {invoice_in.credit_card_id} not found or does not belong to user"
            )

        # Validate broker ownership
        broker_id = UUID(
            str(credit_card.broker_id)
        )  # Explicit type conversion for type checker
        broker = self.broker_service.get_broker_by_id(broker_id, user_id)
        if not broker:
            raise InvoiceBrokerNotFoundError(
                f"Broker {broker_id} not found or does not belong to user"
            )

        if not invoice_in.raw_invoice:
            raise InvoiceRawInvoiceEmptyError("Raw invoice data cannot be empty")

        # Prepare invoice data
        invoice_data = invoice_in.model_dump()
        invoice_data["user_id"] = user_id
        invoice_data["broker_id"] = broker_id  # Set broker_id from credit card

        raw = invoice_data["raw_invoice"]
        due = date.fromisoformat(raw["due_date"])
        invoice_data["competence_month"] = (invoice_in.competence_month or due).replace(
            day=1
        )
        invoice_data["due_date"] = datetime.combine(due, datetime.min.time())
        invoice_data["total_amount"] = float(raw["total_due"])
        period_dates = re.findall(r"\d{4}-\d{2}-\d{2}", raw["period"])
        if len(period_dates) == 2:
            invoice_data["period_start"] = datetime.fromisoformat(period_dates[0])
            invoice_data["period_end"] = datetime.fromisoformat(period_dates[1])
        if invoice_in.source_hash:
            existing = self.repository.get_by_source(
                user_id, invoice_in.credit_card_id, invoice_in.source_hash
            )
            if existing:
                if existing.is_deleted:
                    self.repository.db.query(Invoice).filter(
                        Invoice.id == existing.id
                    ).update({Invoice.is_deleted: False})
                    self.repository.db.commit()
                    self.repository.db.refresh(existing)
                return existing

        # 🎯 TRANSACTION CREATION REMOVED
        # Frontend will decide which transactions to keep via bulk endpoint
        # No automatic transaction creation during invoice upload

        return self.repository.create(invoice_data)

    def update_competence(
        self, invoice_id: UUID, user_id: UUID, month: date
    ) -> Invoice:
        invoice = self.repository.get_for_update(invoice_id, user_id)
        if not invoice or invoice.is_deleted:
            from app.core.error_handlers import NotFoundError

            raise NotFoundError(message="Invoice not found")
        new_month = month.replace(day=1)
        self.transaction_service.repository.move_invoice_competence(
            invoice_id, invoice.competence_month, new_month
        )
        invoice.competence_month = new_month
        self.repository.db.commit()
        self.repository.db.refresh(invoice)
        return invoice

    def get_invoice_by_id(self, invoice_id: UUID, user_id: UUID) -> Optional[Invoice]:
        """Get a specific invoice by ID"""
        return self.repository.get_by_id(invoice_id, user_id)

    def get_user_invoices(self, user_id: UUID) -> List[Invoice]:
        """Get all invoices for a user - LEGACY METHOD"""
        return self.repository.get_all_by_user(user_id)

    def get_invoices_by_broker(
        self, broker_id: UUID, user_id: UUID, include_deleted: bool = False
    ) -> List[Invoice]:
        """
        Get all invoices for a specific broker.

        Args:
            broker_id: ID of the broker
            user_id: ID of the user
            include_deleted: Whether to include soft-deleted invoices

        Returns:
            List of invoices for the broker

        Raises:
            ValueError: If broker doesn't belong to user
        """
        # Validate broker ownership
        broker = self.broker_service.get_broker_by_id(broker_id, user_id)
        if not broker:
            raise ValueError("Broker not found or does not belong to user")

        return self.repository.get_by_broker_and_user(
            broker_id, user_id, include_deleted
        )

    def get_invoices_with_filters(
        self,
        user_id: UUID,
        filters: Optional[InvoiceFilters] = None,
    ) -> InvoiceListResponse:
        """
        Get user invoices using structured filters.

        Benefits:
        - ✅ Consistent API across all invoice endpoints
        - ✅ Type-safe filter validation
        - ✅ Easy to add new filtering capabilities
        - ✅ Self-documenting through schema
        """
        # Set default filters if none provided
        if filters is None:
            filters = InvoiceFilters()

        # Validate pagination parameters
        filters.page = max(1, filters.page)
        filters.per_page = min(100, max(1, filters.per_page))

        try:
            invoices, total_count = self.repository.get_invoices_with_filters(
                user_id=user_id,
                filters=filters,
            )

            # Calculate pagination metadata
            total_pages = (total_count + filters.per_page - 1) // filters.per_page
            has_next = filters.page < total_pages
            has_previous = filters.page > 1

            # Convert to response schemas
            invoice_responses = [
                InvoiceSchema.model_validate(invoice) for invoice in invoices
            ]

            # Create metadata
            meta = PaginationMeta(
                total=total_count,
                page=filters.page,
                per_page=filters.per_page,
                has_next=has_next,
                has_previous=has_previous,
            )

            logger.info(
                f"Retrieved {len(invoices)} invoices for user {user_id}, "
                f"page {filters.page}/{total_pages}"
            )

            return InvoiceListResponse(data=invoice_responses, meta=meta)

        except Exception as e:
            logger.error(f"Error retrieving invoices for user {user_id}: {str(e)}")
            raise

    def get_credit_card_invoices_with_filters(
        self,
        credit_card_id: UUID,
        user_id: UUID,
        filters: Optional[InvoiceFilters] = None,
    ) -> InvoiceListResponse:
        """
        Get credit card invoices using structured filters.
        """
        # Validate credit card ownership first
        card_filters = CreditCardFilters(credit_card_id=credit_card_id)
        credit_card = self.credit_card_service.get_user_unique_credit_card_with_filters(
            user_id, card_filters
        )
        if not credit_card:
            raise ValueError("Credit card not found or does not belong to user")

        # Set default filters if none provided
        if filters is None:
            filters = InvoiceFilters()

        # Ensure credit_card_id filter is set
        filters.credit_card_id = credit_card_id

        # Validate pagination parameters
        filters.page = max(1, filters.page)
        filters.per_page = min(100, max(1, filters.per_page))

        try:
            invoices, total_count = (
                self.repository.get_credit_card_invoices_with_filters(
                    credit_card_id=credit_card_id,
                    user_id=user_id,
                    filters=filters,
                )
            )

            # Calculate pagination metadata
            total_pages = (total_count + filters.per_page - 1) // filters.per_page
            has_next = filters.page < total_pages
            has_previous = filters.page > 1

            # Convert to response schemas
            invoice_responses = [invoice for invoice in invoices]

            # Create metadata
            meta = PaginationMeta(
                total=total_count,
                page=filters.page,
                per_page=filters.per_page,
                has_next=has_next,
                has_previous=has_previous,
            )

            logger.info(
                f"Retrieved {len(invoices)} invoices for credit card {credit_card_id}, "
                f"page {filters.page}/{total_pages}"
            )

            return InvoiceListResponse(data=invoice_responses, meta=meta)

        except Exception as e:
            logger.error(
                f"Error retrieving invoices for credit card {credit_card_id}: {str(e)}"
            )
            raise

    def get_broker_invoices_with_filters(
        self,
        broker_id: UUID,
        user_id: UUID,
        filters: Optional[InvoiceFilters] = None,
    ) -> InvoiceListResponse:
        """
        Get broker invoices using structured filters.
        """
        # Set default filters if none provided
        if filters is None:
            filters = InvoiceFilters()

        # Ensure broker_id filter is set
        filters.broker_id = broker_id

        # Validate pagination parameters
        filters.page = max(1, filters.page)
        filters.per_page = min(100, max(1, filters.per_page))

        try:
            invoices, total_count = self.repository.get_broker_invoices_with_filters(
                broker_id=broker_id,
                user_id=user_id,
                filters=filters,
            )

            # Calculate pagination metadata
            total_pages = (total_count + filters.per_page - 1) // filters.per_page
            has_next = filters.page < total_pages
            has_previous = filters.page > 1

            # Convert to response schemas
            invoice_responses = [invoice for invoice in invoices]

            # Create metadata
            meta = PaginationMeta(
                total=total_count,
                page=filters.page,
                per_page=filters.per_page,
                has_next=has_next,
                has_previous=has_previous,
            )

            logger.info(
                f"Retrieved {len(invoices)} invoices for broker {broker_id}, "
                f"page {filters.page}/{total_pages}"
            )

            return InvoiceListResponse(data=invoice_responses, meta=meta)

        except Exception as e:
            logger.error(f"Error retrieving invoices for broker {broker_id}: {str(e)}")
            raise

    # 🔄 LEGACY METHODS (for backward compatibility)
    def get_invoices_by_credit_card(
        self,
        credit_card_id: UUID,
        user_id: UUID,
        include_deleted: bool = False,
        page: int = 1,
        per_page: int = 10,
    ) -> List[Invoice]:
        """LEGACY METHOD - Use get_credit_card_invoices_with_filters instead."""
        filters = InvoiceFilters(
            credit_card_id=credit_card_id,
            is_deleted=include_deleted,
            page=page,
            per_page=per_page,
        )
        response = self.get_credit_card_invoices_with_filters(
            credit_card_id, user_id, filters
        )
        return response.data

    async def parse_pdf_and_create_invoice(
        self,
        pdf_content: bytes,
        filename: str,
        credit_card_id: UUID,
        user_id: UUID,
    ) -> Invoice:
        """
        🎯 Parse PDF invoice and create database record - NO TIMEOUT LIMITS!

        This replaces the Netlify function that was timing out. The process:
        1. Extract text from PDF using PyPDF2 or similar
        2. Send extracted text to OpenAI for structured parsing
        3. Create invoice record with parsed data and transactions

        Benefits over Netlify function:
        - ✅ No 10-second timeout limit
        - ✅ More memory and CPU available
        - ✅ Direct database access
        - ✅ Better error handling and logging
        - ✅ Automatic transaction creation from invoice data
        """
        try:
            logger.info(
                f"Starting PDF parsing for invoice: {filename}",
                extra={
                    "filename": filename,
                    "file_size": len(pdf_content),
                    "credit_card_id": str(credit_card_id),
                    "user_id": str(user_id),
                },
            )

            # Step 1: Extract text from PDF
            document = await asyncio.to_thread(extract_pdf, pdf_content)
            pdf_text = document.text

            if not pdf_text.strip():
                raise InvoiceRawInvoiceEmptyError(
                    "Could not extract text from PDF. File may be corrupted or image-based."
                )

            logger.info(
                f"PDF text extracted successfully",
                extra={
                    "text_length": len(pdf_text),
                    "filename": filename,
                },
            )

            # Step 2: Parse with AI client
            parsed_data = parse_nubank(document)
            if parsed_data is None:
                parsed_data = await self._parse_with_ai_client(
                    document.labelled_text, filename
                )
                audit = reconcile(
                    parsed_data,
                    parsed_data.pop("opening_balance", "0.00"),
                    parsed_data.pop("payments_total", "0.00"),
                )
                parsed_data["import_audit"] = dict(
                    method="ai",
                    page_count=len(document.pages),
                    processed_pages=list(range(1, len(document.pages) + 1)),
                    transaction_count=len(parsed_data["transactions"]),
                    status="reconciled",
                    **audit,
                )
                for index, transaction in enumerate(parsed_data["transactions"], 1):
                    transaction["invoice_row"] = index

            logger.info(
                f"AI parsing completed",
                extra={
                    "filename": filename,
                    "transactions_count": len(parsed_data.get("transactions", [])),
                },
            )

            # Step 3: Create invoice record with parsed data
            invoice_in = InvoiceIn.model_validate(
                dict(
                    credit_card_id=credit_card_id,
                    raw_invoice=parsed_data,
                    source_hash=hashlib.sha256(pdf_content).hexdigest(),
                )
            )

            # Use existing create_invoice method (which also creates transactions)
            invoice = self.create_invoice(invoice_in, user_id)

            logger.info(
                f"PDF parsing and invoice creation completed successfully",
                extra={
                    "invoice_id": str(invoice.id),
                    "filename": filename,
                    "processing_time": "completed",
                },
            )

            return invoice

        except (
            InvoiceRawInvoiceEmptyError,
            InvoiceCreditCardNotFoundError,
            InvoiceBrokerNotFoundError,
        ):
            raise  # Re-raise known invoice errors
        except Exception as e:
            logger.error(
                f"PDF parsing failed: {str(e)}",
                extra={
                    "filename": filename,
                    "credit_card_id": str(credit_card_id),
                    "user_id": str(user_id),
                    "error": str(e),
                },
            )
            raise InvoiceTransactionProcessingError(f"PDF parsing failed: {str(e)}")

    async def _extract_pdf_text(self, pdf_content: bytes) -> str:
        document = await asyncio.to_thread(extract_pdf, pdf_content)
        return document.text

    async def _parse_with_ai_client(self, pdf_text: str, filename: str) -> Dict:
        """Parse extracted PDF text using AI client (supports OpenAI, Ollama, etc.)"""
        if not self.ai_client:
            raise InvoiceRawInvoiceEmptyError("AI client not configured")

        try:
            # Use AI client specialized method for CREDIT CARD INVOICES ONLY
            response = await self.ai_client.parse_credit_card_invoice(
                text=pdf_text, language="pt"
            )

            if not response.success:
                error_msg = response.error or "Unknown AI processing error"
                logger.error(f"AI parsing failed: {error_msg}")
                raise InvoiceTransactionProcessingError(
                    f"AI processing failed: {error_msg}"
                )

            if not response.data:
                raise InvoiceRawInvoiceEmptyError("AI returned empty response")

            # Use FinancialData directly - convert nested objects to dicts for Pydantic validation
            financial_data = response.data

            # Build CreditCardRawInvoice compatible dict
            parsed_data = {
                "opening_balance": financial_data.opening_balance or "0.00",
                "payments_total": str(
                    sum(
                        (Decimal(tx.amount) for tx in financial_data.payments),
                        Decimal(0),
                    )
                ),
                "total_due": financial_data.total_due,
                "due_date": financial_data.due_date,
                "period": financial_data.period,
                "min_payment": financial_data.min_payment,
                "installment_options": [
                    opt.model_dump() for opt in financial_data.installment_options
                ],  # Convert Pydantic objects to dicts
                "transactions": [
                    tx.model_dump() for tx in financial_data.transactions
                ],  # Convert Pydantic objects to dicts - preserves all fields including movement_type!
                "next_due_info": (
                    financial_data.next_due_info.model_dump()
                    if financial_data.next_due_info
                    else None
                ),
            }

            return parsed_data

        except Exception as e:
            logger.error(f"AI parsing failed: {str(e)}")
            raise InvoiceTransactionProcessingError(f"AI processing failed: {str(e)}")

    def delete_invoice(self, invoice_id: UUID, user_id: UUID) -> bool:
        """
        Delete an invoice by ID with user ownership validation.

        Benefits:
        - ✅ User ownership validation
        - ✅ Safe soft deletion with rollback
        - ✅ Logging for audit trail

        Args:
            invoice_id: UUID of the invoice to delete
            user_id: UUID of the user (for ownership validation)

        Returns:
            bool: True if deleted, False if not found or not owned
        """
        try:
            # Use repository to delete (handles ownership validation)
            success = self.repository.delete(invoice_id, user_id)

            if success:
                logger.info(
                    f"Invoice deleted successfully",
                    extra={
                        "invoice_id": str(invoice_id),
                        "user_id": str(user_id),
                    },
                )
            else:
                logger.warning(
                    f"Invoice not found or not owned by user",
                    extra={
                        "invoice_id": str(invoice_id),
                        "user_id": str(user_id),
                    },
                )

            return success

        except Exception as e:
            logger.error(f"Error deleting invoice {invoice_id}: {str(e)}")
            raise
