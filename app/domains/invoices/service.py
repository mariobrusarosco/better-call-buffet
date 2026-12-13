import asyncio
import hashlib
import json
import os
import re
import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple, cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.ai.deprecated_client import DeprecatedAIClient
from app.core.logging_config import get_logger
from app.core.utils import safe_parse_date, safe_parse_float
from app.domains.brokers.service import BrokersService
from app.domains.categories.repository import CategoryRepository
from app.domains.credit_cards.schemas import CreditCardFilters
from app.domains.credit_cards.service import CreditCardService
from app.domains.invoices.models import Invoice
from app.domains.invoices.parsing import InvoiceParsingError, extract_pdf, parse_invoice
from app.domains.invoices.repository import InvoiceRepository
from app.domains.invoices.schemas import Invoice as InvoiceSchema
from app.domains.invoices.schemas import (
    InvoiceFilters,
    InvoiceIn,
    InvoiceListResponse,
    PaginationMeta,
)
from app.domains.transactions.repository import TransactionRepository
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

    def _with_saved_rows(self, invoices, user_id: UUID) -> List[InvoiceSchema]:
        """Invoices as responses, with how many of their rows are saved."""
        counts = TransactionRepository(self.repository.db).saved_row_counts(
            "invoice", [cast(UUID, invoice.id) for invoice in invoices], user_id
        )
        return [
            InvoiceSchema.model_validate(invoice).model_copy(
                update={"saved_row_count": counts.get(cast(UUID, invoice.id), 0)}
            )
            for invoice in invoices
        ]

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
            invoice_responses = self._with_saved_rows(invoices, user_id)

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
            invoice_responses = self._with_saved_rows(invoices, user_id)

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
            invoice_responses = self._with_saved_rows(invoices, user_id)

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
        language: str = "auto",
    ) -> Invoice:
        """
        Parse a PDF invoice from any bank and create its database record.

        1. Read the text of every page.
        2. Parse it with the bank-agnostic rules (summary labels, dated rows,
           sections). When the rows add up to the declared total, no AI call
           is made.
        3. Otherwise ask the AI and keep whichever parse explains the total.
        4. Create the invoice; the frontend picks which rows to import.

        `language` is "pt", "en" or "auto" (detected from the text).
        """
        try:
            logger.info(
                f"Starting PDF parsing for invoice: {filename}",
                extra={
                    "filename": filename,
                    "file_size": len(pdf_content),
                    "credit_card_id": str(credit_card_id),
                    "user_id": str(user_id),
                    "language": language,
                },
            )

            document = await asyncio.to_thread(extract_pdf, pdf_content)
            parsed_data = await parse_invoice(
                document,
                language=language,
                categories=self._user_category_names(user_id),
                ai_parser=self._parse_with_ai_client if self.ai_client else None,
            )
            audit = parsed_data.get("import_audit", {})
            logger.info(
                "Invoice parsed",
                extra={
                    "filename": filename,
                    "method": audit.get("method"),
                    "language": audit.get("language"),
                    "status": audit.get("status"),
                    "transactions_count": len(parsed_data["transactions"]),
                    "payments_count": len(parsed_data["payments"]),
                },
            )

            # The file's hash makes a re-upload of the same PDF return the
            # invoice it already created, so its rows aren't imported twice.
            invoice_in = InvoiceIn(
                credit_card_id=credit_card_id,
                raw_invoice=parsed_data,
                source_hash=hashlib.sha256(pdf_content).hexdigest(),
            )
            invoice = self.create_invoice(invoice_in, user_id)

            logger.info(
                "PDF parsing and invoice creation completed successfully",
                extra={"invoice_id": str(invoice.id), "filename": filename},
            )
            return invoice

        except (
            InvoiceRawInvoiceEmptyError,
            InvoiceCreditCardNotFoundError,
            InvoiceBrokerNotFoundError,
        ):
            raise  # Re-raise known invoice errors
        except InvoiceParsingError as e:
            logger.warning(
                f"Invoice could not be parsed: {str(e)}",
                extra={"filename": filename, "credit_card_id": str(credit_card_id)},
            )
            raise InvoiceTransactionProcessingError(str(e)) from e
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

    def _user_category_names(self, user_id: UUID) -> List[str]:
        """The user's category names, offered to the parser as suggestions."""
        return [
            category.name
            for category in CategoryRepository(self.repository.db).list_categories(
                user_id
            )
        ]

    async def _parse_with_ai_client(
        self, text: str, language: str, categories: List[str]
    ) -> Dict[str, Any]:
        """Ask the AI client to read the invoice. Used when the rules cannot."""
        if not self.ai_client:
            raise InvoiceParsingError("AI client not configured")
        response = await self.ai_client.parse_credit_card_invoice(
            text=text,
            language=language,
            categories=categories,
            temperature=0.0,
        )
        if not response.success:
            raise InvoiceParsingError(
                f"AI processing failed: {response.error or 'unknown error'}"
            )
        if response.invoice is None:
            raise InvoiceParsingError("AI returned an empty response")
        return response.invoice.model_dump(mode="json")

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
