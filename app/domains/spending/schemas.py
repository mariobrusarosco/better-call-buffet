from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel


class SpendingCell(BaseModel):
    """Money for one category and one person. No category: uncategorized."""

    category_id: Optional[UUID] = None
    person_id: UUID
    total: Decimal
    transaction_count: int


class SpendingResponse(BaseModel):
    month: str  # YYYY-MM, by competência
    expenses: List[SpendingCell]
    income: List[SpendingCell]
    total_expenses: Decimal
    total_income: Decimal
