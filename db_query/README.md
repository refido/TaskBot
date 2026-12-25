# Database SQL

- `migrations/` holds numbered schema changes, their undo scripts and the API grants script.
- `queries/` holds SQL loaded by TaskBot at runtime, including the DB2 queue classifier.
- `examples/` holds runnable examples using fictional customers.
- `maintenance/` holds reviewed scripts for manual database maintenance. `deduplicate.sql` is data-changing and commits deletions.

Keep files containing customer data out of Git, including saved lookups, exports and backups. Every file under `db_query/`, and every `*.sql` file elsewhere, is ignored by default. To track a new reviewed file, add its exact path to the allow-list in `.gitignore`. Verify that the file contains no customer data before staging it.

## Tracked files

Every tracked file holds schema, rules or placeholders only: no customer numbers, names, passwords or real hosts. Runtime values are bound parameters or `<placeholders>`.

| File | What it does |
| --- | --- |
| [`examples/db1-customer-queue-example.sql`](examples/db1-customer-queue-example.sql) | Read-only paper example of the DB1 queue order for one operator, using fictional labels A–F and dates. |
| [`maintenance/.gitattributes`](maintenance/.gitattributes) | Keeps `deduplicate.sql` byte-for-byte (no line-ending conversion). |
| [`maintenance/activate-recovery.sql`](maintenance/activate-recovery.sql) | Owner-run psql preflight and explicit [activation after backup](../docs/guides/recovery-activation.md). |
| [`maintenance/deduplicate.sql`](maintenance/deduplicate.sql) | Manual pgAdmin script: checks types, keys and duplicates in `OPERATOR_1`/`OPERATOR_2`, previews keep/delete decisions, then deletes older duplicates in one verified transaction that **commits**. |
| [`migrations/003-customer-selection-copy.sql`](migrations/003-customer-selection-copy.sql) | Creates the DB3 shadow schema and copy; refuses to run outside the disposable local rehearsal cluster (loopback, `taskbot_quota_test_db3_*`). |
| [`migrations/003-customer-selection-copy.undo.sql`](migrations/003-customer-selection-copy.undo.sql) | Removes DB3 from the same rehearsal cluster and keeps unrelated objects. |
| [`migrations/004-taskbot-app.sql`](migrations/004-taskbot-app.sql) | Creates the operator API schema `taskbot_app`: settings (placeholder shop URL), operator registry, encrypted credentials, batches and runs. |
| [`migrations/004-taskbot-app-grants.sql`](migrations/004-taskbot-app-grants.sql) | Defines `taskbot_app.grant_access(api_role, writer_role)` for the API and writer logins; the login password goes in the PostgreSQL passfile. |
| [`migrations/004-taskbot-app.undo.sql`](migrations/004-taskbot-app.undo.sql) | Drops `taskbot_app` and everything in it; leaves `OPERATOR_n` and quota receipts alone. |
| [`migrations/005-run-area.sql`](migrations/005-run-area.sql) | Adds the run `area` (inside/outside) and `outside_sales` columns to an installed 004 schema. |
| [`migrations/005-run-area.undo.sql`](migrations/005-run-area.undo.sql) | Removes those columns; aborts while an outside run is queued or running. |
| [`migrations/006-deduplication.sql`](migrations/006-deduplication.sql) | Adds the API deduplication plan, job and archive tables with cancel, purge, restore and grant functions. |
| [`migrations/006-deduplication.undo.sql`](migrations/006-deduplication.undo.sql) | Removes the deduplication tables; refuses while the archive holds rows. |
| [`migrations/007-rekap-settlement.sql`](migrations/007-rekap-settlement.sql) | Adds the Rekap settlement fence (`rekap_hold`, held batch items) used with `TASKBOT_REKAP_SETTLEMENT=1`, plus its grant function. |
| [`migrations/007-rekap-settlement.undo.sql`](migrations/007-rekap-settlement.undo.sql) | Removes the fence; refuses while any hold or held item exists. |
| [`migrations/008-recovery-actions.sql`](migrations/008-recovery-actions.sql) | Adds the recovery queue and separate API and worker grants. |
| [`migrations/008-recovery-actions.undo.sql`](migrations/008-recovery-actions.undo.sql) | Removes the queue and its history. Requires separate approval. |
| [`migrations/009-recovery-correction.sql`](migrations/009-recovery-correction.sql) | Adds the manual correction audit (`recovery_correction`), the `cancelled` job status, the cancel function and `grant_correction_access(api_role, writer_role)`. Used with `TASKBOT_REKAP_MANUAL_CORRECTION=1`. |
| [`migrations/009-recovery-correction.undo.sql`](migrations/009-recovery-correction.undo.sql) | Refuses queued corrections and marks running ones `check_required`, then removes the audit and its functions; cancelled jobs become refused. Stop API and worker and archive the audit first. Requires separate approval. |
| [`migrations/010-customer-month-history.sql`](migrations/010-customer-month-history.sql) | Adds the monthly customer history and the owner's returns for the three-month rule, and `public.taskbot_grant_month_history(preview_role, api_role, writer_role)`. Installing it starts the recording. The tables hold customer numbers. |
| [`migrations/010-customer-month-history.undo.sql`](migrations/010-customer-month-history.undo.sql) | Removes them; refuses while a month is stored. Stopping the rule keeps the history. |
| [`migrations/011-maintenance-jobs.sql`](migrations/011-maintenance-jobs.sql) | Adds the shared queue for maintenance requests (`maintenance_job`) and `grant_maintenance_access(api_role, writer_role)`. Used with `TASKBOT_API_DB_MAINTENANCE=1`. |
| [`migrations/011-maintenance-jobs.undo.sql`](migrations/011-maintenance-jobs.undo.sql) | Removes the queue and its history; refuses while a job is marked running. |
| [`migrations/012-owner-action.sql`](migrations/012-owner-action.sql) | Adds the audit of the owner's confirmations (`owner_action_attempt`), which also holds the lock after five wrong passphrases, and `grant_owner_action_access(api_role)`. Used with `TASKBOT_OWNER_ACTION_VERIFIER`. |
| [`migrations/012-owner-action.undo.sql`](migrations/012-owner-action.undo.sql) | Removes the audit, and with it a running lock. |
| [`migrations/013-wait-times.sql`](migrations/013-wait-times.sql) | Adds the four configurable waits to the settings row, each with today's value and its allowed range. No grant follows. |
| [`migrations/013-wait-times.undo.sql`](migrations/013-wait-times.undo.sql) | Removes them. Runs then keep the default waits; the other settings and the history stay. |
| [`queries/customer-anomalies.sql`](queries/customer-anomalies.sql) | Read-only rule loaded at runtime (`src/database/customer_anomalies.py`): three consecutive complete WIB months at the limit without a confirmed sale. |
| [`queries/db2-customer-selection-preview.sql`](queries/db2-customer-selection-preview.sql) | Read-only DB2 classifier loaded at runtime (`src/database/customer_selection_preview.py`): ranks one operator's customers for an area and day and labels why each is eligible or waiting. |

Do not run every file in order. Back up first, stop the API, worker and CLI, and run each script as the owner of `taskbot_app` (`010`: as the owner of `OPERATOR_1`):

- **Required for the API:** `004-taskbot-app.sql`, then `004-taskbot-app-grants.sql` and `grant_access`. [One-time setup](../docs/guides/operator-api-guide.md#one-time-setup)
- **Optional:** `005` only to upgrade a 004 installed before run areas ([upgrade](../docs/guides/operator-api-guide.md#upgrade-an-existing-database)); `006` for deduplication ([install](../docs/guides/operator-api-guide.md#install-the-job-tables-and-restore-an-archived-row)); `007` for Rekap settlement with `TASKBOT_REKAP_SETTLEMENT=1`; `008` for recovery actions; `009` after `008` for the manual correction with `TASKBOT_REKAP_MANUAL_CORRECTION=1` ([guide](../docs/guides/how-to-correct-an-unverified-sale.md#before-you-start)); `010` for the three-month rule, independent of 004 to 009 ([guide](../docs/guides/three-month-rule.md)); `011` after `004` and `010` for database maintenance with `TASKBOT_API_DB_MAINTENANCE=1` ([guide](../docs/guides/operator-api-guide.md#turn-on-database-maintenance)); `012` after `011` for the owner's confirmation with `TASKBOT_OWNER_ACTION_VERIFIER` ([guide](../docs/guides/operator-api-guide.md#turn-on-the-owner-confirmation)); `013` after `004`, independent of 005 to 012, to change the wait times from the API or the GUI ([guide](../docs/guides/operator-api-guide.md#wait-times)).
- **Not for installation:** `003` builds a disposable rehearsal copy and refuses on any other database. `*.undo.sql` files only revert their migration.
- `maintenance/deduplicate.sql` deletes rows and commits; run it by hand only after a backup and review.
- **The migrations, their undo files and `maintenance/deduplicate.sql` need no superuser**, as [rehearsed on a test server](../docs/activities/2026-12-25-maintenance-least-privilege.md#the-tasks-and-their-smallest-rights). This approves no new login or grant.

## Is a query safe to publish?

| Safe to track | Keep out of Git |
| --- | --- |
| Schema, migrations and undo scripts | Saved lookups with real customer numbers, names or quotas |
| Parameterized queries (`%(name)s`) and status or blocker labels | Query results, CSV/Excel exports, dumps and backups |
| Examples with fictional labels | Connection strings, passwords, real hosts or database names |

A blocker or status label (for example `Consumer not registered`) is business vocabulary that the source code already contains, so it is safe. A literal customer number is not, even inside a comment.
