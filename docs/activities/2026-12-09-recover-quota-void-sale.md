# Void one wrongly confirmed sale: `recover_quota <operator> void-sale` (2026-12-09)

Pilot 3 found one sale that TaskBot recorded as `completed` but the shop never
made ([F694](2026-12-09-rekap-shadow-pilot-3.md#f694--verified--one-confirmed-sale-is-missing-from-the-shops-stock)).
The owner confirmed it in Rekap Penjualan and chose to add a recovery verb
that the owner runs by hand (option a, 2026-12-09). Agents never run it against
the real database.

- **Branch:** `refido/recover-quota-void-sale`, from `forge` at `4974a62`.
- **Code:** [`sale_void.py`](../../src/database/quota_delivery/sale_void.py),
  with the `sales` and `void-sale` subcommands in
  [`recover_quota.py`](../../src/database/quota_delivery/recover_quota.py).
- **Owner procedure:** [Void a sale the shop never made](../guides/how-to-use-taskbot.md#void-a-sale-the-shop-never-made).
- **Schema change on the owner's database:** the first void creates
  `public.taskbot_quota_voids`. Nothing else in the schema changes.

## What one confirmed sale writes

Read from the code at `4974a62` (F699–F701).

1. **Journal (local SQLite, per operator).** `begin` inserts a checkpoint
   (`ready=0`), `confirm` marks it `ready=2`, and `stage` stores the full
   terminal row (`ready=1`). After PostgreSQL commits the delivery,
   `_deliver_row` deletes the event. A delivered sale leaves nothing in the
   journal.
2. **Receipt.** `upsert_report_payload` inserts
   `public.taskbot_quota_receipts(event_id, operator_table, nik, event_time,
   status)`. `event_time` is the report row's `finished_at`, the same value
   as in `items.csv`. A replay of the same event finds the receipt and
   changes nothing.
3. **Operator row `public."OPERATOR_n"`**, in the same transaction. The upsert
   uses `distinct_sale`:

   | Column | Effect of one sale |
   | --- | --- |
   | `KUOTA` | +1 in the same month; 1 when the row was last updated in an earlier month |
   | `MAX_KUOTA` | `GREATEST(old MAX_KUOTA, new KUOTA)` |
   | `LAST_TRANSACTION_TIME` | `GREATEST(old LAST, sale time)` |
   | `PREVIOUS_TRANSACTION_TIME` | The old `LAST` when the sale is the newest; other cases keep the two latest sale times |
   | `STATUS_CODE`, `STATUS_CODE_DESCRIPTION`, `PROBLEM`, `CONFLICT` | `200`, `Transaction successful`, `''`, false, when the sale is the newest outcome |
   | `OPERATOR`, `NAMA_KONSUMER`, `JENIS_PENGGUNA` | The sale's values when newer, keeping old non-empty values |
   | `UPDATED_TIME` | `GREATEST(old, sale time)` |
   | `CREATED_TIME` | The sale time, only when the sale creates the row |

   A sale delivered after the month it belongs to also sets `KUOTA` to 0 when
   the row was last updated before this month.
4. **`taskbot_db3`.** Only `NormalizedOperatorDatabaseManager` writes
   `operator_customer_state`, `customer`, `customer_assignment` and
   `customer_month`. It refuses any database that is not
   `taskbot_quota_test_db3_*` on the local test cluster, and migration 003
   has the same guard. Nothing outside the tests constructs it. The real
   database has no `taskbot_db3`.
5. **Reports and logs.** `items.csv`, `items.jsonl` and the run logs record
   the sale. The void leaves them as history and writes no file.
6. **`taskbot_app`.** Migration 004 states that it does not change the
   operator tables or the receipts. The sale writes nothing there.

## Design

- **Identification.** The owner knows the run, the operator, the row and the
  customer number, not the event ID. `sales <customer_number>` lists that
  customer's receipts on the operator's table, oldest first:
  `<event_id> | Sale time: … | Status: … | Voided: no|<time>`. The sale time
  is the same moment as `finished_at` in `items.csv`. `void-sale <event_id>`
  then takes the exact ID.
- **Idempotency (Q1, approved by the coordinator).** A new
  `public.taskbot_quota_voids` row, keyed by the receipt's event ID, holds the
  operator table, the customer number, the void time and, before and after,
  only the columns a void can change plus `UPDATED_TIME` (no name, user type
  or operator label; review fix-up). The receipt is untouched, so a replayed delivery is still a no-op.
  A second void finds the void row and refuses with exit 8.
- **Refusal rule (Q2).** The void refuses, and changes nothing, unless:
  - the receipt exists, on this operator's table, and is a sale;
  - the sale is not voided yet;
  - the customer row exists and `KUOTA` is above 0;
  - no other unvoided sale receipt of that customer is at or after the sale;
  - `LAST_TRANSACTION_TIME` equals the sale time;
  - `UPDATED_TIME` is not before the sale, and `PREVIOUS_TRANSACTION_TIME`
    is empty or before it.

  A later non-sale outcome is allowed. Its status and `UPDATED_TIME` are true
  and stay.
- **PREVIOUS (Q3).** `LAST` goes back to the old `PREVIOUS`. The new
  `PREVIOUS` is the newest other unvoided sale receipt before that time, or
  empty.
- **MAX_KUOTA (Q4).** Unchanged when it is above `KUOTA`. Otherwise it becomes
  `KUOTA - 1`. The row cannot tell whether an earlier month reached the same
  high (F700).
- **Status (Q5).** `0` / `Sale voided` only when the sale is still the row's
  latest outcome (`UPDATED_TIME` equals the sale time). `UPDATED_TIME`,
  `PROBLEM`, `CONFLICT`, the name, the type, `OPERATOR` and `CREATED_TIME`
  stay.
- **Show and confirm.** The command reads and plans in a read-only
  transaction. It prints every column as `before -> after` or `(unchanged)`,
  with the customer number masked, and asks
  `Void this sale and write these changes? [y/N]`. Only `y` or `yes` on an
  interactive terminal writes. The write transaction creates the voids table
  if needed, locks the customer row, plans again and refuses with
  `changed after the preview` if anything differs. Then it inserts the void
  row and updates the changed columns. A failure at any point rolls back
  everything.
- **Locks.** The command holds the operator's journal lease, like `list`, so
  it cannot run while TaskBot runs that operator. Its database connection uses
  the recovery lookup limits: a 3-second connect timeout and a 3-second
  statement timeout.
- **Exit codes.** 0 done, 5 journal locked, 7 declined or not interactive,
  8 refused.

Q2 to Q5 are business rules. The coordinator took them to the owner, who
approved all four as recommended on 2026-12-09. For Q4 the owner first chose
to leave `MAX_KUOTA` unchanged, then went back to the recommended rule to
allow for voids. That interim rule was built and tested (commit `206fc08`)
and then reverted. The rules live in
[`reversed_row`](../../src/database/quota_delivery/sale_void.py) and `_plan`.

## Verification

**Environment.** Every run used `PYTHON_DOTENV_DISABLED=1`, a scratch
`LOCALAPPDATA` and `--basetemp`, and
`PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`. The
PostgreSQL tests ran on the disposable database `taskbot_quota_test_9f694a01`
on `127.0.0.1:55432`. The coordinator granted the slot for each run, and the
database was dropped after each run. Before it writes, the fixture checks
`cluster_name = taskbot_phase1`, the database name, `127.0.0.1` and `55432`.
The create and drop helper checks the same values. Every customer number is
synthetic.

- **Test files.**
  - [`tests/unit/test_sale_void.py`](../../tests/unit/test_sale_void.py) has
    11 cases that need no database.
  - [`tests/contract/test_quota_void_sale_postgres.py`](../../tests/contract/test_quota_void_sale_postgres.py)
    has 31 cases. They opt in with `TASKBOT_QUOTA_TEST_DB`, create sales
    through the real delivery path (`sync_report_payloads` with a delivery
    ID) and run the command through `recover_quota.main`.
- **Red.** The two files were copied into a scratch worktree at `4974a62` and
  run with `uv run --locked python -m pytest tests/unit/test_sale_void.py
  tests/contract/test_quota_void_sale_postgres.py`. Result: `2 errors during
  collection`, `ImportError: cannot import name 'sale_void'`. The tests were
  written after the first draft of the module, so this red run is against the
  base commit, not a run before the code existed.
- **Green.** With `TASKBOT_QUOTA_TEST_DB=taskbot_quota_test_9f694a01`, the
  contract file gave `28 passed`, and contract plus unit gave `38 passed`.
  Without the database, the unit file gave `10 passed` and the contract file
  was skipped.

| Behavior | Test |
| --- | --- |
| Exact before/after of all 13 columns, the receipt kept, the void row with only the quota columns, the printed preview with the masked number and no full number | `test_void_reverses_the_latest_sale_exactly` |
| A second void refuses with exit 8; a replayed delivery of the voided event changes nothing; no second prompt | `test_second_void_and_replayed_delivery_change_nothing` |
| `sales` lists receipts oldest first with the same time as `finished_at`, marks voids and ignores other customers and operators | `test_sales_lists_receipts_with_void_marker` |
| Voiding the latest sale and then the earlier one; a sale that created the row leaves it at 0 | `test_voids_can_walk_back_from_the_latest_sale`, `test_first_sale_void_keeps_the_row_at_zero` |
| A higher `MAX_KUOTA` and a later non-sale status stay | `test_higher_max_and_later_status_stay` |
| Refusals: unknown event, non-canonical ID, wrong operator, not a sale, not the latest, same-time sale, `LAST` differs, `KUOTA` 0, missing row, `UPDATED_TIME` before the sale, `PREVIOUS` not before the sale. Each gives exit 8, no prompt, leaves both operator rows, the receipts and the voids unchanged, and creates no voids table | `test_refusals_change_nothing[…]` |
| A declined prompt (`""`, `n`, `yep`, EOF, Ctrl+C, no terminal) gives exit 7, changes nothing and creates no voids table | `test_declined_confirmation_changes_nothing[…]` |
| The write waits for the customer row lock: a change committed while it waits is seen and refused; a lock held past the 3-second timeout ends the void with nothing written | `test_void_waits_for_the_row_lock_and_sees_the_committed_change`, `test_void_blocked_by_a_row_lock_times_out_and_changes_nothing` |
| A failure before or after the row update inside the write transaction rolls back everything | `test_failure_inside_the_write_rolls_back_everything[…]` |
| A sale delivered or a row edited between the preview and the write is refused | `test_change_after_preview_is_refused`, `test_preview_mismatch_under_lock_is_refused` |
| A held journal lease gives exit 5 and changes nothing | `test_void_holds_the_operator_journal_lease` |
| Every connection goes to the configured test database | `test_void_connects_only_to_the_configured_test_database` |

**Mutations.** Each was applied to `sale_void.py`, run against both files with
the database, and then reverted with `git checkout`. Every one was killed.

| Mutation | Killed by |
| --- | --- |
| M1 `KUOTA` not decremented | 5 tests, including the exact-row test |
| M2 `MAX_KUOTA` never changed | 4 tests, including the exact-row test |
| M10 `MAX_KUOTA` always one less | `test_higher_max_and_later_status_stay` and the unit higher-high test |
| M3 no already-voided check | idempotency test (the latest-sale rule refuses with the wrong message) |
| M4 M3 plus a void insert that never conflicts | idempotency test (same) |
| M9 M4 plus no `LAST_TRANSACTION_TIME` check | idempotency test (the second void exits 0 and subtracts again) and `refusals[last time differs]` |
| M5 `PREVIOUS` always empty | exact-row test and the unit rule test |
| M6 status always set to `Sale voided` | later-status tests (PostgreSQL and unit) |
| M7 commit between the void row and the row update | both rollback tests |
| M8 no re-check of the preview under the lock | `test_preview_mismatch_under_lock_is_refused` and the row-lock change test |
| MA no `UPDATED_TIME` refusal (review) | `refusals[updated before sale]` |
| MD voids table created in its own committed transaction before the prompt (review) | the `no_voids_table` check after the 6 declined prompts, the preview mismatch and both row-lock tests |
| MH re-plan without `FOR UPDATE` (review) | `test_void_waits_for_the_row_lock_and_sees_the_committed_change` |

M3 and M4 show that a double subtraction has three independent guards: the
void row, its primary key and the latest-sale rule. Only M9 removes all three.

**Checks.** `ruff format --check .`, `ruff check .` and `mypy .`, with
`sale_void` added to the strict list, pass. markdownlint passes on the two
guides, this note and the findings index.

**Full suite.** `uv run --locked python -m pytest` without the database, on
the final rule: `2845 passed, 144 skipped in 1200.42s`. The skips include the
28 void-sale contract tests, which need `TASKBOT_QUOTA_TEST_DB`. An earlier
attempt was stopped at the 30-minute background limit, and no output was
captured, so the cause of the delay is unknown. The rerun finished normally.

## Review fix-up (2026-12-10)

Review RVS approved `c26e840` with nits. Its mutations MA, MD and MH
survived. The fix-up adds the missing tests and narrows the void record.

- **Tests.** A refusal case for `UPDATED_TIME` before the sale. A
  `no_voids_table` fixture drops `public.taskbot_quota_voids` before each
  refusal, declined-prompt, preview-mismatch and row-lock test, and asserts
  `to_regclass('public.taskbot_quota_voids') IS NULL` afterwards. Two real
  row-lock tests: a second connection holds `SELECT … FOR UPDATE` on the
  customer row after the preview. A test that only waits for the timeout
  cannot kill MH, because without `FOR UPDATE` the later `UPDATE` blocks and
  times out too. So the first test changes `MAX_KUOTA` while the void waits
  and commits. The void must then see the change and refuse with `changed
  after the preview`; without the lock it writes over it and exits 0. The
  second test holds the lock past the 3-second statement timeout. It expects
  `QueryCanceled` and every table unchanged. No cursor spy was needed.
- **Void record.** `before_row` and `after_row` keep only `KUOTA`,
  `MAX_KUOTA`, `LAST_TRANSACTION_TIME`, `PREVIOUS_TRANSACTION_TIME`,
  `STATUS_CODE`, `STATUS_CODE_DESCRIPTION` and `UPDATED_TIME`
  (`VOID_RECORD_FIELDS`). The table does not exist on the real database yet.
- **Guide.** It corrects what `sales` prints (no customer number) and warns
  that `sales <nik>` stays in the PSReadLine history, with
  `Set-PSReadLineOption -HistorySaveStyle SaveNothing` or deleting the line.
  It adds the `UPDATED_TIME` refusal, the receipts lock taken by the first
  void (run it again after a timeout), and says that any other exit code
  means nothing was written.
- **Red.** On the unchanged code, with the database, the run gave
  `2 failed, 40 passed`: the exact-row test and the new unit test
  `test_void_record_keeps_only_the_quota_columns` failed on the stored
  columns. The new refusal, DDL and lock tests passed, as they should against
  correct code. The mutations show they bite.
- **Green.** With the database, the contract and unit files gave
  `42 passed`. MA, MD and MH and the 10 earlier mutations were each killed,
  as the table above shows. Without the database, every test file that
  imports `recover_quota` gave `123 passed, 31 skipped`. ruff, mypy and
  markdownlint pass. The full suite was not rerun: no shared code changed.
- **Database.** `taskbot_quota_test_9f694a01` on `127.0.0.1:55432` was
  created for these runs and dropped afterwards. The cluster was not
  restarted.

## Limitations

- **Older sales.** A void reverses only the customer's latest unvoided sale.
  To reach an older one, void the later sales first.
- **Earlier months.** After the monthly reset has set `KUOTA` to 0, a sale
  from an earlier month is refused.
- **Rows without receipts.** `PREVIOUS_TRANSACTION_TIME` comes from the
  receipts, so a customer whose earlier sales were synced before receipts
  existed gets an empty value.
- **`MAX_KUOTA`.** It can be one too low if an earlier month reached the same
  high (F700).
- **Real database.** The owner has not run it there. Agents never do.
- **Ctrl+C on Windows.** CPython can raise `EOFError` from `input()` and
  deliver `KeyboardInterrupt` just after it. The command then ends with a
  traceback instead of exit 7. Nothing is written, because approval never
  returned `True`.

## F699 · VERIFIED · A delivered sale's event ID survives only in its receipt

`QuotaJournal._deliver_row` deletes the event after PostgreSQL commits
([quota_journal.py](../../src/database/quota_delivery/quota_journal.py)).
The only record that keeps the ID is the row in
`public.taskbot_quota_receipts`. Its `event_time` is the report row's
`finished_at` (`DatabaseReportSyncer._stage_row` passes the row's own value),
so the owner can match `items.csv` to a receipt by time. `sales` is built on
that.

## F700 · VERIFIED · The operator row cannot undo a sale exactly from its own columns

The `distinct_sale` upsert
([`_operator_sql.py`](../../src/database/operator_quota_store/_operator_sql.py))
moves the old `LAST_TRANSACTION_TIME` into `PREVIOUS_TRANSACTION_TIME` and
drops the old `PREVIOUS`. It sets `MAX_KUOTA` to
`GREATEST(old MAX, new KUOTA)`. After the sale, a `MAX_KUOTA` equal to
`KUOTA` fits both an old high of `KUOTA` and one of `KUOTA - 1`. Before the
void can restore `PREVIOUS`, it needs another source (the receipts, Q3), and
`MAX_KUOTA` needs a rule (Q4).

## F701 · VERIFIED · `taskbot_db3` exists only on rehearsal databases

`NormalizedOperatorDatabaseManager` refuses any database other than
`taskbot_quota_test_db3_*` on `127.0.0.1:55432`, and migration 003 has the
same guard. Only tests construct it. The real database's quota state is the
`public."OPERATOR_n"` tables and the receipts, so the void touches only those.

## F702 · PARTIAL · After a void, the DB2 queue offers the customer again from the next day

From the query text
([db2-customer-selection-preview.sql](../../db_query/queries/db2-customer-selection-preview.sql)):
with `Sale voided` and `UPDATED_TIME` still on the sale day, the row matches
`updated_at >= business_day AND status <> ''` and is classified
`Outcome already recorded today`. From the next day it has no review reason,
with priority 4. The query was not run on a voided row.

## F703 · VERIFIED · The guide linked the recovery command's `main` to line 27

Since R10, [where-to-look](../guides/where-to-look.md) linked `main` in
`recover_quota.py` to line 27, which is an import. This change points it at
`main` again.
