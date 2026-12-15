from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple, cast
from uuid import UUID

from sqlalchemy import Date, DateTime, and_, asc, case
from sqlalchemy import cast as sql_cast
from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session, joinedload

from app.domains.categories.models import Person
from app.domains.credit_cards.models import CreditCard
from app.domains.transactions.constants import MovementType
from app.domains.transactions.models import Transaction
from app.domains.transactions.schemas import TransactionFilters


def signed_amount():
    """A transaction's effect on its account's balance. Amounts are stored
    unsigned: income and investment add, every other movement type subtracts."""
    return case(
        (
            Transaction.movement_type.in_(
                [MovementType.INCOME.value, MovementType.INVESTMENT.value]
            ),
            Transaction.amount,
        ),
        else_=-Transaction.amount,
    )


class TransactionRepository:
    def __init__(self, db: Session):
        self.db = db

    def _transaction_load_options(self):
        return (
            joinedload(Transaction.account),
            joinedload(Transaction.credit_card).joinedload(CreditCard.account),
            joinedload(Transaction.vendor),
            joinedload(Transaction.subscription),
        )

    def get_by_id(self, transaction_id: UUID, user_id: UUID) -> Optional[Transaction]:
        """Get a transaction by ID with response relationships."""
        return (
            self.db.query(Transaction)
            .options(*self._transaction_load_options())
            .filter(
                and_(Transaction.id == transaction_id, Transaction.user_id == user_id)
            )
            .first()
        )

    def get_by_ids_for_update(
        self, transaction_ids: List[UUID], user_id: UUID
    ) -> List[Transaction]:
        """Load owned transactions and lock them until commit or rollback."""
        return (
            self.db.query(Transaction)
            .filter(
                and_(
                    Transaction.id.in_(transaction_ids),
                    Transaction.user_id == user_id,
                    Transaction.is_deleted.is_(False),
                )
            )
            .with_for_update()
            .all()
        )

    def get_by_ids(
        self, transaction_ids: List[UUID], user_id: UUID
    ) -> List[Transaction]:
        """Reload owned transactions with response relationships."""
        transactions = (
            self.db.query(Transaction)
            .options(*self._transaction_load_options())
            .populate_existing()
            .filter(
                and_(
                    Transaction.id.in_(transaction_ids),
                    Transaction.user_id == user_id,
                    Transaction.is_deleted.is_(False),
                )
            )
            .all()
        )
        transactions_by_id: Dict[UUID, Transaction] = {
            cast(UUID, transaction.id): transaction for transaction in transactions
        }
        return [
            transactions_by_id[transaction_id]
            for transaction_id in transaction_ids
            if transaction_id in transactions_by_id
        ]

    def find_invoice_row(self, invoice_id: UUID, invoice_row: int, user_id: UUID):
        return (
            self.db.query(Transaction)
            .filter(
                Transaction.invoice_id == invoice_id,
                Transaction.invoice_row == invoice_row,
                Transaction.user_id == user_id,
                Transaction.is_deleted.is_(False),
            )
            .first()
        )

    def find_statement_row(
        self, statement_id: UUID, statement_row: int, user_id: UUID
    ):
        return (
            self.db.query(Transaction)
            .filter(
                Transaction.statement_id == statement_id,
                Transaction.statement_row == statement_row,
                Transaction.user_id == user_id,
                Transaction.is_deleted.is_(False),
            )
            .first()
        )

    def _source_columns(self, source: str):
        if source == "invoice":
            return Transaction.invoice_id, Transaction.invoice_row
        return Transaction.statement_id, Transaction.statement_row

    def saved_rows(self, source: str, source_id: UUID, user_id: UUID) -> List[int]:
        """Row numbers of an invoice or statement that are saved as transactions."""
        id_column, row_column = self._source_columns(source)
        rows = (
            self.db.query(row_column)
            .filter(
                id_column == source_id,
                row_column.isnot(None),
                Transaction.user_id == user_id,
                Transaction.is_deleted.is_(False),
            )
            .distinct()
            .all()
        )
        return sorted(row for (row,) in rows)

    def saved_row_counts(
        self, source: str, source_ids: List[UUID], user_id: UUID
    ) -> Dict[UUID, int]:
        id_column, row_column = self._source_columns(source)
        if not source_ids:
            return {}
        counts = (
            self.db.query(id_column, func.count(func.distinct(row_column)))
            .filter(
                id_column.in_(source_ids),
                row_column.isnot(None),
                Transaction.user_id == user_id,
                Transaction.is_deleted.is_(False),
            )
            .group_by(id_column)
            .all()
        )
        return {source_id: count for source_id, count in counts}

    def move_invoice_competence(self, invoice_id, old_month, new_month):
        self.db.query(Transaction).filter(
            Transaction.invoice_id == invoice_id,
            Transaction.competence_month == old_month,
        ).update({Transaction.competence_month: new_month}, synchronize_session=False)

    def create(self, transaction_data: dict):
        try:
            transaction = Transaction(**transaction_data)
            self.db.add(transaction)
            self.db.commit()
            self.db.refresh(transaction)

            # Reload with account, card, vendor, and subscription relationships.
            transaction = (
                self.db.query(Transaction)
                .options(*self._transaction_load_options())
                .filter(Transaction.id == transaction.id)
                .first()
            )
            return transaction
        except Exception as e:
            self.db.rollback()
            raise e

    def bulk_create(self, transactions_data: List[dict]) -> List[UUID]:
        """
        Bulk insert transactions with repository pattern consistency.

        Benefits:
        - ✅ Maintains repository abstraction layer
        - ✅ High performance bulk insert via SQLAlchemy
        - ✅ Single database round-trip
        - ✅ Consistent error handling with rollback
        - ✅ Returns list of created transaction IDs

        Args:
            transactions_data: List of dictionaries containing transaction data

        Returns:
            List of UUIDs for the created transactions

        Raises:
            Exception: If bulk insert fails, rolls back transaction
        """
        try:
            transactions = [Transaction(**data) for data in transactions_data]
            self.db.add_all(transactions)
            self.db.commit()
            return [cast(UUID, transaction.id) for transaction in transactions]
        except Exception as e:
            self.db.rollback()
            raise e

    def get_account_transactions_with_filters(
        self,
        account_id: UUID,
        user_id: UUID,
        filters: Optional[TransactionFilters] = None,
    ) -> Tuple[List[Transaction], int]:
        """
        Get account transactions using structured filters.

        Benefits:
        - ✅ Consistent filtering interface
        - ✅ Easy to extend with new filter options
        - ✅ Type-safe filter validation
        - ✅ Embedded pagination handling
        """
        # Base query with response relationships.
        query = (
            self.db.query(Transaction)
            .options(*self._transaction_load_options())
            .filter(
                and_(
                    Transaction.account_id == account_id,
                    Transaction.user_id == user_id,
                    Transaction.is_deleted.is_(False),
                )
            )
        )

        # Apply structured filters
        if filters:
            query = self._apply_filters(query, filters)
            query = self._apply_sorting(query, filters)

            total_count = query.count()
            query = self._apply_pagination(query, filters)
        else:
            total_count = query.count()

        return query.all(), total_count

    def get_account_and_related_credit_card_transactions_with_filters(
        self,
        account_id: UUID,
        user_id: UUID,
        filters: Optional[TransactionFilters] = None,
    ) -> Tuple[List[Transaction], int]:
        """
        🎓 ENHANCED: Get account transactions AND credit card transactions for cards linked to the account.

        This method provides a unified view of all financial activity related to an account:
        - Direct account transactions (account_id = account_id)
        - Credit card transactions where credit_card belongs to this account

        Benefits:
        - ✅ Complete financial picture for account
        - ✅ Unified transaction history
        - ✅ Same filtering and pagination interface
        - ✅ Better user experience
        """
        # Include direct account transactions and transactions on linked cards.
        query = (
            self.db.query(Transaction)
            .options(*self._transaction_load_options())
            .filter(
                and_(
                    Transaction.user_id
                    == user_id,  # Always ensure user owns transactions
                    Transaction.is_deleted.is_(False),
                    or_(
                        # Direct account transactions
                        Transaction.account_id == account_id,
                        # Credit card transactions where the card belongs to this account
                        Transaction.credit_card_id.in_(
                            self.db.query(CreditCard.id)
                            .filter(
                                and_(
                                    CreditCard.account_id == account_id,
                                    CreditCard.user_id == user_id,
                                    CreditCard.is_active == True,
                                    CreditCard.is_deleted == False,
                                )
                            )
                            .subquery()
                        ),
                    ),
                )
            )
        )

        # Apply structured filters (same as before)
        if filters:
            query = self._apply_filters(query, filters)
            query = self._apply_sorting(query, filters)

            total_count = query.count()
            query = self._apply_pagination(query, filters)
        else:
            total_count = query.count()

        return query.all(), total_count

    def get_credit_card_transactions_with_filters(
        self,
        credit_card_id: UUID,
        user_id: UUID,
        filters: Optional[TransactionFilters] = None,
    ) -> Tuple[List[Transaction], int]:
        # Base query with response relationships.
        query = (
            self.db.query(Transaction)
            .options(*self._transaction_load_options())
            .filter(
                and_(
                    Transaction.credit_card_id == credit_card_id,
                    Transaction.user_id == user_id,
                    Transaction.is_deleted == False,
                )
            )
        )

        # Apply structured filters
        if filters:
            query = self._apply_filters(query, filters)
            query = self._apply_sorting(query, filters)
            # Get total count before pagination
            total_count = query.count()

            # Apply pagination
            query = self._apply_pagination(query, filters)
        else:
            total_count = query.count()

        return query.all(), total_count

    def _apply_filters(self, query, filters: TransactionFilters):
        """🔧 Private method to build WHERE conditions dynamically"""
        # Statement membership is independent of either reporting date.
        if filters.invoice_id:
            query = query.filter(Transaction.invoice_id == filters.invoice_id)
        competence: Any = func.coalesce(
            Transaction.competence_month,
            sql_cast(func.date_trunc("month", Transaction.date), Date),
        )
        filter_date: Any = Transaction.date
        if filters.date_basis == "competence":
            filter_date = competence
        elif filters.card_date_basis == "competence":
            # Card purchases count in their invoice month, as the cashflow
            # card_spending does; account rows keep their own date.
            filter_date = case(
                (
                    Transaction.credit_card_id.isnot(None),
                    sql_cast(competence, DateTime),
                ),
                else_=Transaction.date,
            )
        if filters.date_from:
            query = query.filter(filter_date >= filters.date_from)
        if filters.date_to:
            query = query.filter(filter_date <= filters.date_to)

        # Content filters
        if filters.movement_type:
            query = query.filter(Transaction.movement_type.in_(filters.movement_type))
        if filters.source_ids:
            query = query.filter(
                or_(
                    Transaction.account_id.in_(filters.source_ids),
                    Transaction.credit_card_id.in_(filters.source_ids),
                )
            )
        if filters.description_contains:
            query = query.filter(
                Transaction.description.ilike(f"%{filters.description_contains}%")
            )

        # Amount filters
        if filters.amount_min is not None:
            query = query.filter(Transaction.amount >= filters.amount_min)
        if filters.amount_max is not None:
            query = query.filter(Transaction.amount <= filters.amount_max)

        # Status filters
        if filters.is_paid is not None:
            query = query.filter(Transaction.is_paid == filters.is_paid)
        if filters.ignored is not None:
            query = query.filter(Transaction.ignored.is_(filters.ignored))
        if filters.has_installment is not None:
            query = query.filter(
                Transaction.installment_id.isnot(None)
                if filters.has_installment
                else Transaction.installment_id.is_(None)
            )

        # Vendor & Subscription filters
        if filters.vendor_id:
            query = query.filter(Transaction.vendor_id == filters.vendor_id)
        if filters.subscription_id:
            query = query.filter(Transaction.subscription_id == filters.subscription_id)

        # Category and person. Filtering by Me also matches transactions with
        # no person, because no person means Me.
        if filters.category_ids or filters.uncategorized:
            conditions = []
            if filters.category_ids:
                conditions.append(Transaction.category_id.in_(filters.category_ids))
            if filters.uncategorized:
                conditions.append(Transaction.category_id.is_(None))
            query = query.filter(or_(*conditions))
        if filters.person_ids:
            picks_me = (
                self.db.query(Person.id)
                .filter(Person.id.in_(filters.person_ids), Person.is_me.is_(True))
                .first()
                is not None
            )
            person_match = Transaction.person_id.in_(filters.person_ids)
            if picks_me:
                person_match = or_(person_match, Transaction.person_id.is_(None))
            query = query.filter(person_match)

        return query

    def _apply_sorting(self, query, filters: TransactionFilters):
        sort_fields = {
            "date": Transaction.date,
            "amount": Transaction.amount,
            "created_at": Transaction.created_at,
        }

        default_field = Transaction.date
        field = sort_fields.get(filters.sort_by or default_field, default_field)

        # Ignored transactions always go last (False sorts before True)
        query = query.order_by(asc(Transaction.ignored))

        if filters.sort_order == "asc":
            query = query.order_by(asc(field))
        else:
            # Default to desc, with secondary sort by created_at desc
            query = query.order_by(desc(field), desc(Transaction.created_at))

        return query

    def _apply_pagination(self, query, filters: TransactionFilters):
        page = max(1, filters.page)
        per_page = min(100, max(1, filters.per_page))

        offset = (page - 1) * per_page
        return query.offset(offset).limit(per_page)

    def get_user_transactions_with_filters(
        self,
        user_id: UUID,
        filters: Optional[TransactionFilters] = None,
    ) -> Tuple[List[Transaction], int]:
        """
        Get all user transactions (from accounts and credit cards) using structured filters.

        Benefits:
        - ✅ Single endpoint for all user transactions
        - ✅ Consistent filtering interface across domains
        - ✅ Type-safe filter validation
        - ✅ Embedded pagination handling
        - ✅ Eager loads display relationships
        """
        # Base query for all user transactions with response relationships.
        query = (
            self.db.query(Transaction)
            .options(*self._transaction_load_options())
            .filter(Transaction.user_id == user_id)
        )

        # Apply structured filters
        if filters:
            query = self._apply_filters(query, filters)
            query = self._apply_sorting(query, filters)

            total_count = query.count()
            query = self._apply_pagination(query, filters)
        else:
            total_count = query.count()

        return query.all(), total_count

    def get_transactions_for_timeline(
        self, account_id: UUID, user_id: UUID, start_date: date, end_date: date
    ) -> List[Transaction]:
        return (
            self.db.query(Transaction)
            .options(*self._transaction_load_options())
            .filter(
                and_(
                    Transaction.account_id == account_id,
                    Transaction.user_id == user_id,
                    Transaction.date >= start_date,
                    Transaction.date <= end_date,
                    Transaction.is_deleted == False,
                )
            )
            .order_by(Transaction.date.asc())
            .all()
        )

    def get_balance_between(
        self,
        account_id: UUID,
        user_id: UUID,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
    ) -> Decimal:
        """Signed total of an account's transactions dated on or after
        `date_from` and before `date_to`. Either bound may be omitted.

        Deleted transactions never count toward a balance. Ignored ones do:
        ignoring a row only keeps it out of cashflow.
        """
        query = self.db.query(func.sum(signed_amount())).filter(
            Transaction.account_id == account_id,
            Transaction.user_id == user_id,
            Transaction.is_deleted.is_(False),
        )
        if date_from is not None:
            query = query.filter(Transaction.date >= date_from)
        if date_to is not None:
            query = query.filter(Transaction.date < date_to)

        return cast(Decimal, query.scalar() or Decimal("0.00"))

    def get_oldest_transaction_date(
        self, account_id: UUID, user_id: UUID
    ) -> Optional[date]:
        """The day of the account's oldest transaction that isn't deleted."""
        oldest = (
            self.db.query(func.min(Transaction.date))
            .filter(
                Transaction.account_id == account_id,
                Transaction.user_id == user_id,
                Transaction.is_deleted.is_(False),
            )
            .scalar()
        )
        return oldest.date() if oldest else None

    def get_transaction_count(self, account_id: UUID, user_id: UUID) -> int:
        return (
            self.db.query(Transaction)
            .filter(
                and_(
                    Transaction.account_id == account_id,
                    Transaction.user_id == user_id,
                    Transaction.is_deleted == False,
                )
            )
            .count()
        )

    def bulk_delete_by_ids(self, transaction_ids: List[UUID], user_id: UUID) -> int:
        """
        Bulk delete transactions by IDs, ensuring user ownership.

        Benefits:
        - ✅ User ownership validation for all transactions
        - ✅ High performance bulk delete via SQLAlchemy
        - ✅ Consistent error handling with rollback
        - ✅ Returns count of deleted transactions

        Args:
            transaction_ids: List of UUIDs to delete
            user_id: UUID of the user (for ownership validation)

        Returns:
            int: Number of transactions actually deleted

        Raises:
            Exception: If bulk delete fails, rolls back transaction
        """
        try:
            # Delete transactions with user ownership validation
            deleted_count = (
                self.db.query(Transaction)
                .filter(
                    and_(
                        Transaction.id.in_(transaction_ids),
                        Transaction.user_id == user_id,
                    )
                )
                .delete(synchronize_session=False)
            )

            self.db.commit()
            return deleted_count

        except Exception as e:
            self.db.rollback()
            raise e

    def delete_by_id(self, transaction_id: UUID, user_id: UUID) -> bool:
        """
        Delete a single transaction by ID, ensuring user ownership.

        Benefits:
        - ✅ User ownership validation
        - ✅ Safe deletion with rollback
        - ✅ CASCADE delete handles related records
        - ✅ Returns success status

        Args:
            transaction_id: UUID of the transaction to delete
            user_id: UUID of the user (for ownership validation)

        Returns:
            bool: True if deleted, False if not found or not owned

        Raises:
            Exception: If deletion fails, rolls back transaction
        """
        try:
            # Find transaction and verify ownership
            transaction = (
                self.db.query(Transaction)
                .filter(
                    and_(
                        Transaction.id == transaction_id, Transaction.user_id == user_id
                    )
                )
                .first()
            )

            if not transaction:
                return False

            # Delete the transaction (CASCADE will handle related records)
            self.db.delete(transaction)
            self.db.commit()
            return True

        except Exception as e:
            self.db.rollback()
            raise e

    def update_transaction(
        self, transaction_id: UUID, user_id: UUID, update_data: Dict[str, Any]
    ) -> Optional[Transaction]:
        try:
            transaction = (
                self.db.query(Transaction)
                .options(*self._transaction_load_options())
                .filter(
                    and_(
                        Transaction.id == transaction_id, Transaction.user_id == user_id
                    )
                )
                .first()
            )

            if not transaction:
                return None

            # `exclude_unset=True` in the service already limits updates to fields the
            # client actually sent. Preserve explicit `null` values here so PATCH can
            # clear nullable relationships like `vendor_id` or `subscription_id`.
            for key, value in update_data.items():
                setattr(transaction, key, value)

            transaction.updated_at = datetime.utcnow()

            self.db.commit()
            self.db.refresh(transaction)

            return transaction

        except Exception as e:
            self.db.rollback()
            raise e

    def bulk_update_transactions(
        self,
        transactions: List[Transaction],
        user_id: UUID,
        update_data: Dict[str, Any],
    ) -> List[Transaction]:
        """Apply updates inside the caller's still-open database transaction."""
        transaction_ids = [cast(UUID, transaction.id) for transaction in transactions]
        updated_at = datetime.utcnow()

        for transaction in transactions:
            for key, value in update_data.items():
                setattr(transaction, key, value)
            setattr(transaction, "updated_at", updated_at)

        self.db.flush()
        return self.get_by_ids(transaction_ids, user_id)
