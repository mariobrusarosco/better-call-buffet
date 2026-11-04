from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel


class MonthlyCashflow(BaseModel):
    month: str  # YYYY-MM
    income: Decimal
    expenses: Decimal
    savings: Decimal


class CashflowSummary(BaseModel):
    total_income: Decimal
    total_expenses: Decimal
    net_cashflow: Decimal
    savings_rate: float
    # Only with account_id: spending on that account's cards, not in the totals
    card_spending: Optional[Decimal] = None
    monthly_data: List[MonthlyCashflow]
