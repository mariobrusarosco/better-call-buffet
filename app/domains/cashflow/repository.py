from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import case, func
from sqlalchemy.orm import Query, Session

from app.domains.cashflow.scope import cashflow_scope
from app.domains.credit_cards.models import CreditCard
from app.domains.transactions.constants import MovementType
from app.domains.transactions.models import Transaction


class CashflowRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_monthly_cashflow(
        self,
        user_id: UUID,
        date_from: date,
        date_to: date,
        account_id: Optional[UUID] = None,
    ) -> List[Dict[str, Any]]:
        """
        Aggregates transaction data by month to calculate income and expenses.
        """
        # Truncate date to month: TO_CHAR(date, 'YYYY-MM')
        month_col = func.to_char(Transaction.date, "YYYY-MM").label("month")

        # Aggregations
        income_sum = func.sum(
            case((Transaction.movement_type == "income", Transaction.amount), else_=0)
        ).label("income")

        expense_sum = func.sum(
            case((Transaction.movement_type == "expense", Transaction.amount), else_=0)
        ).label("expenses")

        query = self.db.query(month_col, income_sum, expense_sum)
        query = cashflow_scope(query, user_id, date_from, date_to)

        if account_id:
            query = query.filter(Transaction.account_id == account_id)

        results = query.group_by(month_col).order_by(month_col).all()

        # Format results as dicts
        return [
            {
                "month": r.month,
                "income": r.income or 0,
                "expenses": r.expenses or 0,
            }
            for r in results
        ]

    def get_card_spending(
        self,
        user_id: UUID,
        date_from: date,
        date_to: date,
        account_id: UUID,
        date_basis: str = "transaction",
    ) -> Decimal:
        """
        Total spent on the credit cards this account pays, by purchase date.
        """
        query: Query = self.db.query(
            func.sum(
                case(
                    (
                        Transaction.movement_type == MovementType.EXPENSE.value,
                        Transaction.amount,
                    ),
                    (
                        Transaction.movement_type == MovementType.INCOME.value,
                        -Transaction.amount,
                    ),
                    else_=0,
                )
            )
        ).join(CreditCard, Transaction.credit_card_id == CreditCard.id)
        query = cashflow_scope(query, user_id, date_from, date_to, date_basis)
        query = query.filter(
            CreditCard.account_id == account_id,
        )
        return query.scalar() or Decimal(0)
