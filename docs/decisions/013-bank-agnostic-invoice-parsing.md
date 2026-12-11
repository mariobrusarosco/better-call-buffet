# ADR 013: Bank-Agnostic Invoice Parsing

**Status:** Accepted
**Date:** 2026-11-10
**Amends:** ADR 011 - invoice parsing (competência and source membership are unchanged)

## Context

Invoice PDFs were parsed by sending their text to the AI provider. That path had
concrete problems:

- The prompt used the bank-statement sign convention on card invoices: negative
  values and "pagamentos" were expenses. On a card invoice purchases are
  unsigned and credits are negative, and a payment of the previous invoice is
  neither spending nor income.
- Text was cut at 12,000 characters, so long invoices lost their last pages.
- The language was hardcoded to Portuguese; the Ollama provider had no invoice
  method at all.
- Nothing suggested a category, and nothing checked the rows against the total.

A Nubank-specific parser fixed some of this and was reverted on 2026-11-08: one
parser per bank does not scale, and it rejected imports that did not reconcile.

## Decision

Parse invoices with generic patterns that every bank shares, and use the AI only
when those patterns cannot explain the invoice.

1. **Generic rules** (`app/domains/invoices/parsing/`). An invoice is a summary
   with labelled values plus rows that start with a date and end with an amount,
   grouped in sections. The rules read money in any common format, dates in
   either day/month order (decided per document), two rows per line, labels
   printed above their values, and section headers that mark credits or future
   installments.
2. **Language lexicons, not bank layouts** (`locales.py`). Each language adds
   month names, summary labels, section headers, refund/fee/payment words and
   category hints. Words from every language are always active because invoices
   mix them. Portuguese and English ship now; the upload endpoint takes
   `language=pt|en|auto`.
3. **Classification** (`classify.py`). Each row gets a kind (purchase, refund,
   cashback, payment, fee, interest, tax, credit) and a movement type derived
   from it. A printed sign wins; unsigned rows take their section's direction or
   a strong refund word ("estorno", "refund"). Payment words only count on
   credits, so "PAG*MERCHANT" stays a purchase. Installments and card digits are
   extracted.
4. **Category suggestions.** Merchant and keyword hints map a row to a generic
   category ("food", "transport"...). The suggestion is mapped onto the user's
   own tag when one means the same thing in any supported language
   ("Alimentação", "Food"), or when a tag names the merchant ("Netflix").
5. **Reconciliation decides, never blocks.** The rows must match the declared
   total as `debits - credits` or `previous balance - payments + debits -
   credits`. When the rules reconcile, no AI call is made. Otherwise the AI reads
   the whole page-labelled text with a corrected prompt, its answer goes through
   the same normalization and classification, and the parse that explains the
   total best is kept. An unreconciled result is still saved with warnings in
   `raw_invoice.import_audit`.
6. **Payments are separate.** Payments of earlier invoices go to
   `raw_invoice.payments`, never to `transactions`, so they cannot be imported as
   spending or income.

## Alternatives

- **One parser per bank.** Exact for known layouts, but needs a new parser and
  fixtures for every bank and every layout change. Rejected (and reverted once).
- **AI only, with a better prompt.** Bank-agnostic, but every import costs a
  model call, results vary between runs, and long invoices strain output limits.
  Kept as the fallback.
- **Reject unreconciled imports.** Safer on paper, but blocked real imports.
  Replaced by warnings and the audit record.

## Consequences

- Most invoices parse offline, deterministically, and for free.
- New banks need no code; a new language needs a lexicon entry.
- Every stored invoice records how it was parsed (`method`), whether it
  reconciled, and why not.
- Keyword lists are heuristics. A wrong category is only a suggestion; a wrong
  sign shows up as an unreconciled total.
- The frontend can use the new optional fields (`kind`, `category`,
  `category_key`, `category_source`, installments, `payments`, warnings). Older
  stored invoices still validate.
