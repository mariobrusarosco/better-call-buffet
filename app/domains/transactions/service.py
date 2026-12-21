import uuid
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.error_handlers import NotFoundError, ValidationError
from app.core.logging_config import get_logger
from app.domains.accounts.service import AccountService
from app.domains.categories.service import CategoryService, category_fits
from app.domains.credit_cards.schemas import CreditCardFilters
from app.domains.credit_cards.service import CreditCardService
from app.domains.invoices.repository import InvoiceRepository
from app.domains.statements.repository import StatementRepository
from app.domains.subscriptions.service import SubscriptionService
from app.domains.transactions.constants import MovementType
from app.domains.transactions.models import Transaction
from app.domains.transactions.repository import TransactionRepository
from app.domains.transactions.schemas import (
    TransactionBulkRequest,
    TransactionBulkResponse,
    TransactionBulkUpdate,
    TransactionBulkUpdateResponse,
    TransactionFilters,
    TransactionIn,
    TransactionListMeta,
    TransactionListResponse,
    TransactionResponse,
    TransactionResult,
    TransactionUpdate,
)
from app.domains.vendors.service import VendorService

# Configure logger for this service
logger = get_logger(__name__)


class TransactionService:
    def __init__(self, db: Session):
        self.db = db  # Store db session for bulk operations
        self.repository = TransactionRepository(db)
        self.account_service = AccountService(db)
        self.credit_card_service = CreditCardService(db)
        self.vendor_service = VendorService(db)
        self.subscription_service = SubscriptionService(db)
        self.category_service = CategoryService(db)

    def create_transactions_bulk(
        self, transactions_data: List[Dict[str, Any]], user_id: UUID
    ) -> List[UUID]:
        try:
            return self.repository.bulk_create(transactions_data)

        except Exception as e:
            self.db.rollback()
            raise e

    def create_transactions_from_data(
        self, transaction_data_list: List[Dict[str, Any]], user_id: UUID
    ) -> List[UUID]:
        if not transaction_data_list:
            return []

        return self.create_transactions_bulk(transaction_data_list, user_id)

    def create_transactions_bulk_with_validation(
        self, bulk_request: TransactionBulkRequest, user_id: UUID
    ) -> TransactionBulkResponse:
        """
        Create multiple transactions with individual validation and detailed error reporting.

        Returns success/failure status for each transaction individually.
        """
        # Validate XOR constraints upfront
        try:
            bulk_request.validate_all_constraints()
        except ValueError as e:
            logger.error(f"Bulk transaction validation failed: {str(e)}")
            raise ValidationError(message=str(e), error_code="BULK_VALIDATION_FAILED")

        results = []
        successful_transactions = []
        invoice_cache: Dict[UUID, Any] = {}
        statement_cache: Dict[UUID, Any] = {}
        source_rows: Dict[tuple, UUID] = {}

        for i, transaction_data in enumerate(bulk_request.transactions):
            try:
                # Validate account/credit card ownership
                self._validate_transaction_ownership(transaction_data, user_id)

                # Prepare transaction data for database
                tx_dict = transaction_data.model_dump()
                tx_dict["user_id"] = user_id
                tx_dict["id"] = uuid.uuid4()  # Generate ID for bulk insert

                self._prepare_invoice_transaction(tx_dict, user_id, invoice_cache)
                self._prepare_statement_transaction(tx_dict, user_id, statement_cache)
                source = self._source_row(tx_dict)
                if source:
                    if source[0] == "invoice":
                        existing = self.repository.find_invoice_row(
                            source[1], source[2], user_id
                        )
                    else:
                        existing = self.repository.find_statement_row(
                            source[1], source[2], user_id
                        )
                    existing_id = existing.id if existing else source_rows.get(source)
                    if existing_id:
                        results.append(
                            TransactionResult(
                                success=True,
                                transaction_id=existing_id,
                                already_exists=True,
                                original_data=transaction_data,
                            )
                        )
                        continue

                # Validate vendor and subscription
                self._validate_vendor_and_subscription(tx_dict, user_id)
                self._check_classification(tx_dict, user_id)

                # Calculate balance impact based on movement type
                amount = float(tx_dict["amount"])
                movement_type = tx_dict["movement_type"]

                if movement_type == MovementType.INCOME:
                    tx_dict["balance_impact"] = amount  # Positive impact
                elif movement_type == MovementType.EXPENSE:
                    tx_dict["balance_impact"] = -amount  # Negative impact
                elif movement_type == MovementType.TRANSFER:
                    tx_dict["balance_impact"] = (
                        -amount if tx_dict.get("from_account_id") else amount
                    )
                else:
                    tx_dict["balance_impact"] = 0  # Default case

                successful_transactions.append(tx_dict)
                if source:
                    source_rows[source] = tx_dict["id"]

                results.append(
                    TransactionResult(
                        success=True,
                        transaction_id=tx_dict["id"],
                        original_data=transaction_data,
                    )
                )

                logger.debug(f"Transaction {i} validated successfully")

            except Exception as e:
                error_message = str(e)
                error_code = getattr(e, "error_code", "VALIDATION_ERROR")

                results.append(
                    TransactionResult(
                        success=False,
                        error_message=error_message,
                        error_code=error_code,
                        original_data=transaction_data,
                    )
                )

                logger.warning(
                    f"Transaction {i} validation failed",
                    extra={
                        "user_id": str(user_id),
                        "error": error_message,
                        "error_code": error_code,
                        "transaction_index": i,
                    },
                )

        # Bulk insert successful transactions using repository
        if successful_transactions:
            try:
                created_ids = self.repository.bulk_create(successful_transactions)

                logger.info(
                    f"Bulk transaction insert completed",
                    extra={
                        "user_id": str(user_id),
                        "total_submitted": len(bulk_request.transactions),
                        "successful": len(successful_transactions),
                        "failed": len(bulk_request.transactions)
                        - len(successful_transactions),
                        "created_transaction_ids": [str(id) for id in created_ids],
                    },
                )

            except Exception as e:
                logger.error(f"Bulk insert failed: {str(e)}")

                # Pending source-row duplicates also failed if their new insert rolled back.
                pending_ids = {data["id"] for data in successful_transactions}
                for result in results:
                    if result.success and (
                        not result.already_exists
                        or result.transaction_id in pending_ids
                    ):
                        result.success = False
                        result.transaction_id = None
                        result.error_message = "Database insert failed"
                        result.error_code = "DATABASE_ERROR"

                successful_transactions = []

        # Calculate summary statistics
        total_successful = sum(result.success for result in results)
        total_failed = len(bulk_request.transactions) - total_successful

        return TransactionBulkResponse(
            total_submitted=len(bulk_request.transactions),
            total_successful=total_successful,
            total_failed=total_failed,
            results=results,
        )

    @staticmethod
    def _source_row(data) -> Optional[tuple]:
        """The import row a transaction comes from: (kind, id, row), or None."""
        if data.get("invoice_id"):
            return ("invoice", data["invoice_id"], data["invoice_row"])
        if data.get("statement_id"):
            return ("statement", data["statement_id"], data["statement_row"])
        return None

    def _prepare_statement_transaction(self, data, user_id, statement_cache):
        statement_id = data.get("statement_id")
        if not statement_id:
            return
        if statement_id not in statement_cache:
            statement_cache[statement_id] = StatementRepository(self.db).get_by_id(
                statement_id, user_id
            )
        statement = statement_cache[statement_id]
        if not statement or statement.account_id != data.get("account_id"):
            raise ValidationError(
                message="Statement not found or does not belong to this account",
                error_code="STATEMENT_NOT_FOUND",
            )
        rows = (statement.raw_statement or {}).get("transactions", [])
        if not 1 <= data["statement_row"] <= len(rows):
            raise ValidationError(
                message="Statement source row is missing or invalid",
                error_code="INCOMPLETE_STATEMENT",
            )

    def _prepare_invoice_transaction(self, data, user_id, invoice_cache=None):
        if not data.get("invoice_id"):
            if data.get("invoice_row"):
                raise ValidationError(message="invoice_row requires invoice_id")
            if data.get("competence_month"):
                return
            # A statement row is an account movement: its month is its date's.
            if data.get("statement_id"):
                data["competence_month"] = data["date"].date().replace(day=1)
                return
            # Anything else is typed by someone, who says which month it counts in.
            raise ValidationError(
                message="Choose the competence month",
                error_code="COMPETENCE_MONTH_REQUIRED",
            )
        cache = invoice_cache if invoice_cache is not None else {}
        invoice_id = data["invoice_id"]
        if invoice_id not in cache:
            cache[invoice_id] = InvoiceRepository(self.db).get_for_update(
                invoice_id, user_id
            )
        invoice = cache[invoice_id]
        if (
            not invoice
            or invoice.is_deleted
            or invoice.credit_card_id != data.get("credit_card_id")
        ):
            raise ValidationError(
                message="Invoice not found or does not belong to this card",
                error_code="INVOICE_NOT_FOUND",
            )
        rows = invoice.raw_invoice.get("transactions", [])
        row = data.get("invoice_row")
        if not row or not 1 <= row <= len(rows):
            raise ValidationError(
                message="Invoice source row is missing or invalid",
                error_code="INCOMPLETE_INVOICE",
            )
        data["competence_month"] = (
            data.get("competence_month") or invoice.competence_month
        )

    def _validate_transaction_ownership(self, transaction_data, user_id: UUID) -> None:
        """Validate that user owns the account or credit card specified in transaction"""
        # Both lookups return None for another user's (or a deleted) account or card
        if transaction_data.account_id:
            account = self.account_service.get_account_by_id(
                transaction_data.account_id, user_id
            )
            if not account:
                raise ValidationError(
                    message=f"Account {transaction_data.account_id} not found or not accessible",
                    error_code="ACCOUNT_NOT_FOUND",
                )

        if transaction_data.credit_card_id:
            filters = CreditCardFilters(credit_card_id=transaction_data.credit_card_id)
            credit_card = (
                self.credit_card_service.get_user_unique_credit_card_with_filters(
                    user_id, filters
                )
            )
            if not credit_card:
                raise ValidationError(
                    message=f"Credit card {transaction_data.credit_card_id} not found or not accessible",
                    error_code="CREDIT_CARD_NOT_FOUND",
                )

    def _validate_vendor_and_subscription(
        self, data: Dict[str, Any], user_id: UUID
    ) -> None:
        subscription_id = data.get("subscription_id")

        if subscription_id:
            # Ownership check only: the transaction keeps its own vendor, the
            # subscription's is never copied onto it.
            try:
                self.subscription_service.get_subscription(subscription_id, user_id)
            except NotFoundError:
                raise ValidationError(
                    message=f"Subscription {subscription_id} not found or not accessible",
                    error_code="SUBSCRIPTION_NOT_FOUND",
                )

        vendor_id = data.get("vendor_id")
        if vendor_id:
            try:
                self.vendor_service.get_vendor(vendor_id, user_id)
            except NotFoundError:
                raise ValidationError(
                    message=f"Vendor {vendor_id} not found or not accessible",
                    error_code="VENDOR_NOT_FOUND",
                )

    def create_transaction(
        self, transaction: TransactionIn, user_id: UUID
    ) -> Transaction:
        transaction_data = transaction.model_dump()
        transaction_data["user_id"] = user_id
        self._prepare_invoice_transaction(transaction_data, user_id)

        # Validate vendor and subscription
        self._validate_vendor_and_subscription(transaction_data, user_id)
        self._check_classification(transaction_data, user_id)

        # Calculate balance impact based on movement type
        amount = float(transaction_data["amount"])
        movement_type = transaction_data["movement_type"]

        if movement_type == MovementType.INCOME:
            transaction_data["balance_impact"] = amount  # Positive impact
        elif movement_type == MovementType.EXPENSE:
            transaction_data["balance_impact"] = -amount  # Negative impact
        elif movement_type == MovementType.TRANSFER:
            # For transfers, this logic might need to be more complex
            # For now, we'll handle basic transfers
            transaction_data["balance_impact"] = (
                -amount if transaction_data.get("from_account_id") else amount
            )
        else:
            transaction_data["balance_impact"] = 0  # Default case

        # Create the transaction
        created_transaction = self.repository.create(transaction_data)

        return created_transaction

    def check_transaction_validity(
        self,
        transaction_account_id: UUID,
        transaction_credit_card_id: UUID,
        user_id: UUID,
    ) -> None:
        try:
            account = None
            credit_card = None

            if transaction_account_id:
                account_id = transaction_account_id
                account = self.account_service.get_account_by_id(account_id, user_id)

            if transaction_credit_card_id:
                credit_card_id = transaction_credit_card_id
                filters = CreditCardFilters(credit_card_id=credit_card_id)
                credit_card = (
                    self.credit_card_service.get_user_unique_credit_card_with_filters(
                        user_id, filters
                    )
                )

            if not account and not credit_card:
                logger.warning(
                    "Transaction creation failed - account nor credit card not found",
                    extra={
                        "user_id": str(user_id),
                        "account_id": str(account_id),
                        "credit_card_id": str(credit_card_id),
                        "error_code": "ACCOUNT_AND_CREDIT_CARD_NOT_FOUND",
                    },
                )
                raise NotFoundError(
                    message=f"Account with ID '{account_id}' not found",
                    error_code="TRANSACTION_ACCOUNT_NOT_FOUND",
                )
        except Exception as e:
            raise e

    def get_account_transaction_by_id(
        self, transaction_id: UUID, user_id: UUID
    ) -> Transaction:
        transaction = self.repository.get_by_id(transaction_id, user_id)

        if not transaction:
            raise HTTPException(status_code=404, detail="Transaction not found")

        return transaction

    def get_account_transactions_with_filters(
        self,
        account_id: UUID,
        user_id: UUID,
        filters: Optional[TransactionFilters] = None,
        include_credit_cards: bool = False,
    ) -> TransactionListResponse:
        """
        Get account transactions using structured filters.

        Benefits:
        - ✅ Consistent API across all transaction endpoints
        - ✅ Type-safe filter validation
        - ✅ Easy to add new filtering capabilities
        - ✅ Self-documenting through schema
        """
        # Set default filters if none provided
        if filters is None:
            filters = TransactionFilters()

        # Validate pagination parameters
        filters.page = max(1, filters.page)
        filters.per_page = min(100, max(1, filters.per_page))

        try:
            if include_credit_cards:
                transactions, total_count = (
                    self.repository.get_account_and_related_credit_card_transactions_with_filters(
                        account_id=account_id,
                        user_id=user_id,
                        filters=filters,
                    )
                )
            else:
                transactions, total_count = (
                    self.repository.get_account_transactions_with_filters(
                        account_id=account_id,
                        user_id=user_id,
                        filters=filters,
                    )
                )

            # Calculate pagination metadata
            total_pages = (total_count + filters.per_page - 1) // filters.per_page
            has_next = filters.page < total_pages
            has_previous = filters.page > 1

            # Convert to response schemas
            transaction_responses = [
                TransactionResponse.from_orm(transaction)
                for transaction in transactions
            ]

            # Create metadata
            meta = TransactionListMeta(
                total=total_count,
                page=filters.page,
                per_page=filters.per_page,
                has_next=has_next,
                has_previous=has_previous,
            )
            return TransactionListResponse(data=transaction_responses, meta=meta)

        except Exception as e:
            logger.error(
                f"Error retrieving transactions for account {account_id}: {str(e)}"
            )
            raise

    def get_credit_card_transactions_with_filters(
        self,
        credit_card_id: UUID,
        user_id: UUID,
        filters: Optional[TransactionFilters] = None,
    ) -> TransactionListResponse:
        """
        Get credit card transactions using structured filters.

        Same benefits as account transactions method.
        """
        # Set default filters if none provided
        if filters is None:
            filters = TransactionFilters()

        # Validate pagination parameters
        filters.page = max(1, filters.page)
        filters.per_page = min(100, max(1, filters.per_page))

        try:
            transactions, total_count = (
                self.repository.get_credit_card_transactions_with_filters(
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
            transaction_responses = [
                TransactionResponse.from_orm(transaction)
                for transaction in transactions
            ]

            # Create metadata
            meta = TransactionListMeta(
                total=total_count,
                page=filters.page,
                per_page=filters.per_page,
                has_next=has_next,
                has_previous=has_previous,
            )

            logger.info(
                f"Retrieved {len(transactions)} transactions for credit card {credit_card_id}, "
                f"page {filters.page}/{total_pages}"
            )

            return TransactionListResponse(data=transaction_responses, meta=meta)

        except Exception as e:
            logger.error(
                f"Error retrieving transactions for credit card {credit_card_id}: {str(e)}"
            )
            raise

    def get_user_transactions_with_filters(
        self,
        user_id: UUID,
        filters: Optional[TransactionFilters] = None,
    ) -> TransactionListResponse:
        """
        Get all user transactions (from accounts and credit cards) using structured filters.

        Benefits:
        - ✅ Single endpoint for all user transactions
        - ✅ Consistent API across all transaction endpoints
        - ✅ Type-safe filter validation
        - ✅ Easy to add new filtering capabilities
        - ✅ Self-documenting through schema
        """
        # Set default filters if none provided
        if filters is None:
            filters = TransactionFilters()

        # Validate pagination parameters
        filters.page = max(1, filters.page)
        filters.per_page = min(100, max(1, filters.per_page))

        try:
            transactions, total_count = (
                self.repository.get_user_transactions_with_filters(
                    user_id=user_id,
                    filters=filters,
                )
            )

            # Calculate pagination metadata
            total_pages = (total_count + filters.per_page - 1) // filters.per_page
            has_next = filters.page < total_pages
            has_previous = filters.page > 1

            # Convert to response schemas
            transaction_responses = [
                TransactionResponse.from_orm(transaction)
                for transaction in transactions
            ]

            # Create metadata
            meta = TransactionListMeta(
                total=total_count,
                page=filters.page,
                per_page=filters.per_page,
                has_next=has_next,
                has_previous=has_previous,
            )

            logger.info(
                f"Retrieved {len(transactions)} transactions for user {user_id}, "
                f"page {filters.page}/{total_pages}"
            )

            return TransactionListResponse(data=transaction_responses, meta=meta)

        except Exception as e:
            logger.error(f"Error retrieving transactions for user {user_id}: {str(e)}")
            raise

    def delete_transaction(self, transaction_id: UUID, user_id: UUID) -> bool:
        """
        Delete a single transaction by ID.

        Benefits:
        - ✅ User ownership validation
        - ✅ Safe deletion with rollback
        - ✅ Logging for audit trail

        Args:
            transaction_id: UUID of the transaction to delete
            user_id: UUID of the user (for ownership validation)

        Returns:
            bool: True if deleted, False if not found or not owned

        Raises:
            Exception: If deletion fails
        """
        try:
            logger.info(
                f"Attempting to delete transaction {transaction_id} for user {user_id}"
            )

            # Verify the transaction exists and belongs to the user
            transaction = self.repository.get_by_id(transaction_id, user_id)
            if not transaction or transaction.user_id != user_id:
                logger.warning(
                    f"Transaction {transaction_id} not found or not owned by user {user_id}"
                )
                return False

            # Delete the transaction
            result = self.repository.delete_by_id(transaction_id, user_id)

            if result:
                logger.info(f"Successfully deleted transaction {transaction_id}")

            return result

        except Exception as e:
            logger.error(f"Error deleting transaction {transaction_id}: {str(e)}")
            raise

    def bulk_delete_transactions(
        self, transaction_ids: List[UUID], user_id: UUID
    ) -> int:
        """
        Bulk delete transactions by IDs.

        Benefits:
        - ✅ User ownership validation for all transactions
        - ✅ High performance bulk delete
        - ✅ Single database round-trip
        - ✅ Logging for audit trail

        Args:
            transaction_ids: List of UUIDs to delete
            user_id: UUID of the user (for ownership validation)

        Returns:
            int: Number of transactions actually deleted

        Raises:
            Exception: If bulk delete fails
        """
        try:
            logger.info(
                f"Attempting to bulk delete {len(transaction_ids)} transactions for user {user_id}"
            )

            deleted_count = self.repository.bulk_delete_by_ids(transaction_ids, user_id)

            logger.info(
                f"Successfully deleted {deleted_count} out of {len(transaction_ids)} transactions"
            )

            return deleted_count

        except Exception as e:
            logger.error(f"Error bulk deleting transactions: {str(e)}")
            raise

    def update_transaction(
        self,
        transaction_id: UUID,
        user_id: UUID,
        update_data_as_schema: TransactionUpdate,
    ) -> Transaction:

        update_data = update_data_as_schema.model_dump(exclude_unset=True)

        if not update_data:
            raise HTTPException(status_code=400, detail="No data provided to update")
        if "competence_month" in update_data and not update_data["competence_month"]:
            raise ValidationError(
                message="A transaction always has a competence month",
                error_code="COMPETENCE_MONTH_REQUIRED",
            )

        self._validate_update_references(update_data, user_id)

        if self._touches_classification(update_data):
            current_transaction = self.repository.get_by_id(transaction_id, user_id)
            if not current_transaction:
                raise HTTPException(status_code=404, detail="Transaction not found")
            self._check_classification(update_data, user_id, current_transaction)

        if "account_id" in update_data or "credit_card_id" in update_data:
            current_transaction = self.repository.get_by_id(transaction_id, user_id)
            if not current_transaction:
                raise HTTPException(status_code=404, detail="Transaction not found")
            self._validate_resulting_target(current_transaction, update_data)

        updated_transaction = self.repository.update_transaction(
            transaction_id, user_id, update_data
        )
        if not updated_transaction:
            raise HTTPException(status_code=404, detail="Transaction not found")

        return updated_transaction

    def update_transactions_bulk(
        self,
        bulk_update: TransactionBulkUpdate,
        user_id: UUID,
    ) -> TransactionBulkUpdateResponse:
        """Apply one patch atomically to all requested, user-owned transactions."""
        update_data = bulk_update.changes.model_dump(exclude_unset=True)

        try:
            transactions = self.repository.get_by_ids_for_update(
                bulk_update.transaction_ids, user_id
            )
            if len(transactions) != len(bulk_update.transaction_ids):
                raise HTTPException(
                    status_code=404,
                    detail="One or more transactions were not found",
                )

            self._validate_update_references(update_data, user_id)

            if "account_id" in update_data or "credit_card_id" in update_data:
                for transaction in transactions:
                    self._validate_resulting_target(transaction, update_data)

            if self._touches_classification(update_data):
                updated_transactions = []
                for transaction in transactions:
                    # Each row may keep or lose its category differently.
                    row_data = dict(update_data)
                    self._check_classification(row_data, user_id, transaction)
                    updated_transactions.extend(
                        self.repository.bulk_update_transactions(
                            [transaction], user_id, row_data
                        )
                    )
            else:
                updated_transactions = self.repository.bulk_update_transactions(
                    transactions, user_id, update_data
                )
            response_transactions = [
                TransactionResponse.model_validate(transaction)
                for transaction in updated_transactions
            ]
            response = TransactionBulkUpdateResponse(
                updated_count=len(response_transactions),
                transactions=response_transactions,
            )
            self.db.commit()
            return response
        except Exception:
            # Validation can fail after SELECT ... FOR UPDATE. Rollback releases
            # those locks and guarantees that the business action changes nothing.
            self.db.rollback()
            raise

    @staticmethod
    def _touches_classification(update_data: Dict[str, Any]) -> bool:
        return bool({"category_id", "person_id", "movement_type"} & set(update_data))

    def _check_classification(
        self,
        data: Dict[str, Any],
        user_id: UUID,
        current: Optional[Transaction] = None,
    ) -> None:
        """Check the category and person a transaction ends up with.

        When only the type changes and the current category no longer fits
        it (an income category on what is now an expense), the category is
        dropped and the transaction becomes uncategorized.
        """
        movement_type = data.get(
            "movement_type", current.movement_type if current else None
        )
        if isinstance(movement_type, MovementType):
            movement_type = movement_type.value
        category_id = (
            data.get("category_id")
            if current is None or "category_id" in data
            else None
        )
        if current is not None and "category_id" not in data and current.category_id:
            category = self.category_service.repository.get_category(
                current.category_id, user_id
            )
            if category and not category_fits(category.kind, movement_type):
                data["category_id"] = None
        self.category_service.check_transaction_classification(
            user_id, movement_type, category_id, data.get("person_id")
        )

    def _validate_update_references(
        self, update_data: Dict[str, Any], user_id: UUID
    ) -> None:
        account_id = update_data.get("account_id")
        if account_id:
            account = self.account_service.get_account_by_id(account_id, user_id)
            if not account:
                raise HTTPException(status_code=404, detail="Account not found")

        credit_card_id = update_data.get("credit_card_id")
        if credit_card_id:
            card_filters = CreditCardFilters(credit_card_id=credit_card_id)
            credit_card = (
                self.credit_card_service.get_user_unique_credit_card_with_filters(
                    user_id, card_filters
                )
            )
            if not credit_card:
                raise HTTPException(status_code=404, detail="Credit card not found")

        self._validate_vendor_and_subscription(update_data, user_id)

    def _validate_resulting_target(
        self, transaction: Transaction, update_data: Dict[str, Any]
    ) -> None:
        account_id = update_data.get("account_id", transaction.account_id)
        credit_card_id = update_data.get("credit_card_id", transaction.credit_card_id)
        is_transfer = bool(transaction.from_account_id and transaction.to_account_id)
        target_count = sum(
            (account_id is not None, credit_card_id is not None, is_transfer)
        )

        if target_count > 1:
            raise HTTPException(
                status_code=400,
                detail="Transaction must have exactly one account, credit card, or transfer target",
            )
        if target_count == 0:
            raise HTTPException(
                status_code=400,
                detail="Transaction must have an account, credit card, or transfer target",
            )
