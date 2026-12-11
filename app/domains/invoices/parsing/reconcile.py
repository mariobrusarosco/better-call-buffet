"""Check parsed rows against the total the invoice declares.

Banks print the amount due in one of two ways:

- current charges only: ``debits - credits``;
- carrying the previous invoice: ``previous balance - payments + debits - credits``.

A parse is reconciled when either matches the declared total to the cent.
Reconciliation never blocks an import; it decides which parse to trust and
tells the user when the rows do not add up.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, List, Optional, Sequence

ZERO = Decimal("0.00")


@dataclass(frozen=True)
class Reconciliation:
    declared_total: Optional[Decimal]
    debits: Decimal
    credits: Decimal
    payments: Decimal
    opening_balance: Optional[Decimal]
    calculated_total: Decimal
    difference: Optional[Decimal]
    formula: Optional[str]

    @property
    def reconciled(self) -> bool:
        return self.difference is not None and self.difference == 0

    def as_audit(self) -> dict:
        def money(value: Optional[Decimal]) -> Optional[str]:
            return None if value is None else f"{value:.2f}"

        return dict(
            status="reconciled" if self.reconciled else "unreconciled",
            formula=self.formula,
            declared_total=money(self.declared_total),
            calculated_total=money(self.calculated_total),
            difference=money(self.difference),
            debits=money(self.debits),
            credits=money(self.credits),
            payments=money(self.payments),
            opening_balance=money(self.opening_balance),
        )


def reconcile(
    debit_amounts: Iterable[Decimal],
    credit_amounts: Iterable[Decimal],
    payment_amounts: Iterable[Decimal],
    total: Optional[Decimal],
    opening_balance: Optional[Decimal] = None,
    payments_total: Optional[Decimal] = None,
) -> Reconciliation:
    debits = sum(debit_amounts, ZERO)
    credits = sum(credit_amounts, ZERO)
    payments = sum(payment_amounts, ZERO)
    if not payments and payments_total:
        payments = abs(payments_total)
    current = debits - credits
    options = [("current_charges", current)]
    if opening_balance is not None:
        options.append(("previous_balance", opening_balance - payments + current))
    if total is None:
        return Reconciliation(
            None, debits, credits, payments, opening_balance, current, None, None
        )
    formula, calculated = min(options, key=lambda option: abs(total - option[1]))
    difference = total - calculated
    return Reconciliation(
        total,
        debits,
        credits,
        payments,
        opening_balance,
        calculated,
        difference,
        formula if difference == 0 else None,
    )


def best_reconciliation(
    debit_amounts: Sequence[Decimal],
    credit_amounts: Sequence[Decimal],
    payment_amounts: Sequence[Decimal],
    totals: Sequence[Decimal],
    openings: Sequence[Decimal],
    payments_total: Optional[Decimal] = None,
) -> Reconciliation:
    """Try every printed total/previous-balance pair; keep the closest.

    Invoices print the same label more than once (installment simulations
    reuse "Total a pagar"), so the candidate that explains the rows wins.
    """
    total_options: List[Optional[Decimal]] = list(totals) or [None]
    opening_options: List[Optional[Decimal]] = list(openings) or [None]
    results = [
        reconcile(
            debit_amounts,
            credit_amounts,
            payment_amounts,
            total,
            opening,
            payments_total,
        )
        for total in total_options
        for opening in opening_options
    ]
    return min(
        results,
        key=lambda result: (
            result.difference is None,
            abs(result.difference) if result.difference is not None else 0,
        ),
    )
