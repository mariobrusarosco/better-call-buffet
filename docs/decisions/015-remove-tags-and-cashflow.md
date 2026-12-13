# ADR 015: Remove Tags and Cashflow

**Status:** Accepted
**Date:** 2026-12-08
**Supersedes:** ADR 009 - Tag-Based Classification and Aggregation Trees, and
ADR 010 - Flat Tags and Tag Groups

## Context

Classification went through several reworks: user categories (ADR 007), tag
dimensions and aggregation trees (ADR 009), flat tags and tag groups (ADR 010),
then cashflow views with nested groups and any/all matching. Each step left
tag logic in more places: transactions, subscriptions, installment plans, list
filters, the subscription summary, CSV export/import, the AI invoice and
statement prompts, and the cashflow summary and views. The result was too
tangled to refactor safely.

## Decision

Remove tags and cashflow entirely, in the backend and the frontend, and design
classification again later from a clean slate.

Removed from the API:

- `/api/v1/tags` (list, create, update, delete).
- `/api/v1/cashflow` (the period summary) and everything under
  `/api/v1/cashflow/views`.
- `tag_ids` in transaction, subscription and installment plan requests, and
  `tags` / `tag_ids` in their responses.
- The `tag_ids`, `exclude_tag_ids`, `tag_match` and `has_tags` list filters.
- `tag_breakdown` in the subscription summary.
- The `tag_names` CSV column and tag creation during import.
- The `tags` field the AI invoice and statement parsers were asked to fill.

Removed from the database by migration `3ac35745fe1a`: `tags`,
`transaction_tags`, `subscription_tags`, `installment_plan_tags`,
`cashflow_views`, `cashflow_view_groups` and `cashflow_view_group_tags`.
Before dropping them, the migration copies each transaction's tag names into
`legacy_transaction_tags`, so the old tags can be mapped once to categories
and people. That mapping was later removed and migration `ff9fd6d6a223`
drops the table, with the saved tag names in it.

## Alternatives

- **Refactor tags in place:** rejected, the code was too tangled to change
  safely.
- **Remove the code but keep the tables:** rejected, unused tables with stale
  data invite half-revivals. A new design gets its own schema.

## Consequences

- Running the migration deletes all tag and cashflow view data, except each
  transaction's tag names, which stay in `legacy_transaction_tags`.
  Subscription and installment plan tags are not kept. The downgrade recreates
  the tables and puts the saved tag names back, without icons, colours or
  order; cashflow views and subscription and installment plan tags come back
  empty. Back up those tables first if that data might be needed.
- Clients that still send `tag_ids` or the removed filters are not rejected:
  request bodies ignore unknown fields and FastAPI ignores unknown query
  parameters.
- CSV files exported before this change still import: `tag_names` is logged as
  an unknown column and ignored.
- The frontend no longer has the Tags settings card, the tag fields and
  filters, the Cashflow pages, the dashboard cashflow tiles and chart, or the
  account "Period summary".

## Related Documents

- `docs/decisions/009-tag-based-classification-and-aggregation.md`
- `docs/decisions/010-flat-tags-and-tag-groups.md`
- `docs/domains/tags-and-aggregations.md`, `docs/domains/tag-groups.md` and
  `docs/plans/cashflow-analytics.md` (kept for history)
