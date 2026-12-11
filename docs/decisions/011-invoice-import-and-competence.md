# Invoice imports, source dates, and competência

Status: competência retained; parser changes reverted at user request, 2026-11-08. Parsing is now described by [ADR 013](013-bank-agnostic-invoice-parsing.md).

## Problem

A November Nubank invoice of BRL 13,619.14 produced an October transaction total of BRL 8,149.67. The invoice spans September and October; the parser truncated its input, omitted purchases, and the frontend dropped refund movement types. Reuploads duplicated source rows.

## Decision

Keep three independent concepts: transaction `date` (source event), `competence_month` (editable budgeting/reporting month, stored as the first day of a month), and `invoice_id` (statement membership). Invoice competência defaults to its due month, as requested by the user. Imported transactions inherit that month unless individually overridden. Manual transactions default to their event month. A reporting month is not a payment date, and the due-month product convention does not claim to implement statutory accrual accounting.

Card transaction reports can explicitly select event dates or competência. Existing cash/balance calculations remain based on event dates. Invoice membership, rather than a date window, identifies the source rows. Do not infer membership for historic transactions solely from matching merchant/date/amount: legitimate identical rows exist.

The parser changes described in the original decision have been reverted. Invoice parsing uses the PDF extraction, AI methods, providers, prompts, and AI response models from `84b15b4`. There is no bank-specific parser, per-page extraction pipeline, source-coverage requirement, reconciliation-only import/save prerequisite, or invoice model override. The reporting-month and source-membership schema remains additive; no saved data was changed.

Preserve explicit movement_type across the frontend/API boundary. Imported rows require it. Identify a source invoice by user/card/file SHA-256, and source transactions by invoice and row number. Repeat imports reuse the invoice and existing active rows; equal merchant/date/amount rows within a statement remain distinct.

## Tradeoffs

The restored parser has its original behavior and limitations. It does not certify page coverage or reconcile the invoice total.

Competência adds a second reporting axis and must be visible in the UI. Historical records fall back to their existing date; no guessed invoice association or destructive cleanup is performed.
