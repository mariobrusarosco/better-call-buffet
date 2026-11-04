# Invoice competência migration

The additive migration introduces invoice competência/file identity and transaction invoice provenance/optional competência. Existing source dates are unchanged. Legacy transactions use their event month when no explicit competência exists. Existing invoices derive their month from a valid due date; invalid legacy raw metadata is left for review. No historical transaction is guessed to belong to an invoice.

Run through Docker: `docker compose exec web alembic upgrade head`. Verify upgrade/downgrade in the separate test database before applying locally. Never delete or relink historical financial rows as part of migration.

Acceptance: old API payloads remain valid; new invoice imports must include source movement types; new card-report requests may select competência; balance timelines still use transaction dates. Confirm reuploading a source does not duplicate active rows.
