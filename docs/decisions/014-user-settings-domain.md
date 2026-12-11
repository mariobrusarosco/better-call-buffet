# ADR 014: User Settings Domain

**Status:** Accepted
**Date:** 2026-11-12
**Amends:** ADR 012 - section 8's scope rule ("investments alone or everything"
becomes "a debt counts with the account that pays it")

## Context

Users should decide what their net worth covers. Some count only their
investments, as the spreadsheet's "Net Worth" row did. Others count their bank
accounts too.

Nobody can choose today. ADR 012 section 8 fixes the first release to investment
accounts, and `NetWorthScope` has a single value. The same section explains why a
free mix of accounts is unsafe: counting debts without the cash that pays them
makes net worth jump at every invoice payment.

There is also nowhere to keep a choice like this. `users` holds identity and
login only. The frontend's settings screen keeps its preferences in the browser
(theme, sidebar state, last cashflow view, last transaction destination), and its
"Notifications: Enabled" badge has nothing behind it.

### What the data says

Checked against the local database on 2026-11-12. As in ADR 012, balances are
left out on purpose.

- **Only two account types hold money.** 9 active investment accounts hold 99.1%
  of assets, and 1 cash account holds 0.9%. No savings account holds anything,
  and no account uses the `credit` type.
- **Both credit cards are paid from the cash account.** 12 of the 13 active
  installment plans with future installments are on those cards. The other plan
  has no card.
- **The server runs on UTC,** and 17 `date.today()` calls read that clock.

### How other apps do it

Monarch, PocketSmith, Wiz, Origin and Tamarac let users leave an account out of
net worth, and all of them do it per account. None of the apps checked does it by
account type. Copilot's "hide account" doesn't change net worth at all. No source
checked says whether leaving an account out changes past months.

## Decision drivers

- Leaving assets out must never strand a debt they pay, or net worth jumps for no
  reason (ADR 012 section 8).
- A missing row, or a new account type, means "count it". Defaults fail toward the
  full picture.
- A setting lives on the server only if it changes what a number means or has to
  follow the user across devices.
- Typed columns, not free-form data, like the rest of the schema.

## Decision

### 1. A `user_settings` domain with one row per user

`user_settings` has `user_id` as its primary key (a foreign key to `users`,
`ON DELETE CASCADE`), one column per setting, and `created_at` and `updated_at`.

- **No row means defaults.** The row is created on the first change, so there's no
  backfill and no change to signup. With no row, the service returns an unsaved
  `UserSettings` holding the defaults, so callers never handle a missing row.
- **Defaults live in code,** in the domain's `constants.py`. A default can change
  later and still reach every user who never touched that setting.
- **`user_id` is the primary key,** so one row per user is guaranteed and no other
  id is ever exposed.

### 2. The first setting: account types left out of net worth

`net_worth_excluded_account_types` is an `ARRAY(String)`, like `Broker.colors`,
empty by default.

- **Exclusions, not inclusions.** An empty list means everything counts, and a new
  account type counts until the user says otherwise.
- **Allowed values:** `cash`, `savings`, `investment` and `other`, validated with the
  existing `AccountType` enum. `accounts.type` has no database CHECK either.
- **`credit` isn't a choice of its own.** That type works like debt when rows are
  recorded on it, and the account form labels it "Credit Card", so it follows the
  debt rule in section 3.
- **By type, on purpose.** "What do I call net worth?" is a definition, and a
  definition belongs to the user. "Should this one account count?" is a different
  question, answered per account later (see Evolution).

### 3. A debt counts with the account that pays it

This replaces section 8's "the scope is investments alone or everything".

- **Cards follow their paying account.** A card's debt, and the installments on that
  card, count only when the account in `CreditCard.account_id` counts. That column
  is required, so every card has one.
- **Debts with no known payer follow `cash`,** the likeliest payer: installment plans
  with no card, and accounts of the `credit` type.
- **Items always count** (ADR 012 section 4). They have no account type, and the user
  added each one on purpose.

Section 8's two scopes become two values of one setting. Investments alone means
`cash`, `savings` and `other` left out. Both cards are paid from cash, so the debts
leave with it, and the figure equals the first release's. Everything is the empty
list.

Without this rule, leaving `cash` out while keeping its card debt would make net
worth rise by the whole invoice on the day it's paid, with nothing gained.

### 4. What net worth does with it

- **One filter.** `NetWorthService._holdings` picks accounts by
  `AccountType.INVESTMENT` today. It picks every type the user counts instead, so
  the balance sheet, history and bridge always agree.
- **Past months follow the setting.** History is computed on read (ADR 012), so a
  change applies to every month. A setting is a filter, not an event, and a chart
  that jumped on the day it changed would mislead.
- **Responses still say what they cover.** `scope` gains `everything` (nothing left
  out) and `custom` (any other mix), and `investments` keeps its meaning. A screen
  reads which types are left out from `GET /user_settings`, so no field is added
  and section 8's promise holds: the shape doesn't change.
- **The bridge still adds up.** `deposits` keeps section 8's meaning, money crossing
  the edge of what counts, and appears whenever something is left out. Invoice
  payments never cross that edge, because a card always counts together with the
  account that pays it. `saved` appears when `cash`, `savings` or `other` counts,
  covering those accounts and the cards they pay.

### 5. API and layout

| Endpoint | Returns |
|---|---|
| `GET /user_settings` | The saved settings, or the defaults when there's no row |
| `PATCH /user_settings` | Changes only the fields sent, then returns the result |

- **Layout:** `app/domains/user_settings/` with the usual `models.py`, `schemas.py`,
  `repository.py`, `service.py` and `router.py`, plus `constants.py` for defaults.
- **Schemas:** `UserSettingsResponse` and `UserSettingsUpdate`. The update applies
  `model_dump(exclude_unset=True)`, as vendors and tags do.
- **Naming:** `Settings` and `get_settings` already mean app configuration
  (`app/core/config.py`), so this domain's code always says "user settings".

### 6. What is and isn't a setting

| Candidate | Today | Verdict |
|---|---|---|
| Account types in net worth | Not stored | The first setting |
| Theme | Browser storage | Stays there: it's per device and applies before login |
| Sidebar state, last cashflow view, last transaction destination | Browser storage | Stay there: device memory, not preferences |
| Notifications | A static "Enabled" badge; nothing sends notifications | Not a setting until something does. The badge should go |
| Card date basis | The frontend sends `competence` on every card screen | No: there's nothing left to save |
| Emergency target, FI multiple | ADR 012's Evolution | No: goal data, for `net_worth_goals` |

## Consequences

### Positive

- One rule replaces section 8's two scopes, and the first release's figure stays
  reachable as a setting.
- Leaving assets out can't strand a debt they pay.
- No backfill and no change to signup, and defaults can still change in code.
- Future user-level choices have a typed, tested home.

### Negative

- Changing the setting rewrites past months, and nothing records what a month
  showed before. ADR 012 accepted the same for corrections.
- Leaving `cash` out also leaves out the card debt it pays, so "every asset except
  checking, but every debt" can't be expressed. That's intended: it's the jump
  section 8 rejects.
- Debts with no known payer follow `cash` by assumption.
- Types are coarse. With this data the setting is two switches, and it can't leave
  out a single account.
- With `cash`, `savings` or `other` left out, `saved` no longer equals the cashflow
  screen's `net_cashflow`.
- For now the table holds one setting.

## Rejected alternatives

### Per-account exclusion instead of types

It's what every app checked offers. But it answers "should this account count?",
an exception rather than a definition. It's an addition for later (see
Evolution), not a replacement.

### A two-value `net_worth_scope`

`investments` or `everything` is the simplest option, and just as safe. But it
can't express "investments and savings, but not checking".

### Debts always count

Leaving `cash` out while keeping its card debt brings back the jump section 8
rejects: net worth would rise by the whole invoice on the day it's paid.

### Settings as columns on `users`

`users` is identity and login, and `PUT /users/me` also changes email and account
status.

### Key-value rows or a JSON document

No types and no constraints. The project only stores JSON for raw source
documents (`raw_invoice`, `raw_statement`).

### Creating the row at signup

It ties signup to settings, needs a backfill for existing users, and freezes
today's defaults into every row.

### An inclusion list

A new account type would silently drop out of every user's net worth.

## Implementation plan

1. **Nothing until ADR 012's step 3** (cash and debts). Until then the scope is
   fixed to investments, and a setting that changes nothing is a dead control,
   which the frontend's refactor plan rules out.
2. **With step 3:** one migration creating the table, with no backfill. Register
   the model in `app/db/model_registration.py`. Build the domain and its two
   endpoints, filter `_holdings` by the setting, and add the `scope` values. In the
   frontend, add checkboxes to the Preferences card for the account types the user
   has, and remove the Notifications badge.

Following the project's documentation-first pattern, `docs/domains/user-settings.md`
comes before step 2.

## Evolution

| Idea | Needs |
|---|---|
| Leaving out one account | A column on `accounts`, set through `PATCH /accounts/{id}` and the account settings screen. An account counts only if neither rule leaves it out |
| Timezone | A setting read wherever "today" is decided. After 21:00 in Brazil the UTC server already thinks it's tomorrow, which moves `as_of` and the day an invoice stops being owed |
| Payment source on installment plans | `account_id` on `installment_plans`, like the one subscriptions have. Ends the `cash` assumption for plans |
| Base currency and locale | ADR 012's `market_rates` |
| Custom month start | Only if asked: it changes every cashflow query |

## Related documents

- [ADR 012: Net Worth Domain](012-net-worth-domain.md)
- [Net worth domain](../domains/net-worth.md)
- `src/domains/settings/` in the `financial-app` repository
- [PocketSmith: Exclude accounts on the Net Worth page](https://pocketsmith.com/news/2024-11-21-exclude-accounts-on-the-net-worth-page)
- [Monarch: Hiding an Account](https://help.monarch.com/hc/en-us/articles/4407859794580)
- [Wiz: How to exclude an account from the net worth](https://help.wiz.money/en/articles/4440732-how-to-exclude-an-account-from-the-net-worth)
- [Origin: How to hide an account from my net worth](https://support.useorigin.com/hc/en-us/articles/37109219163149-How-to-hide-an-account-from-my-net-worth)
- [Tamarac: Exclude an account from net worth](https://help.tamaracinc.com/help/content/tamarac_reporting/accounts-groups-households/accounts/exclude_an_account_from_net_worth.htm)
- [Copilot: Hide and close accounts](https://intercom.help/copilotmoney/en/articles/5031610-hide-and-close-accounts)
