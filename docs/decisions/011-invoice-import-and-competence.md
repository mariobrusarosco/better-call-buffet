# Invoice imports, source dates, and competência

Status: accepted, 2026-11-04.

## Problem

A November Nubank invoice of BRL 13,619.14 produced an October transaction total of BRL 8,149.67. The invoice spans September and October; the parser truncated its input, omitted purchases, and the frontend dropped refund movement types. Reuploads duplicated source rows.

## Decision

Keep three independent concepts: transaction `date` (source event), `competence_month` (editable budgeting/reporting month, stored as the first day of a month), and `invoice_id` (statement membership). Invoice competência defaults to its due month, as requested by the user. Imported transactions inherit that month unless individually overridden. Manual transactions default to their event month. A reporting month is not a payment date, and the due-month product convention does not claim to implement statutory accrual accounting.

Card transaction reports can explicitly select event dates or competência. Existing cash/balance calculations remain based on event dates. Invoice membership, rather than a date window, identifies the source rows. Do not infer membership for historic transactions solely from matching merchant/date/amount: legitimate identical rows exist.

Read every PDF page, fail explicitly on unreadable/image-only pages, and retain page coverage. Use deterministic extraction for recognized Nubank invoice layouts. For other layouts, send complete page-labelled text to the existing AI provider and require amount reconciliation; reject mismatches instead of storing an apparently successful import. No OCR is silently assumed.

Verify opening balance + current debits - current credits - prior payments = declared total using Decimal. Keep prior-invoice payments outside new purchase rows. Validate row coverage and cardholder subtotals in the supported Nubank layout. Page count alone and valid JSON alone are insufficient completeness checks.

Preserve explicit movement_type across the frontend/API boundary. Imported rows require it. Identify a source invoice by user/card/file SHA-256, and source transactions by invoice and row number. Repeat imports reuse the invoice and existing active rows; equal merchant/date/amount rows within a statement remain distinct.

## Tradeoffs

A bank-specific parser needs maintained fixtures when the layout changes, but provides row-level evidence and avoids model omissions. Generic AI remains a fallback guarded by reconciliation, not a proof that every semantic detail was recovered. Unknown layouts or unreadable pages require review rather than partial success.

Competência adds a second reporting axis and must be visible in the UI. Historical records fall back to their existing date; no guessed invoice association or destructive cleanup is performed.
