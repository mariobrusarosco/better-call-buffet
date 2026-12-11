"""The parser's result, independent of whether rules or AI produced it."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from .classify import RowClassification
from .reconcile import Reconciliation


@dataclass
class InvoiceRow:
    date: date
    amount: Decimal  # unsigned; the kind says which way it moves
    row: RowClassification
    page: Optional[int] = None
    tags: List[str] = field(default_factory=list)

    @property
    def is_payment(self) -> bool:
        return self.row.kind == "payment"

    def as_raw(self, number: Optional[int]) -> Dict[str, Any]:
        return dict(
            date=self.date.isoformat(),
            description=self.row.description,
            amount=f"{self.amount:.2f}",
            movement_type=self.row.movement_type,
            tags=list(self.tags),
            kind=self.row.kind,
            category=self.row.category,
            category_key=self.row.category_key,
            category_source=self.row.category_source,
            installment_number=self.row.installment_number,
            installment_total=self.row.installment_total,
            card_last4=self.row.card_last4,
            invoice_row=number,
            source_page=self.page,
        )


@dataclass
class ParsedInvoice:
    method: str  # "rules" or "ai"
    language: str
    total_due: Optional[Decimal] = None
    due_date: Optional[date] = None
    period: Optional[Tuple[date, date]] = None
    min_payment: Optional[Decimal] = None
    rows: List[InvoiceRow] = field(default_factory=list)
    payments: List[InvoiceRow] = field(default_factory=list)
    installment_options: List[Dict[str, Any]] = field(default_factory=list)
    next_due_info: Optional[Dict[str, Any]] = None
    reconciliation: Optional[Reconciliation] = None
    warnings: List[str] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)

    @property
    def usable(self) -> bool:
        """Enough to create an invoice: a due date, a total and some rows."""
        return (
            self.due_date is not None and self.total_due is not None and bool(self.rows)
        )

    @property
    def reconciled(self) -> bool:
        return bool(self.reconciliation and self.reconciliation.reconciled)

    @property
    def difference(self) -> Optional[Decimal]:
        return self.reconciliation.difference if self.reconciliation else None

    def missing(self) -> List[str]:
        names = []
        if self.due_date is None:
            names.append("due date")
        if self.total_due is None:
            names.append("total due")
        if not self.rows:
            names.append("transactions")
        return names

    def inferred_period(self) -> Optional[Tuple[date, date]]:
        """Period from the rows when the invoice does not print one.

        Installment rows keep their original purchase date, months earlier,
        so they are ignored when other rows exist.
        """
        rows = [r for r in self.rows if r.row.installment_number is None] or self.rows
        if not rows:
            return None
        dates = [r.date for r in rows]
        return min(dates), max(dates)

    def to_raw_invoice(self, page_count: int) -> Dict[str, Any]:
        """The ``CreditCardRawInvoice`` payload stored on the invoice."""
        assert self.due_date is not None and self.total_due is not None
        period = self.period or self.inferred_period()
        kinds: Dict[str, int] = {}
        for row in self.rows + self.payments:
            kinds[row.row.kind] = kinds.get(row.row.kind, 0) + 1
        audit: Dict[str, Any] = dict(
            method=self.method,
            language=self.language,
            page_count=page_count,
            transaction_count=len(self.rows),
            payment_count=len(self.payments),
            kinds=kinds,
            warnings=list(self.warnings),
            **self.stats,
        )
        if self.reconciliation:
            audit.update(self.reconciliation.as_audit())
        opening = self.reconciliation.opening_balance if self.reconciliation else None
        return dict(
            total_due=f"{self.total_due:.2f}",
            due_date=self.due_date.isoformat(),
            period=(
                f"{period[0].isoformat()} to {period[1].isoformat()}" if period else ""
            ),
            min_payment="" if self.min_payment is None else f"{self.min_payment:.2f}",
            installment_options=list(self.installment_options),
            transactions=[row.as_raw(i) for i, row in enumerate(self.rows, 1)],
            payments=[row.as_raw(None) for row in self.payments],
            opening_balance=None if opening is None else f"{opening:.2f}",
            next_due_info=self.next_due_info,
            language=self.language,
            import_audit=audit,
        )
