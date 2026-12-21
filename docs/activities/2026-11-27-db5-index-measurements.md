# DB5 · Customer-selection index measurements

Keep the baseline index configuration. The largest observed preview improvement was **1.47 ms (3.87%)**. Q24 requires both **50 ms** and **30%**, with writes and monthly reset each allowed at most **10%** more time. Both candidates also increased the reset median by about 40%. The trial indexes were removed from the disposable databases. [Owner thresholds](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-plan-questions)

## Fixture and method

The executable reference was `0545211`. PostgreSQL 18.4 ran on the local disposable test cluster with `shared_buffers=128MB` and `work_mem=4MB`. Each comparison used clones of one synthetic seed with 10,000 rows per operator. Each operator had 6,500 inside and 3,500 outside Lowokwaru. Each had 6,000 successful rows, 1,500 blank statuses, and 500 each for stock, registration limit, maximum quota, unregistered, and invalid registration. There were 3,449 prior-month rows per operator and 200 customer numbers shared across the tables to exercise overlap review.

- The control and candidate each ran the DB2 SQL for both operators and both areas with a fixed WIB business date. Each case had one warmup and seven timed runs. Timing covered query execution, transfer and fetch. A fresh client and backend measured the peak working set for each case. The outside case returned the review list while eligible inside customers remained. [DB2 query](../../db_query/queries/db2-customer-selection-preview.sql)
- The timed write used the existing state-upsert rules for 100 rows, with 80 updates and 20 inserts across the two operators. The reset timed the existing monthly predicate across both operators and affected 5,172 rows. Each sample rolled back after timing and vacuumed the affected table outside timing. These measurements cover state statements. The DB4 rehearsal covers receipt delivery and commit behavior. [Upsert rules](../../src/database/operator_quota_store/_operator_sql.py#L79) · [Reset](../../src/database/operator_quota_store/operator_store.py#L82) · [DB4 rehearsal](2026-11-27-db4-writer-recovery-rehearsal.md)
- Ordered results matched by digest across all four cases on both layouts, with and without the candidate. Each inside preview returned 6,500 rows with 4,728 eligible. Each outside preview returned 3,500 rows with zero eligible under the inside-exhaustion rule. Write and reset row counts also matched across the respective controls and trials.

## Legacy prefix expression

The trial created one B-tree on `LEFT("NIK"::text, 6)` per legacy operator table. Each occupied 88 KiB.

- Operator 1 median in milliseconds was **36.446 → 36.195** inside and **34.842 → 34.853** outside. Operator 2 was **36.115 → 36.043** inside and **34.862 → 34.546** outside.
- Write median was **38.498 → 39.579 ms** (+2.81%). Reset was **17.173 → 24.439 ms** (+42.31%).
- PostgreSQL kept the sequential scan on the selected operator table. Each captured plan used the opposite operator's primary key as its sole index, with 266 shared buffer hits and zero shared reads in both arms.
- The peak working-set ranges across the four cases were **29.9–31.8 → 29.9–32.0 MiB** for the client and **30.5–30.6 → 30.5–31.3 MiB** for the PostgreSQL backend.

## Normalized operator and prefix

The trial created one 152 KiB B-tree on `(operator_id, LEFT(customer_number::text, 6))`.

- Operator 1 median in milliseconds was **37.535 → 37.499** inside and **36.170 → 36.020** outside. Operator 2 was **38.031 → 36.558** inside and **36.460 → 35.883** outside.
- Write median was **41.627 → 42.270 ms** (+1.55%). Reset was **20.652 → 28.968 ms** (+40.27%).
- PostgreSQL used a bitmap index scan on the trial index with `operator_id` as the index condition. The preview evaluated eligibility for both areas within the selected operator. Shared buffer hits dropped from 488 to 316 in all four captured plans, with zero shared reads. The largest observed fetch median reduction was 1.47 ms.
- The peak working-set ranges were **30.0–32.2 → 30.1–31.8 MiB** for the client and **32.8–33.5 → 31.6–32.3 MiB** for the backend.

## Evidence and replay

The synthetic benchmark ran alone after the reference golden-master and pytest jobs finished. The harness, aggregate fixture distributions, 112 preview timings, 56 mutation timings, 16 JSON `EXPLAIN (ANALYZE, BUFFERS)` plans, planner statistics, sizes and memory counters are under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\database-db5-5280fd53`. See `db5-fixture.json`, `db5-measurements.json` and `db5-summary.log`.

The harness uses the isolated Phase 1 launcher configuration and checks the local cluster and disposable names. To repeat it, put `measure-db5.py` next to the `reference` executable snapshot in a fresh verification folder named `database-db5-<eight hex digits>`. Run `python -I -B measure-db5.py prepare` to build the seed and four clones. Run `python -I -B measure-db5.py measure` to collect one baseline and one trial per layout and confirm removal of the trial indexes. Both trial expression statistics recorded two distinct prefixes with frequencies of 65% and 35%. `ANALYZE` estimated 10,000 rows and 176 pages for each legacy table, and 20,000 rows and 365 pages for the normalized state table.

Both golden-master runs passed seven case pairs, 56 business-file comparisons, both operator tables, diagnostic signatures and the raw comparisons. All receipt columns matched, and a second recovery drain produced the same state. Focused pytest reproduced 41 passes and 9 failures. Full pytest reproduced 1,444 passes and 55 failures. `db5-pytest-comparison.log` and the JUnit reports identify every test and show matching outcomes and failure causes. Ruff format, Ruff check, mypy and Markdown lint passed.

## Open items

The DB2 operator comparison still needs a paired capture from a normal day. DB6 requires explicit approval for any daily-input switch. [Operator comparison](2026-11-27-db2-customer-selection-preview.md#compare-one-processing-day) · [Database phases](../plans/2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback)
