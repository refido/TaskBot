# November 28 DB2 and DB6 operator comparison

Both inside-Lowokwaru previews on `forge` at `6103146` used the ordinary WIB processing-day rules. Each operator completed the read-only `--compare-manual` and `--compare-day` steps in the [operator guide](../guides/db2-db6-operator-guide.md). Run `20261128_135917_688d` used manual input. Its two operator summaries and database event log show 15 terminal records and 15 row upserts per operator.

| Observation | Operator 1 | Operator 2 |
| --- | ---: | ---: |
| Manual entries / duplicates | 15 / 0 | 15 / 0 |
| Shared with opening top 15 | 11 | 2 |
| Manual-only / preview-only in top 15 comparison | 4 / 4 | 13 / 13 |
| Opening / closing eligible | 1,648 / 1,633 | 1,295 / 1,275 |
| Added / removed | 0 / 15 | 0 / 20 |
| Completed / skipped / failed in the named run | 2 / 13 / 0 | 10 / 5 / 0 |

All manual-only entries were eligible below the compared prefix. Shared entries kept their relative order for both operators. Across opening and closing, all retained customers kept their eligibility reason and relative order.

Operator 1 removals comprised 12 maximum-quota waits, one underage exclusion and two outcomes already recorded today. Operator 2 removals comprised nine maximum-quota waits and eleven outcomes already recorded today. The named run had four Operator 2 maximum-quota skips, ten completions and one cannot-transact skip. The earlier run `20261128_135551_8615` recorded five additional distinct inside-area Operator 2 maximum-quota skips and corresponding operator write events. The comparison spans both runs.

The [writer](../../src/database/operator_quota_store/report_payload_records.py) stores `Unable to perform transaction` for `skipped_cannot_transact`. At the revision used for this run, the preview recognized only `Consumer cannot transact at this base` as a lasting exclusion. The generic same-day rule accounted for the former label on November 28.

## Cannot-transact correction

At `d93b5bb`, the [shared selection query](../../db_query/queries/db2-customer-selection-preview.sql) returned `Consumer cannot transact at this base` as the review reason for either stored description. The modal mapping follow-up below corrects that reason.

A disposable PostgreSQL 18 fixture reproduced the writer description `Unable to perform transaction` becoming eligible the next day. After the fix, both descriptions had a null queue position and the same explicit reason for both operators on the skip day, the next day and the first processing day of the next month. An eligible control remained in each queue. Owner review of the recorded DB6 ordering differences and explicit cutover approval remain open.

### Verification

Evidence for the fix from `6103146` is in `%LOCALAPPDATA%\TaskBot\preview-cannot-transact-6831130b\verification\preview-cannot-transact-6831130b`. The harness used dotenv-free Git snapshots, a local dummy shop and a separate PostgreSQL 18 instance. For the regression probe, run `probe.py <snapshot> <fixture-cluster> baseline` or `fixed` in that isolated harness. The two probe logs show the position and reason for each synthetic case. The `verify-cannot-transact-source.py` fixture also exercised the manual comparison and verified that database-input selection omitted both blocked rows for each operator.

Both the pre-edit and post-edit golden runs passed seven case pairs, 56 business-file comparisons, both operator tables, receipt columns, diagnostics and the repeated recovery drain. The recreated baseline matched the earlier accepted seed, final database and shop ledger in every case. Ruff format, Ruff check and mypy passed.

Database-enabled full pytest on each snapshot recorded 1,444 passes and 55 failures, with zero skips. The same test IDs failed for the same causes. The isolated evidence file `pytest-comparison.log` lists the failures. Markdown lint passed for the plan and this note.

### Modal mapping follow-up

The November 28 Operator 2 report stored the field label `Nama Pelanggan` as the reason for its cannot-transact skip. The screenshot shows customer details above a warning beginning with `NIK teridentifikasi dengan status MENINGGAL`. With those fields present, the [dialog reader](../../src/web_automation/pages/dashboard_precheck_dialogs.py) now reads the status warning. The workflow keeps `skipped_cannot_transact`, records the warning as the reason, and maps the skip to database code 409 and description `Unable to perform transaction`. The distinct `Pelanggan Tidak Dapat Transaksi di Pangkalan Ini` modal retains its own description, `Consumer cannot transact at this base`. Both descriptions exclude the row and now appear separately in the DB2 and DB6 review results.

A synthetic browser fixture with both customer-detail fields reproduced the incorrect reason before the change. A PostgreSQL fixture confirmed the separate review reasons and null queue positions for both operators on the skip day, the next day and the first processing day of the next month.
