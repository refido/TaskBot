# Database customer source test mode

The mode is available on `feature/database-customer-source`, based on the DB2–DB6 merge `cab8fbe` on `forge`. It runs the normal TaskBot workflow with either the configured customer list or the eligible database queue. [Example configuration](../../.env.example) · [Database plan](../plans/2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback)

## Configuration

- Set `USE_DATABASE_CUSTOMERS=TRUE`, `True`, or `1` to use the database queue. Set `FALSE`, `False`, or `0` to use the configured `NIK` or `NIK_n` list. An unset or blank flag uses the manual list. An invalid value causes a configuration error.
- For database mode, keep the normal operator credentials, operator IDs, names and `DB_*` writer settings. Set `DB_PREVIEW_USER` to a separate PostgreSQL login with CONNECT on the database, USAGE on `public`, and SELECT on both operator tables. Supply that login's password through a PostgreSQL passfile, such as one configured with `PGPASSFILE`. Selection reads from the same host, port and database as delivery.
- The test mode uses the existing Lowokwaru rules for `OPERATOR_1` and `OPERATOR_2`. It matches custom operator IDs through their configured table targets. Set `DB_PREVIEW_FIRST_PROCESSING_DAY=TRUE` for the first processing day of the WIB month. Leave it unset or false for ordinary days.

Database mode opens the existing quota journal and checks its recovery status before it selects the queue. An unresolved sale blocks the run. A run that recovers a previous delivery ends before opening the browser, so the next invocation can select from the updated state. For a nonempty queue the existing writer prepares its durable receipt path before opening the browser. An empty queue ends the run before browser startup. A selection or configuration failure ends the account run. [Account startup](../../src/business_workflow/operator_run/account_runner.py) · [Queue selection and receipts](../../src/database/quota_delivery/report_syncer.py)

The queue includes every eligible inside-area customer in preview order. The normal stock and transaction stop rules govern processing.

## DB2 and DB6

DB2 acceptance uses the operator's read-only opening and closing comparison with `--compare-day`. DB6 uses `--compare-manual` to review the actual prepared list and can use the new mode for an agreed processing pilot. Compare on the same operator and area, then share the aggregate results. The daily rollout requires explicit cutover approval. The test source uses the existing tables and covers inside Lowokwaru. Outside quota enforcement and the three-month anomaly history need their agreed data sources before expanding rollout. [DB2 comparison](2026-11-27-db2-customer-selection-preview.md#compare-one-processing-day) · [DB6 rehearsal](2026-11-27-db6-daily-input-rehearsal.md)

## Verification

Verification used dotenv-free snapshots of `forge` and the feature diff, the local dummy shop and disposable PostgreSQL databases. The baseline and implicit-manual replay both passed all seven golden cases, 56 business-file comparisons, receipt columns and diagnostics. The isolated preview fixture confirmed the existing DB1 and DB2 cases, custom operator mappings to both tables, and the first-processing-day ordering. Evidence is in `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\database-customer-source-71165721`.

The opt-in rehearsal ran the normal entry point with the new flag, a dedicated SELECT-only reader and an empty `NIK_1`. It selected the same six synthetic customers as the manual run, producing eight byte-identical business files, matching operator rows and receipts, five sales and one skip. A same-day restart ignored the configured manual customer and completed with an empty queue. Missing, shared and write-capable reader logins stopped before the shop. A known pending delivery recovered before selection, and an unresolved sale blocked restart. The fixture also verified all requested flag spellings, the default, invalid-value rejection and the per-account settings round trip. See `verify-source-mode.py` and `source-mode.log` in the sibling `database-customer-source-pilot-e42dfb8f` folder.

Focused pytest passed 136 of 136 on both snapshots. Full pytest reproduced 1,444 passes and 55 baseline failures, with matching test IDs, outcomes and causes in `source-pytest-comparison.log`. Ruff format, Ruff check, mypy and Markdown lint passed.
