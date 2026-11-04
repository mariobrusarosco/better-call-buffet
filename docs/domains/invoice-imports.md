# Invoice import contract

1. Extract every page or report the unreadable page number. Truly blank pages count as processed.
2. Recognize the supported Nubank text layout and parse source rows, signs, dates, and cardholder totals without AI. Reject unrecognized dated rows.
3. Separate prior-invoice settlements from current expenses/refunds. Reconcile against opening balance and amount due with Decimal arithmetic.
4. Return page coverage, debit/credit totals, settlement totals, and calculated balance in `raw_invoice.import_audit`.
5. Default invoice competência to its due month; preserve purchase dates and allow month overrides.
6. Save selected current rows with explicit movement_type, invoice_id, and stable invoice_row. Validate invoice ownership/card and prevent duplicate active source rows.
7. A valid retry of the same source returns its existing invoice. Soft-deleted source rows can be imported again.

For the November 2026 regression: 10 processed pages, 131 debit rows for 13628.59, four credits for 9.45, 135 current rows net 13619.14, and a separate prior settlement of 10449.49. Two identical Uber 17.97 rows must survive.

## Reporting behavior

The card list defaults to competência and offers a purchase-date selector. The account overview requests net card spending by competência, including refunds as reductions. Its cash-account totals and balance history continue to use actual transaction dates. Existing cashflow views and other date-based consumers retain their current behavior; this change does not silently change every report in the application.

The invoice history and import review expose the invoice month. Editing it moves linked transactions that still use the old invoice month; individual overrides to another month are retained. The transaction editor exposes its own month override. Old transactions without source provenance are not automatically relinked to an invoice.

## Verified rollout

The additive migration was upgraded, downgraded, and upgraded again in an isolated database, and Alembic reported no schema drift. It was then applied to local development. The actual 10-page November PDF was exercised through upload, bulk save, retry, net card reporting, and invoice-month editing in an isolated transaction and rolled back. No transactions from that check were inserted into the user's local ledger.
