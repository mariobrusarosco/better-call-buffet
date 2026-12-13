# ADR 016: Suggesting Categories on Import

**Status:** Accepted
**Date:** 2026-12-11

## Context

Imported invoice and statement rows arrive with a bank text ("Paypal *Uber",
"Ifd*Burger King", "AmazonMktplc*Loja X") and no category. Categories are the
user's own (ADR 015 removed tags; `feat/spending` added categories, groups and
people). We want to suggest and fill categories, but the user must still
accept them.

Bank texts are noisy: the same business shows up under several texts, prefixes
mean different things (how it was paid, who sold it, a marketplace plus its
seller, a fee about another purchase), and about a fifth of statement rows are
not spending at all (transfers, investments, card bill payments).

## Decision

1. **A fixed list of types, the same for everyone.** Every row is read as one
   type ("ride-hailing", "pharmacy", "card bill payment") from
   `app/domains/classification/taxonomy.py`: families of types, with English
   and Portuguese labels, a version number and an "ambiguous" flag. Users never
   see or edit the list; they say which of their categories each type, or a
   whole family, goes to (`category_type_mappings`). A type's own mapping wins
   over its family's.

2. **Ambiguous types are decided per row.** A marketplace, a general store, a
   refund or money from a person can be anything, so no mapping is allowed to
   decide them. They go to AI judgment, or to the user.

3. **The order of sources.** For each row, the first source with an answer wins:
   the vendor's usual category (set by the user), what the user chose for this
   vendor before, the type mapping, then the AI. The first three replay what
   the user already decided. Every row they leave open goes to the AI whole
   (money in or out, the amount, the bank's text, how it reads): it
   recommends one of the user's categories or proposes a new one, with its own
   confidence. High and medium recommendations are suggested like any other
   source; low ones wait in "Needs you". A proposed category is created only
   when the user approves it in the review, so a fresh account gets useful
   suggestions on its first import. The model is `CLASSIFICATION_AI_MODEL`
   (default `gpt-5.5`). On a real 32-row statement, `gpt-4o-mini` missed most
   recommendations, `gpt-4o` suggested 11 rows and `gpt-5.5` suggested 14, with
   more specific categories. gpt-5 models take only their default temperature,
   so the request retries without one when the model refuses it.

4. **A shared cache of understood bank texts.** How a bank text reads ("PAYPAL
   *UBER" is Uber, ride-hailing, paid with PayPal) is the same for every user,
   so it is cached once, keyed by the cleaned text, with no user id. Rows
   about a person are never cached. The cache is redone when the type list's
   version changes.

5. **Review must accept.** Suggestions are never saved by themselves. Only a
   vendor the user put on autopilot fills its rows without asking, and those
   rows are still shown, under "Auto-filled".

6. **A starter set for new accounts.** An account with no categories can start
   with a ready-made set of groups and categories already mapped to types
   (`starter_set.py`). It is refused once the user has categories, so it never
   guesses at names that already mean something to them.

7. **Mappings are stricter than rows.** A mapping's category must be of the
   same kind as the type's family; "not spending" types take none. A single
   income row may still go to an expense category (a refund lowers that
   category's spending), but every salary may not.

## Consequences

- Classification works for a new account from the first import, before there is
  any history to learn from.
- Teaching happens at the right level: once, for a vendor, or for a type.
- Changing the type list means bumping `TAXONOMY_VERSION` and adding a mapping
  for renamed keys.
- Not done here: linking rows to installments, subscriptions, transfers between
  the user's accounts and people (planned as a follow-up in the frontend repo,
  `docs/plans/import-linked-domains-follow-up.md`).
