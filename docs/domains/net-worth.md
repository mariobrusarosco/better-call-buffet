# Net Worth Domain

**Decision record:** `docs/decisions/012-net-worth-domain.md`

## Purpose

What the user owns minus what they owe, at a date and month by month.

**Current scope: investment accounts only.** Cash and debts join together in a later
release (ADR 012, section 8), because counting debts without cash would make net
worth jump at every invoice payment. Every response carries `scope`, so a screen can
say what the figure covers instead of calling it the user's whole net worth.

## Data model

None yet. The domain is a read model over `Account`, `BalancePoint` and
`Transaction`. It reuses the investments repository and its pure functions
(`balance_at_end_of`, `growth_by_month`), so a balance here always agrees with
`GET /investments`.

Nothing is stored. Correcting a transaction or backfilling a closing corrects past
months.

## API (`/api/v1/net_worth`)

| Method | Path | Notes |
|---|---|---|
| GET | `/net_worth` | Balance sheet at the end of `as_of`, which defaults to today |
| GET | `/net_worth/history` | Month-end series. `date_from` and `date_to` are required |
| GET | `/net_worth/bridge` | What changed between two dates. `date_from` and `date_to` are required |

Amounts are decimal strings. Dates are `YYYY-MM-DD`.

### `GET /net_worth?as_of=2026-10-31`

```json
{
  "as_of": "2026-10-31",
  "scope": "investments",
  "currency": "BRL",
  "net_worth": "1650.00",
  "assets": {
    "total": "1650.00",
    "groups": [
      {
        "key": "investments",
        "total": "1650.00",
        "lines": [
          {
            "id": "…",
            "name": "Renda Fixa",
            "currency": "BRL",
            "amount": "1100.00",
            "last_observed_on": "2026-10-31",
            "is_stale": false
          },
          {
            "id": "…",
            "name": "Previdência",
            "currency": "BRL",
            "amount": "550.00",
            "last_observed_on": "2026-09-20",
            "is_stale": true
          }
        ]
      }
    ]
  },
  "liabilities": { "total": "0.00", "groups": [] },
  "other_currencies": []
}
```

### `GET /net_worth/history?date_from=2026-01-01&date_to=2026-02-28`

```json
{
  "data": [
    {
      "month": "2026-01",
      "date": "2026-01-31",
      "assets": "1100.00",
      "liabilities": "0.00",
      "net_worth": "1100.00"
    },
    {
      "month": "2026-02",
      "date": "2026-02-28",
      "assets": "1150.00",
      "liabilities": "0.00",
      "net_worth": "1150.00"
    }
  ],
  "meta": { "total": 2, "scope": "investments", "currency": "BRL" }
}
```

### `GET /net_worth/bridge?date_from=2026-01-01&date_to=2026-01-31`

```json
{
  "date_from": "2026-01-01",
  "date_to": "2026-01-31",
  "scope": "investments",
  "currency": "BRL",
  "started_with": "1000.00",
  "ended_with": "1350.00",
  "change": "350.00",
  "lines": [
    { "key": "deposits", "amount": "300.00" },
    { "key": "market_growth", "amount": "50.00" },
    { "key": "opening_balances", "amount": "0.00" },
    { "key": "unexplained", "amount": "0.00" }
  ]
}
```

`started_with` plus every line always equals `ended_with`. Each line is positive when
it raises net worth. Render them generically: later releases add lines such as
`saved` and `revaluation`.

| Line | Meaning |
|---|---|
| `deposits` | What went into investment accounts minus what came out, ignored rows included |
| `market_growth` | Each closing in the range, minus the previous one and the movements between them |
| `opening_balances` | Accounts opened inside the range: money that entered tracking, not a gain |
| `unexplained` | Whatever the other lines don't cover. Zero unless an account has rows dated before its opening |

## Rules

- **Which accounts count:** every investment account that isn't deleted, active or
  not, so closing an account never rewrites the months it was open.
- **A line's amount:** the latest closing up to that date plus the rows after it, the
  same rule as the account balance.
- **Empty accounts:** an account holding nothing at that date isn't listed.
- **Order:** largest amount first.
- **Freshness:** `last_observed_on` is the day of the latest saved balance up to that
  date. `is_stale` is true when that's older than 35 days (`STALE_AFTER_DAYS`), or
  when there is none.
- **Other currencies:** accounts not in BRL are listed in `other_currencies` and never
  added in. History and the bridge leave them out.
- **History:** one point per month in the range, on the month's last day. The last
  point stops at `date_to`, so a month still running ends there.
- **Today is the limit:** a `date_to` after today is cut at today.

## Errors

| Code | Status | When |
|---|---|---|
| `DATE_IN_FUTURE` | 422 | `as_of` or `date_from` is after today |
| `INVALID_DATE_RANGE` | 422 | `date_from` is after `date_to` |

## What comes next

ADR 012's implementation plan lists the order: cash and debts together, then items
(real estate, vehicles, loans), then the ideas under Evolution.
