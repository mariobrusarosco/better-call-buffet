from datetime import date
from decimal import Decimal
from typing import Dict, List
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.error_handlers import ValidationError
from app.domains.categories.service import CategoryService
from app.domains.spending.schemas import SpendingCell, SpendingResponse

# Live, non-ignored expenses and income, by competência month (rows without
# one fall back to their date's month). Income with an expense category is a
# refund: it lowers that category's spending instead of counting as income.
_TOTALS = text(
    """
    SELECT CASE
               WHEN t.movement_type = 'expense' OR c.kind = 'expense'
               THEN 'expense' ELSE 'income'
           END AS side,
           t.category_id,
           t.person_id,
           sum(CASE
                   WHEN t.movement_type = 'income' AND c.kind = 'expense'
                   THEN -t.amount ELSE t.amount
               END) AS total,
           count(*) AS transaction_count
    FROM transactions t
    LEFT JOIN categories c ON c.id = t.category_id
    WHERE t.user_id = :user_id
      AND NOT coalesce(t.is_deleted, false)
      AND NOT coalesce(t.ignored, false)
      AND t.movement_type IN ('expense', 'income')
      AND coalesce(
              t.competence_month, CAST(date_trunc('month', t.date) AS date)
          ) = :month
    GROUP BY 1, 2, 3
    """
)


def parse_month(month: str) -> date:
    try:
        year, number = month.split("-")
        return date(int(year), int(number), 1)
    except ValueError:
        raise ValidationError(
            message="Month must look like 2026-11", error_code="INVALID_MONTH"
        )


class SpendingService:
    def __init__(self, db: Session):
        self.db = db

    def get_month(self, user_id: UUID, month: str) -> SpendingResponse:
        month_start = parse_month(month)
        # No person on a transaction means Me.
        me_id = CategoryService(self.db).ensure_me(user_id).id

        sides: Dict[str, Dict[tuple, SpendingCell]] = {"expense": {}, "income": {}}
        rows = self.db.execute(
            _TOTALS, {"user_id": user_id, "month": month_start}
        ).mappings()
        for row in rows:
            person_id = row["person_id"] or me_id
            key = (row["category_id"], person_id)
            cells = sides[row["side"]]
            if key in cells:
                # Me's own rows and rows with no person land in the same cell.
                cells[key].total += row["total"]
                cells[key].transaction_count += row["transaction_count"]
            else:
                cells[key] = SpendingCell(
                    category_id=row["category_id"],
                    person_id=person_id,
                    total=row["total"],
                    transaction_count=row["transaction_count"],
                )

        expenses = self._sorted(sides["expense"])
        income = self._sorted(sides["income"])
        return SpendingResponse(
            month=month_start.strftime("%Y-%m"),
            expenses=expenses,
            income=income,
            total_expenses=sum((c.total for c in expenses), Decimal(0)),
            total_income=sum((c.total for c in income), Decimal(0)),
        )

    @staticmethod
    def _sorted(cells: Dict[tuple, SpendingCell]) -> List[SpendingCell]:
        return sorted(cells.values(), key=lambda cell: cell.total, reverse=True)
