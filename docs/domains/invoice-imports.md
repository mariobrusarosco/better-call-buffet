# Invoice import contract

See [ADR 013](../decisions/013-bank-agnostic-invoice-parsing.md) for the reasoning.

## Upload

`POST /api/v1/credit_cards/{id}/invoices/parse-pdf?language=auto|pt|en`

1. Read the text of every page. Pages without text become warnings.
2. Parse with the bank-agnostic rules in `app/domains/invoices/parsing/`.
3. If the rows do not add up to the declared total, ask the AI provider (when
   configured) and keep the parse that explains the total best.
4. Create the invoice. The frontend picks which rows to import.

Errors: `422` when neither the rules nor the AI find a due date, a total and at
least one row; the message says what is missing.

## `raw_invoice` fields added by the parser

All optional; invoices stored earlier still validate.

| Field | Meaning |
|---|---|
| `transactions[].kind` | purchase, refund, cashback, fee, interest, tax, credit |
| `transactions[].movement_type` | expense for charges, income for credits |
| `transactions[].category` | suggested category: a user tag name when one fits, else a generic name in the invoice language |
| `transactions[].category_key` | stable key: food, groceries, transport, fuel, health, subscriptions, shopping, travel, education, entertainment, home, utilities, fees |
| `transactions[].category_source` | `user_tag`, `rule` or `ai` |
| `transactions[].installment_number` / `installment_total` | "PARC 02/10" → 2 / 10 |
| `transactions[].card_last4` | card digits printed on the row |
| `transactions[].invoice_row` / `source_page` | row order and PDF page |
| `payments[]` | payments of earlier invoices (`kind: payment`, `movement_type: transfer`); never import them as spending or income |
| `opening_balance` | previous invoice balance, when printed |
| `language` | language used to parse |
| `import_audit` | `method` (rules/ai), `status` (reconciled/unreconciled), `formula`, totals, `difference`, `warnings`, skipped future installments, unreadable lines |

## Adding a language

Add an `InvoiceLocale` and a `_Lexicon` in `parsing/locales.py` (months, labels,
sections, kind words, category words and synonyms) and a prompt branch in
`ai_prompts.py`. Add an invoice-shaped fixture to
`tests/domains/invoices/invoice_layouts.py`.

## Reporting behavior

The card list defaults to competência and offers a purchase-date selector. Cash-account totals and balance history continue to use actual transaction dates.

The invoice history and import review expose the invoice month. Editing it moves linked transactions that still use the old invoice month; individual overrides to another month are retained. The transaction editor exposes its own month override. Old transactions without source provenance are not automatically relinked to an invoice.
