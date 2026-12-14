# ADR 016: Suggesting Categories on Import

**Status:** Accepted (rewritten 2026-12-14: the AI decides, with the user's
history; types removed. Same day: hand-written rules removed)
**Date:** 2026-12-11

## Context

Imported invoice and statement rows arrive with a bank text ("Paypal *Uber",
"Ifd*Burger King", "Amazon - Parcela 8/10") and no category. Categories are the
user's own (ADR 015 removed tags; `feat/spending` added categories, groups and
people). We want to suggest and fill categories, but the user must still
accept them.

Bank texts are noisy, and many say nothing about what was bought: "Amazon -
Parcela 8/10" is only clear next to "Amazon - Parcela 7/10", which the user
already saved as Electronics. What decides a row is mostly the user's own
history, not a general list.

The first version read every row as one of a fixed list of types and mapped
types to categories, with the AI last, for rows no rule decided, and blind to
the user's history. It missed exactly the rows that need history, and every
rule in front of the AI made answers worse, not better.

## Decision

1. **The AI decides every row, in one call per import, with the user's
   history.** Each row is sent as JSON (direction, amount, the bank's text as
   printed, the invoice's row kind) together with the user's most similar
   saved transactions: their text, amount, month, and the category and vendor
   the user saved them with, or that they left them without one or ignored
   them. The AI also gets the user's categories (with group and kind),
   vendors (with their usual categories) and cards (name, brand, bank; never
   numbers). For each row it answers the vendor (who was paid or paid,
   person or company alike), the category (one of the user's, or a new one
   with a group), its confidence and a reason naming the saved row it
   followed. A saved row of the same payee is the strongest evidence.

2. **Similar rows by embedding (pgvector).** Every saved transaction's text is
   embedded (`CLASSIFICATION_EMBEDDING_MODEL`, default
   `text-embedding-3-small`) and kept in `transaction_embeddings`. Before a
   search, transactions with no embedding of their current text are embedded,
   so rows saved by any path, or edited, are found. The search is exact, over
   one user's rows only. The production database needs the `vector`
   extension; the migration creates it.

3. **Code checks, it doesn't decide.** A category must exist and fit the row's
   direction; a new name is proposed once for every row, and created only when
   the user approves it. High and medium answers are suggested; low ones and
   rows with no answer wait in "Needs you".

4. **The user's own rules win.** A vendor's usual category, set by the user
   ("Always for Uber"), decides its rows: found by a taught alias before the
   AI is asked (those rows aren't sent), or by the vendor the AI names. A
   vendor on autopilot fills its rows without asking, under "Auto-filled".
   An alias is the whole bank text, folded (case, accents and punctuation
   ignored).

5. **Review must accept.** Suggestions are never saved by themselves.

6. **No hand-written rules about rows.** Every row is treated the same,
   whatever its bank, payment method or type: no parsing of bank texts, no
   person-or-company guess, no "not spending" answer. Transfers and
   investments take a category like any row (spending doesn't count them). A
   row the user doesn't want to count, they ignore. These rules were tried
   and removed: each one overrode the user's own history (a Pix to the user's
   trainer, saved before as Personal Trainer, was sent to "Not spending"
   because Pix rows to other people had no category).

7. **Without the AI** (off, failing, or another provider), only the user's
   rules suggest; every other row waits in "Needs you".

8. **A starter set for new accounts**: ready-made groups and categories, only
   for an account with none.

The model is `CLASSIFICATION_AI_MODEL` (default `gpt-5.4-mini`), and
`CLASSIFICATION_REASONING_EFFORT` sets a reasoning model's effort (default
`medium`; empty: the model's default). gpt-5 models take only their default temperature, so the request
retries without one. Each call logs the tokens it used.

Why gpt-5.4-mini: on a replay of 200 saved rows (14 Dec 2026), gpt-5.5 gave
back the saved category for 98% at about $0.69 a run; gpt-5.4-mini for 95% at
about $0.10, in less than half the time. The input (each row with its 8
similar saved rows) is about 60% of the cost; reasoning was under 5%. Mini's
misses are riskier: it followed a different purchase at the same store, gave
a Pix to a person the category of a Pix to someone else, and put 3 real rows
in Not spending. Switch back with `CLASSIFICATION_AI_MODEL=gpt-5.5`.

After the hand-written rules were removed (same 200 rows, gpt-5.4-mini):

| Effort  | Same as saved | Wrong suggestions | Output tokens | Cost  | Time  |
| ------- | ------------- | ----------------- | ------------- | ----- | ----- |
| default | 195 (98%)     | 5                 | 7,982         | $0.10 | 35 s  |
| low     | 197 (98%)     | 3                 | 8,314         | $0.10 | 37 s  |
| medium  | 197 (98%)     | 1                 | 18,717        | $0.15 | 107 s |

Below `medium` it mixes up payees: a Pix to the user's trainer, whose earlier
payment was saved as Personal Trainer, took the category of a Pix to someone
else 3 times out of 3 at the default and 2 out of 4 at `low`; at `medium`, 4
out of 4 were right (gpt-5.5: 3 out of 3).

## Measuring

`scripts/replay_classification.py --ai` replays the user's most recent saved
rows with a category, each hidden from its own similar rows; `--model` and
`--reasoning-effort` compare settings on the same rows. With gpt-5.5, on 151
saved rows the suggested category was the saved one 146 times (97%). One row was left for
the user; the four others went to overlapping categories ("Personal Trainer"
and "personal-trainer", "Hosting" and "Cloud services") or were rows the user
had put in a placeholder category.

## Consequences

- Each import costs one AI call (and an embedding call for new saved rows).
- Accuracy grows with the user's history, without rules to maintain.
- Teaching is once, or for a vendor. Types and their mappings are gone
  (`category_type_mappings` and the shared `row_knowledge` cache dropped).
- Not done here: linking rows to installments, subscriptions, transfers between
  the user's accounts and people (planned as a follow-up in the frontend repo,
  `docs/plans/import-linked-domains-follow-up.md`).
