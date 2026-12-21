# DB2 customer-selection preview

The operator can preview the proposed queue on the existing PostgreSQL tables. Each row shows its queue position or the reason it needs review. Switching the daily input requires DB6 approval. [Preview command](../../src/database/customer_selection_preview.py) · [Selection SQL](../../db_query/queries/db2-customer-selection-preview.sql) · [Database plan](../plans/2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback)

## Run the preview

Open a local interactive terminal. Use a dedicated PostgreSQL login with `CONNECT` on the target database, `USAGE` on `public`, and `SELECT` on both operator tables. Both tables are needed to flag ownership overlaps. The command checks the role before reading customer rows and uses a read-only, repeatable-read transaction. Supply the login's credentials through PostgreSQL's passfile.

The example uses the local test port. Replace the endpoint, database and login with the values for the operator's preview account.

```powershell
uv run --locked python -m src.database.customer_selection_preview `
  --host 127.0.0.1 --port 55432 --database preview_database --user taskbot_preview `
  --operator 1
```

Use `--operator 2` for the second account. Add `--first-processing-day` on the first day that operator actually processes customers in the WIB month. The command uses the current WIB date and compares it to the wall times stored on the rows. The operator chooses the first processing day since the existing schema has no processing calendar.

For an outside preview, pass `--area outside --confirmed-monthly-sales 9 2 --outside-state open`. The two counts in this example are confirmed inside and outside sales respectively for that operator in the current WIB month. Use `closed` if outside selection has already closed this month. Supply the totals and closure state from confirmed sales history.

The outside queue opens when eligible inside customers are exhausted. It offers only the positions whose projected confirmed sales can stay at or below 50%. The warning appears when the current or projected outside share reaches 30%.

## Compare one processing day

Add `--compare-day` to the preview command before the first transaction. Use a separate terminal for the normal run. After the final database sync, return to the comparison terminal and press Enter. For an outside preview, enter the updated monthly counts and the outside state when prompted. To cover both operators, start one comparison terminal for each.

The preview closes its connection after the opening capture and holds the queue in process memory while you work. At the closing capture it checks that both snapshots fall on the same WIB date. It prints eligible counts, additions, removals grouped by review reason, and whether customers that kept the same eligibility reason stayed in the same relative order. Use the regular preview for local investigation of unexpected changes. Share only the aggregate result.

The disposable PostgreSQL rehearsal captured three eligible customers, committed one confirmed outcome between captures, and then reported two eligible customers in the same relative order. It also verified updated outside totals, rejection after the WIB date changed, and aggregate-only output. Evidence is in `db2-operator-comparison.log` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\database-db4-30d28974`. The actual operator comparison is pending.

## What the preview checks

- New customers come first, then stock retries from earlier days, then registration-limit retries from earlier days. The previous month's maximum-quota cases get their own priority on the first processing day. Remaining ties sort by oldest update and then customer number.
- Same-day stock and registration retries wait until the next day. Current-month maximum-quota cases wait until the next month. A same-day recorded outcome goes to review. Effective quota is zero for rows updated before the current WIB month, including before the stored startup reset. Effective quota above 5 goes to review.
- A customer found in both operators' tables goes to review for both. Three-month anomaly detection needs the monthly history planned in DB3–DB4. DB2 displays that limitation at runtime.
- Results appear only in the interactive terminal. The preview reads each customer's latest stored outcome. Reconcile uncertain shop submissions through the existing quota recovery flow.

## Saved notebook recipes

The historical catalogue describes the full notebook and its maintenance scripts. These locations were checked against the current local notebook on November 27. [SQL catalogue](../plans/2026-11-23-plan-modernization.md#sql-catalogue)

- The Lowokwaru queries are Operator 1 at line 18 and Operator 2 at line 218. The combined list at line 73 includes both operators. The preview is one operator at a time.
- The Operator 1 “BUKAN LOWOKWARU” block at line 124 actually filters inside at line 137. The second Operator 2 “LOWOKWARU” block at line 293 filters outside at line 306. The preview uses the explicit area argument and the six-digit prefix.
- Lines 158 and 325 start area-neutral lists. The remaining queries inspect individual records, dates, status counts, quotas or overlaps. The two main Lowokwaru queries now also exclude `NIK blocked due to suspected fraud` and `Transaction skipped`. The preview takes both to review with the five exclusions listed in the plan. [Operator 1 filters](<../../db_query/basic query.sql#L30>) · [Operator 2 filters](<../../db_query/basic query.sql#L230>)

## Verification

The reference is `forge` at `dd05657`. The DB2 snapshot adds the preview command and SQL and opts the new module into the existing mypy strict checks. The Phase 1 harness ran on dotenv-free snapshots under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\database-db2-b7d4f065`. It verified the local `taskbot_phase1` PostgreSQL instance before using disposable databases.

- Before editing, the reference-to-reference golden master passed seven case pairs, 56 business-file comparisons, both operator tables and diagnostic signatures. The reference-to-DB2 replay passed the same checks and all seven raw comparisons. The receipt comparison matched every case. Recovery changed quota, receipts and pending from `[2, 0, 1]` to `[3, 1, 0]`, with the second drain identical. Commands and output are in `pairs.ps1`, `db2-base-*.log`, `goldens.log`, `compare-receipts.log` and `verify-raw.log`.
- `verify-db2-preview.py` used production-shaped tables with synthetic rows and a newly provisioned SELECT-only login on PostgreSQL 18. It verified all six DB1 orders for both operators, ties, unique positions, reset before and after, a same-day outcome and the following six WIB dates. It also checked outside headroom, warning and monthly closure, the quota boundary, overlap review, the terminal entry point, output redirection refusal and rejection of both a privileged login and a login with a column-level write grant. See `db2-preview.log`.
- Workspace Ruff format, Ruff check and mypy passed. Existing tests ran under the temporary pytest exception. The focused selection was `test_db1_customer_queue_example.py`, `test_quota_receipts_postgres.py` and `test_database_setup_lifecycle.py`. It produced 32 passes and the same 9 failures before and after. The full suite produced 1,444 passes and the same 55 failures, with no changed test IDs, failure causes or skips. `db2-pytest-comparison.log` and the four JUnit reports identify the failures and compare their messages, accounting for temporary paths, process addresses and the order of one assertion's set members.

## Open acceptance items

- The operator-only before-and-after comparison against the actual processing day is pending. Record the WIB date, operator and area, eligible counts before and after, grouped removal reasons, and the relative-order result. Investigate any unexplained queue changes locally. [Comparison instructions](#compare-one-processing-day)
- The owner scheduled the operator comparison for November 28, 2026 WIB. The result gates the DB6 daily-input switch.
- The owner reported that the operational data uses WIB. The separate DB1 clock check and independent replay on a second machine remain open.
- DB3–DB5 cover the test-only schema copy, writer and recovery comparison, and index measurement. DB6 requires a separate approval to change daily input.

## Rollback

Stop using the standalone preview and have the database administrator remove its dedicated login and grants when no longer needed.
