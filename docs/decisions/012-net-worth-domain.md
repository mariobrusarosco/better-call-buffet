# ADR 012: Net Worth Domain

**Status:** Accepted; section 8's scope rule amended by
[ADR 014](014-user-settings-domain.md)
**Date:** 2026-11-06
**Amends:** ADR 010 - the Cashflow scope (rows on investment accounts leave the
all-accounts totals)

## Context

Users want one number, followed month by month: what they own minus what they
owe. The app doesn't have it. The closest things are:

- `GET /accounts/balance/total`, which sums active account balances and knows
  nothing about debt.
- The spreadsheet's "Net Worth" row, which `GET /investments` reproduces. It only
  covers the investment portfolio.

The frontend's dashboard plan also refuses to present cashflow as net-worth
history, and asks for a dedicated backend contract.

Most inputs already exist: account balances, closings, card transactions,
invoices and installments. What's missing is anywhere to record a home, a car or
a mortgage.

### What the inputs look like today

We checked these inputs against the code and the local database on 2026-11-06
(1 user, 17 accounts, 210 transactions, 2 cards, 6 invoices, 15 installment
plans). Balances are left out of this record on purpose: row counts and
percentages carry the argument.

- **The account total reads about 8% too high.** It leaves out the open invoice
  and 87 future installments that run until September 2027.
- **`ignored` does more than it was meant to.** On 2026-10-30 we decided that
  users mark invoice payments as `ignored` so card spending isn't counted twice,
  reading the flag as "excluded from totals". The code also skips those rows in
  balances and investment movements (`get_balance_between`,
  `get_transactions_for_timeline`, `get_movements_by_account`). So an ignored
  payment never lowers the bank balance, and two ignored deposits count as
  market profit: one month of one investment shows 71.9% where the market gave
  2.2%.
- **Imports left duplicates, some hidden behind `ignored`.** The main cash
  account's September statement was imported twice, leaving 16 same-day,
  same-amount pairs. In 8 pairs both copies are ignored, in 3 only one is, and in
  5 neither is, so those already count twice. One invoice was also imported three
  times, leaving 26 extra card rows. Across the data the flag holds these copies,
  transfers between the user's own accounts and invoice payments.
- **The main cash account can't be corrected.** It has no balance point, and
  `save_closing` accepts investment accounts only. Its balance is just the sum of
  its rows, and that sum is negative.
- **Card debt isn't stored anywhere.** `CreditCard.current_balance` is zero on
  both cards and nothing updates it. `Invoice.is_paid` is false on all 6 invoices,
  and nothing ties a bank payment to an invoice. Only 1 of the 6 invoices has a
  total, a period and a due date, and only 17 of 140 card rows have a competence
  month.
- **Installment status isn't enough.** 17 installments are still `pending` with
  past dates.
- **Cashflow counts investment deposits as income.** `cashflow_scope` has no
  account filter, and 83% of this year's `income` by value sits on investment
  accounts.
- **There is one currency.** All 17 accounts are BRL.

## Decision drivers

- A wrong net worth is worse than none, so the inputs get fixed first.
- One rule everywhere: the latest observed value, then known movements after it.
  Accounts already work this way.
- Compute on read, as `investments`, `cashflow` and the balance timeline do.
- Store only what no other domain tracks, and count everything once.
- Most of this data is typed by hand, so every number must say how fresh it is.

## Decision

### 1. A read model plus one stored concept

`net_worth` computes its answers from other domains' data, the way `investments`
and `forecast` do. Its only new tables hold what no domain tracks: **items**,
meaning things the user owns or owes outside accounts, cards and installment
plans, and the value of each item over time.

| Line | Side | Source |
|---|---|---|
| Cash, savings, investments | Asset | `Account` + `BalancePoint` |
| Real estate, vehicles, valuables, business stakes, money owed to the user | Asset | `NetWorthItem` (new) |
| Open invoices and unbilled card rows | Liability | `Invoice` + `Transaction` |
| Future installments | Liability | `Installment` |
| Mortgage, car financing, student loans | Liability | `NetWorthItem` (new) |

Net worth is assets minus liabilities.

### 2. Fix the inputs first

These ship before the domain, in this order:

1. **Duplicates get deleted, not ignored.** Review the same-day, same-amount pairs
   by hand and soft-delete the real duplicates. This must happen before step 2,
   or they start counting. `DELETE /transactions` removes rows for good, so the
   clean-up sets `is_deleted` instead.
2. **`ignored` means out of cashflow, never out of a balance.** Remove the filter
   from `get_balance_between`, `get_transactions_for_timeline` and
   `get_movements_by_account`. `cashflow_scope` keeps it. An ignored invoice
   payment now lowers the bank balance, and an ignored deposit counts as a
   movement instead of profit. Marking stays manual, as decided on 2026-10-30.
3. **Every account can have closings.** `save_closing` drops its investment-only
   guard, and closings can be negative outside investment accounts. An opening
   has every transaction counted on top of it, so a first balance dated after the
   account's oldest row must not become the opening. In that case `save_closing`
   first adds a zero opening the day before the oldest row. Rows before a closing
   stop mattering, so closings also absorb missing rows and leftover duplicates.
4. **All-accounts cashflow leaves out investment accounts.** Rows on those
   accounts are money moving between the user's own pockets. They leave the
   monthly totals and the views, keep counting as movements for investment
   profit, and still appear when a request asks for that one account. Net worth
   can then take "saved" straight from `net_cashflow`, so the two reports agree.

### 3. How each line is calculated

| Line | Value at the end of day D |
|---|---|
| Accounts | `balance_at_end_of`: the latest closing up to D, plus rows after it. Every non-deleted account counts, active or not, so closing an account never rewrites past months |
| Items | The latest value on or before D, else `start_value`, times the ownership share. Zero before `start_date` and from `end_date` on |
| Cards | If an invoice is open at D (`period_end` ≤ D ≤ `due_date`), its `total_amount` plus rows after `period_end`. Otherwise, rows up to D whose due date is after D |
| Installments | Due after D, on a plan started by D that isn't cancelled, and not paid by a linked transaction dated up to D |

- **An imported invoice acts as the card's closing.** Its total comes from the
  bank and is reconciled at import (ADR 011), so it beats summing rows.
- **A card row's due date** comes from its `competence_month` and the card's due
  day. A row with no competence month falls in the month after the purchase.
- **Invoices are assumed paid on their due date,** because nothing records the
  payment.
- **Installments use dates, not status.** Past months stay right after a later
  link, and `pending` rows with past dates aren't counted on top of what was
  already billed.
- **History is computed on read.** `GET /net_worth/history` applies these rules at
  each month-end, so editing a transaction or backfilling a closing corrects past
  months.

### 4. Items

One table, `net_worth_items`, holds both sides, because they share a lifecycle and
a value history and differ only in sign.

| Column | Meaning |
|---|---|
| `kind` | `asset` or `liability`. Decides the sign |
| `category` | Assets: `real_estate`, `vehicle`, `valuable`, `business`, `receivable`, `other`. Liabilities: `mortgage`, `vehicle_loan`, `personal_loan`, `student_loan`, `tax_debt`, `other` |
| `name`, `description`, `currency` | As on `Account` |
| `broker_id` | Optional lender or custodian |
| `secured_item_id` | Liabilities only: the asset behind the debt, such as the home behind a mortgage |
| `liquidity` | Assets only: `liquid`, `locked` or `illiquid` |
| `ownership_percentage` | The user's share, 100 by default |
| `start_date`, `start_value` | When it began, and what it cost or what was borrowed. The market never changes these |
| `end_date`, `end_value` | When it was sold or paid off, and for how much |
| `is_deleted` | Soft delete, as elsewhere |

`net_worth_item_values` is the time series, shaped like `BalancePoint`: `item_id`,
`date`, `value`, `source` (`manual`, `statement`, `appraisal`, `market_table`) and
`note`, unique on `item_id` and `date`. `value` is the whole item; the ownership
share applies on read.

`kind`, `category`, `liquidity` and `source` are strings with CHECK constraints and
a `constants.py`, like `BalancePoint.timeline_status`. Adding a category is then a
plain migration, not an `ALTER TYPE`.

What goes where:

- **Anything with a ledger stays an account.** FGTS fits as an investment account
  with closings, as previdência already does.
- **Fixed parcels stay in `InstallmentPlan`.** `credit_card_id` is nullable, so a
  carnê already fits and already counts.
- **Items are the rest:** things with a value but no transactions, and debts whose
  balance the lender sets. The user types that balance each month from the
  lender's statement, as with a closing.

### 5. What changed between two dates

`GET /net_worth/bridge` explains the change in net worth. Each line is positive
when it raises net worth.

| Line | Meaning |
|---|---|
| `saved` | `net_cashflow` for the range |
| `market_growth` | Investment profit: each closing minus the previous one and the movements between them |
| `revaluation` | Change in asset item values while held, including the gap between the last value and `end_value` |
| `debt_paid_down` | Drop in liability item balances. Negative when interest or indexation raises them |
| `installments` | Change in future installments, positive when they shrink |
| `opening_balances` | Accounts opened inside the range: money that entered tracking, not a gain |
| `unexplained` | Whatever the lines above don't cover |

`unexplained` is a reconciliation check between the balance sheet and the ledger.
Near zero means they agree. Anything else points to missing rows, a wrong closing,
or an invoice whose rows don't add up to its total.

Buying or selling an item swaps it for cash or debt, so `start_value` and
`end_value` are not gains. The matching bank row gets marked `ignored`, like any
other move between the user's own pockets.

### 6. Liquidity, freshness and currency

- **Liquidity:** `accounts` gets a nullable `liquidity` column with the same values
  as items. Until it's set, cash and savings count as `liquid` and investments as
  `locked`. Liquid net worth is liquid assets minus unsecured debt: cards,
  installments and liability items with no `secured_item_id`. A mortgage is netted
  against its home instead.
- **Freshness:** each line reports when it was last observed and whether that is
  stale. The limits live in `constants.py`: about a month for accounts and cards,
  and a year for items.
- **Currency:** the first version reports in BRL. Anything in another currency is
  listed apart and never added in.

### 7. API and layout

| Endpoint | Returns |
|---|---|
| `GET /net_worth?as_of=` | The balance sheet: totals, groups, lines and freshness |
| `GET /net_worth/history?date_from=&date_to=` | Month-end series, the contract the frontend dashboard plan asks for |
| `GET /net_worth/bridge?date_from=&date_to=` | The lines in section 5 |
| `GET`, `POST /net_worth/items` | List and create items |
| `GET`, `PATCH`, `DELETE /net_worth/items/{id}` | Read, update and soft-delete an item |
| `GET /net_worth/items/{id}/values` | An item's value history |
| `PUT`, `DELETE /net_worth/items/{id}/values/{date}` | Save or remove a value. Saving the same date again replaces it, as with closings |

The layout mirrors `cashflow/views`: the read model in `app/domains/net_worth/`, the
stored entities in `app/domains/net_worth/items/`. Schemas follow the standard
names (`NetWorthItemCreate`, `NetWorthItemUpdate`, `NetWorthItemResponse`,
`NetWorthItemListResponse`).

### 8. The first release covers investment accounts only

Sections 1 to 7 describe where the domain is going. It gets there in stages,
starting with investment accounts alone. They have regular closings, while the
cash account has one month of rows and no closing yet, and the card rule needs
metadata most invoices don't have.

- **Debts stay out too.** Counting debts without cash would make net worth jump at
  every invoice payment: the debt disappears, but the cash that paid it was never
  counted. So the scope is investments alone or everything, and cash and debts
  join together in one later release. From step 3 on,
  [ADR 014](014-user-settings-domain.md) replaces this rule: a debt counts with
  the account that pays it, so users can choose which account types count.
- **The API says what it covers.** Every response carries `scope: "investments"`,
  so a screen can't present the figure as the whole picture. It reads about 7%
  above the full figure, and matches the spreadsheet's "Net Worth" row.
- **The shape doesn't change.** The balance sheet keeps assets, liabilities and
  groups, with liabilities empty, and the bridge returns a list of keyed lines.
  Widening the scope adds groups and lines, not new fields.
- **The bridge has `deposits` instead of `saved`.** A deposit is money entering the
  scope from outside it, so it isn't savings yet. When cash joins, deposits become
  moves inside the scope and `saved` takes their place. With only closings and
  movements to reconcile, `unexplained` stays at zero unless an account has
  movements dated before its opening.

## Consequences

### Positive

- One number that counts debt, built mostly from data the app already has.
- Accounts, invoices and items follow the same rule, so there's one idea to learn.
- The `ignored` fix corrects bank balances and investment profit everywhere, not
  only in net worth.
- The first release needs no migration.
- `unexplained` makes the balance sheet and the ledger check each other, which
  matters when most data is typed or imported by hand.
- History corrects itself when data is fixed.

### Negative

- Numbers users already see will change: bank balances and investment profit
  (step 2), and cashflow income and expense totals (step 4).
- Three tests pin today's behavior and must change:
  `test_monthly_summary_reproduces_the_spreadsheet`,
  `test_save_closing_rejects_accounts_that_are_not_investments` and
  `test_the_form_is_rejected_for_cash_accounts_and_bad_dates`.
- The frontend's closing form lives in its investments domain, so other accounts
  need a way in, and the monthly routine grows by one closing per cash account.
- Until cash and debts join, the figure is the investment portfolio rather than a
  full net worth, and `GET /investments` already gives its total. The new value is
  the month-end history and the split between deposits and market growth.
- A late invoice reads as paid from its due date until the bank row arrives.
- Older months are approximate, because few invoices and card rows carry the
  metadata the card rule prefers. The one invoice with a due date also disagrees
  with its card's due day, so the fallback is only as good as that field.
- Future installments only cover plans the user created. A parcelled purchase with
  no plan stays invisible until its rows arrive.
- An item has one ownership share, so changing it changes past months too.
- History has no frozen record: a past month can change when data is corrected.
- `net_worth` reads from most of the financial domains, so a change in any of them
  can move its numbers. Tests should pin the identity: the bridge lines must add
  up to the change in net worth.

## Rejected alternatives

### Houses and loans as new account types

Monarch and Lunch Money work this way. Here, `Account.broker_id` is required,
opening balances can't be negative, and every account list and transaction form
would offer the apartment as spendable money.

### Separate `assets` and `liabilities` tables

Same lifecycle, same value history, opposite sign. Two tables would mean two of
every layer for one behavior.

### Stored snapshots

Monarch saves one daily. Lunch Money saves one monthly, and later edits don't
change past periods. Here corrections should reach history, because closings get
backfilled and invoices arrive late. The app has no scheduler, and at this data
size computing on read costs nothing.

### Keep `ignored` as it is and subtract all card purchases

If ignored rows were only invoice payments, balances minus all card purchases
would give the right total, because the payment is missing from both sides. But
the flag also holds transfers and apparent duplicates, and the split between cash
and debt would still be wrong.

### Use `CreditCard.current_balance` for card debt

Nothing maintains it, and maintaining it would need a link between payments and
cards that doesn't exist.

### A `transfer` movement type for moves between own accounts

`MovementType.TRANSFER` exists, but no row uses it, amounts are unsigned, and
`signed_amount` always subtracts it, so incoming transfers would need a second
type. It's a larger change than net worth needs, and the manual `ignored` decision
stands for now.

### Loan balances from an amortization schedule

Loans indexed by TR or IPCA drift from any formula, so the lender's statement is
the real balance.

## Implementation plan

1. **Input fixes** (section 2). Code and data only, no migration.
2. **Read model, investments only** (section 8): `GET /net_worth`, `/history` and
   `/bridge`. No new tables, as in investments v1.
3. **Cash and debts, together:** widen the scope to every account, add cards and
   installments, and replace `deposits` with `saved`. This needs a typed closing on
   each cash account, so the frontend's closing form must list them first.
4. **Items:** both tables, `accounts.liquidity` and liquid net worth. Register the
   models in `app/db/model_registration.py`, and add items to `data_transfer` so
   backups include them.
5. **Evolution** (below), one idea at a time.

Following the project's documentation-first pattern, `docs/domains/net-worth.md`
comes before step 2.

## Evolution

| Idea | Needs |
|---|---|
| Month-end close: `GET /net_worth/close/{month}` lists missing closings, missing invoices and installments to link | Nothing new |
| Health ratios: emergency runway, debt to assets, income already committed | Nothing new |
| Installment curve: amount due per month and the debt-free date | Nothing new |
| Milestones and projection, with financial independence at 25× yearly expenses | A `net_worth_goals` table |
| USD and inflation-adjusted views, and accounts in other currencies | A `market_rates` table, filled on demand from BCB PTAX and SGS because the app has no scheduler |
| Vehicle values | Monthly FIPE prices saved with source `market_table` |
| IRPF worksheet: December 31 positions at cost, which is why `start_value` is kept apart from market value | Checking the current Receita manual first: the sources found cover older tax years and disagree on financed assets |
| FGC exposure: covered balances per institution against the limit | A covered flag on accounts, summed by `broker_id` |
| Loan payoff projection (SAC, Price) | Loan terms in their own table, one row per item |
| Warren's letter: a monthly letter to the user, written from the bridge | `talk_to_warren`, which is still a stub |

If history slows down, cache month-end results per user and invalidate them on
writes. If manual marking becomes a burden, revisit a real transfer concept.

## Related documents

- [ADR 010: Flat Tags and Tag Groups](010-flat-tags-and-tag-groups.md)
- [ADR 011: Invoice imports, source dates, and competência](011-invoice-import-and-competence.md)
- [Investments v1 plan](../plans/investments-v1.md)
- [Balance points domain](../domains/balance-points.md)
- `docs/offdeck-ui-refactor-plan.md` in the `financial-app` repository
- [Lunch Money: Net Worth Tracker](https://support.lunchmoney.app/home/net-worth)
- [Monarch: Net Worth](https://monarchmoney.com/features/net-worth)
- [Monarch: Connect or Manually Add Accounts](https://help.monarch.com/hc/en-us/articles/360048393392-Connect-or-Manually-Add-Accounts)
- [Kubera: Portfolio Share %](https://help.kubera.com/article/108-asset-ownership)
- [Firefly III: Liabilities](https://docs.firefly-iii.org/how-to/firefly-iii/finances/liabilities/)
