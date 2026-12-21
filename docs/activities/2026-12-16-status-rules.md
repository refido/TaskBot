# Status rules: one table, the owner's holds and the release step

**Date:** 2026-12-16 (WIB). **Branch:** `feature/status-rules` from `forge` at `851243e`.
**Decision:** DEC-090. **Plan:** [status mapping plan](../plans/2026-12-16-plan-status-mapping.md).

The owner approved Status Q1 to Q4 as suggested and asked to build the plan. This note lists
what changed, which callers were checked, how tests changed and the gate results.

## What changed

- **P1 · One table.** [`src/shared/status_rules.py`](../../src/shared/status_rules.py) lists
  every item status with its code, description and queue rule (`never`, `owner_review`,
  `next_month`, `next_day`), plus the fallbacks, the retired `Transaction skipped` and the
  release description. `report_payload_records` maps through it; its names
  (`_STATUS_MAPPINGS`, `_DEFAULT_*_MAPPING`) are now derived from it. The precedence is
  unchanged: exact entry, then `skipped_*`, then a status containing `error`, then the rest.
- **P2 · DEC-089 T1.** `Unusual transaction at another base` joins the queue SQL's `IN` list
  and `REQUEUE_BLOCKED_STATUSES`.
- **P3 · Status Q1.** The queue shows `NIK parsing failed needs owner check` for a
  `NIK parsing failed` row and never offers it. `REQUEUE_BLOCKED_STATUSES` is now derived:
  every `never` and `owner_review` description. The release step is
  [`nik_parsing_release.py`](../../src/database/operator_quota_store/nik_parsing_release.py),
  run as `uv run python -m src.database.operator_quota_store.nik_parsing_release`:
  - Fresh mapping: `nik_parser.read_region_mapping` reads the file on every call;
    `load_region_mapping` keeps its `lru_cache` and now calls it.
  - Stale review: the dry run prints a 12-character token, a hash of every held row (table,
    number, `UPDATED_TIME`) and its parse result. `--apply <token>` locks the held rows
    (`FOR UPDATE`), computes the token again and refuses with exit code 2 when it differs.
  - Race: each `UPDATE` also requires the same description and `UPDATED_TIME`; the locks
    last until commit, so a sync of a newer outcome waits and then replaces the row.
  - Scope: `--apply` releases every held number that parses now in every operator table,
    exactly the set the dry run counted. There is no partial selection.
  - Padding: like the queue SQL, it compares `BTRIM("STATUS_CODE_DESCRIPTION")`, so a padded
    held row the queue holds can also be released.
  - Commit: checked on its own. If the database does not confirm it, the command exits 4,
    says the release may or may not be saved and points to the dry run; it never replays.
    A failing close after a confirmed commit is ignored. An error before the commit rolls
    back and reports that nothing was released. Bad `DB_` settings exit 2 with a fixed
    message, never the exception text.
  - Only `STATUS_CODE_DESCRIPTION` changes, to `NIK parsing failed, released after owner
    check` (rule `next_day`). Code, quota, times, `PROBLEM` and `CONFLICT` stay, so quota
    rules and history do not change.
  - Output: numbers only with `--show`. The command reads `MASK` from the same settings as
    `DB_`; numbers are masked unless `MASK` is explicitly off, and a number that is not 16
    digits keeps at most its last two digits. The process-wide masking flag is not used,
    because the standalone command never builds `Config`. It logs nothing.
- **P4 · Status Q2.** `skipped_nik_mismatch` is stored as 400 `Consumer NIK mismatch`, rule
  `never`. The code stays 400, as before.
- **P5 · Status Q3.** A skip type without its own entry is stored as 400
  `Unknown skip, needs owner check`, rule `owner_review`. The queue shows that description
  as the reason. `PROBLEM` keeps the raw status and the shop's text, as before.
- **Status Q4.** The fallbacks stay. When a run had an item without its own rule, the
  end-of-run console summary prints `Statuses without their own rule: …`, and
  `write_files` adds a companion `status_fallbacks.json` to the operator's run folder:
  non-zero counts per kind (`unknown_skip`, `error_text`, `unknown_status`) and per raw
  status, never customer numbers. It is written once with the final files, never on the sale
  path. `summary.json` (the metadata contract) and every other file are unchanged, and a run
  without such an item writes no new file.
- **Trimmed descriptions.** The settlement re-queue filter
  (`batch_store.existing_in_operator_tables` with `statuses`) compares
  `BTRIM("STATUS_CODE_DESCRIPTION")`, as the queue SQL does, so a padded blocked or held
  status cannot be requeued.
- The queue SQL names `status_rules.py` in a comment. `pyproject.toml` adds the two new
  modules to the strict mypy list. No schema change, no new switch, no dependency.

Operator instructions are in the guide:
[Customer statuses and the queue](../guides/how-to-use-taskbot.md#customer-statuses-and-the-queue).

## Queue consumers checked

| Consumer | How it reads statuses | Effect |
| --- | --- | --- |
| Database-queue run (`report_syncer.database_customers` → `capture_preview`) | Queue SQL | New rules apply |
| CLI preview (`customer_selection_preview`), API DB2 preview (`db2_preview_views`), GUI queue (`operator_customer_views.read_queue`) | Same queue SQL | New rules apply, reasons shown |
| Settlement re-queue (`batch_store.held_customer_numbers`) | `REQUEUE_BLOCKED_STATUSES` | Derived: never + owner review |
| Batch intake and `take_items_for_run` | Any operator row skips a fresh item (`already_in_database`) | Unchanged; a held or released customer has a row |
| Outside search filter (`_OUTSIDE_EXCLUSIONS`) | Five saved exclusions | Unchanged: the API guide calls it inspection only, and batch intake skips customers with rows |
| `TransactionProcessor` recovery set | Raw item status | Unchanged |
| Status counts and search views | Group or filter by description | Show the new descriptions as text |
| Normalized store, migration 003 rehearsal | Not read by the queue | Unchanged |

## Test mapping

New tests: [`tests/unit/test_status_rules.py`](../../tests/unit/test_status_rules.py) (37),
[`tests/unit/test_nik_parsing_release.py`](../../tests/unit/test_nik_parsing_release.py) (21)
and [`tests/contract/test_status_rules_postgres.py`](../../tests/contract/test_status_rules_postgres.py)
(22), covering every case in the plan's test list: producers found by a source scan (13 skip
types, each with its own entry), mixed case, success aliases, precedence, the queue `IN` list,
owner-review branch and month rule against the table, the re-queue list, fallback counts, the
console line, the cache bypass, queue rules on stored rows across days, code 500 with and
without a row and the queue afterwards, code 520 replacing a row, the new skip rows, and the
release (mapping fix alone, only the description changes, wrong token, three kinds of change
after review, locks, a padded held row, the command's dry run and apply through the real
`DB_` binding, an unreadable mapping). The release unit tests cover masking (default,
invalid and explicit `MASK`, malformed and short numbers, the process flag ignored), an
unconfirmed commit, a failing close after the commit, an error before the commit, a stale
review, bad settings without values or traceback, and a refused connection. The companion
report test shows the file only with the final files, its exact content, and an unchanged
`summary.json`.

Changed assertions, each from an approved rule:

| Test | Before | After | Why |
| --- | --- | --- | --- |
| `test_rekap_batch_fence_postgres.py::test_a_no_sale_customer_queues_again_by_status` | `ALLOWED_AGAIN` held `NIK parsing failed` and `Unusual transaction at another base`; the written set came from the mapping objects | Both moved to blocked; `NIK parsing failed, released after owner check` added; the set also includes every `status_rules.QUEUE_RULES` description. Added: every blocked description padded with spaces still fences | DEC-089 T1, DEC-090 Q1 |

The metadata tests and the frozen `reporter_aggregation_legacy.json` are unchanged and pass.
No test was removed or skipped.

## Verification

Commands ran in `D:\MyProject\TaskBot-wt\status-rules` with `PYTHON_DOTENV_DISABLED=1`.

- Ruff format and check clean. `mypy .`: no issues in 383 source files.
- Focused: the 17 files that touch the changed code, then the new unit tests: all pass after
  the changes above.
- Mutations, each caught and restored: SQL without the unusual-transaction line (1 failed),
  without the owner-review line (1), mismatch mapped to `Transaction skipped` (2), unknown
  skip counted as `error_text` (4), `read_region_mapping` returning the cached mapping (1),
  console line off (1), meta key off (10), no token check (5), no `UPDATED_TIME` in the token
  (1), no parse result in the token (1), no `FOR UPDATE` (1), `UPDATE` without the time guard
  (3), unusual transaction as `next_day` (1). After review: malformed numbers shown in full
  (1), masking off by default (1), an unconfirmed commit reported as a database error (1),
  close errors not suppressed (1), companion report off (1), release without `BTRIM` (1),
  re-queue filter without `BTRIM` (1).
- PostgreSQL on the synthetic cluster (`taskbot_phase1`, port 55432, identity checked before
  each database), each file on its own new `taskbot_quota_test_*` database, dropped after:
  batch fence 35, quota receipts 11, settlement run 3, settlement 2, void sale 31, worker
  ownership 10, API app store 29, status rules 22. With `PILOT_DB_PASSWORD`, which creates
  its own disposable databases: customer views 10, DB2 preview parity 3. All passed.
- Full suite and golden master: see [Results](#results).

## Results

- Full suite, `uv run --locked python -m pytest` on the final code after review round 1:
  3825 passed, 227 skipped, 0 failed (30 min 17 s). Before the review, on `3dd4ebf`: 3806
  passed, 226 skipped. Skips rose from 202 on `forge`: the new PostgreSQL file (21 tests
  behind its opt-in) and four more parametrized cases of the batch fence test, one per new
  blocked description.
- Golden master, `tests/harness/replay_external.ps1 -Mode golden` into a new folder under the
  Phase 1 verification directory, dotenv loading off, on `3dd4ebf` and again after review
  round 1: both PASS, 7 pairs, 56 business-file comparisons, both operator tables and diagnostic signatures. Raw comparison passed for all
  7 cases. Recovery `[2, 0, 1]` to `[3, 1, 0]`, second drain identical. As the plan expected,
  no harness case produces the changed statuses.

## Review round 1

A asked for four changes to `3dd4ebf`, all made:

1. Keep the frozen `reporter_aggregation_legacy.json` and the metadata contract: the counts
   moved from `summary.json` to the companion `status_fallbacks.json` and the console line.
   The metadata files and their tests are back to `forge`.
2. A reproduced a 15-digit number printed in full by `--show` with masking on, and the
   command not reading `MASK`. It now reads `MASK` itself, masks by default and never
   prints a malformed number in full.
3. A reproduced a false "Nothing was released" when closing failed after the commit. Commit
   and close are now handled separately, with exit 4 for an unconfirmed commit, and bad
   settings no longer print a traceback. The guide says `--apply` covers every passing
   hold in every table.
4. The queue trims descriptions; the release and the re-queue filter now trim too. The
   guide's `error_text` entry now states the code 500 rule.

## Incident during the work

A first mutation script used .NET file calls with relative paths, which resolve against the
main folder. Its anchors did not match there, so nothing was changed, but one cleanup call
created an empty `src/shared/status_rules.py` in the main folder. It was found right away
with `git status` and deleted. The main folder was clean again; the mutations were rerun with
absolute worktree paths.

## Owner actions

- After the merge, restart the backend from `forge`. The rules apply at once to stored rows.
- Before the first run on the new rules, after the usual backup, run the read-only count in
  the guide and share only the totals; again after the first run.
- Release checked `NIK parsing failed` customers with the dry run, then `--apply <token>`.
