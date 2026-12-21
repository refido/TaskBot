# Structure Phase R5 · Make the report service one folder

- **What is true now.** The report service lives in `src/reporting/`: the reporter in `transaction_report_coordinator.py`, the row model and file writer in `report_files/`, and the run summaries in `run_summaries/`. It imports only `src.reporting` and `src.shared`. Every old import path still works ([F198](#f198--verified--old-paths-return-the-moved-modules-and-no-module-loads-twice)). Branch `structure/r5-reporting-service`, stacked on the R4 branch (`80faaad`). The owner approved R4 and R5. [Final R5 approval](../plans/2026-11-26-plan-owner-questions-and-answers.md#final-r5-approval)
- **Behavior.** Unchanged. The order stage → CSV → JSONL → queue database is untouched: inside the moved files only import lines changed ([F197](#f197--verified--the-move-changed-only-import-lines)). The golden master passed after the move and at the end, including the interruptions between the two files and between the files and the database ([F201](#f201--verified--the-golden-master-passes-including-the-interruption-cases)). All 1,452 tests pass, and no test changed ([F200](#f200--verified--all-1452-existing-tests-pass-and-no-test-changed)).
- **Owner answers applied.** Structure Q24 (traceback paths and lines) and the new Structure Q25 (the `log_print` caller fields `extra.source_module` and `extra.source_line`), both answered 2026-11-26 ([F202](#f202--verified--logs-change-only-where-q4-q24-and-q25-allow)).
- **Post-commit recovery.** The later paired check passed on R4 and R5. [Finding F204](2026-11-26-owner-decisions-and-r5-crash-check.md#f204--verified--recovery-after-a-committed-sale-matches-on-r4-and-r5)

| Today | Old path (still works until R10) |
| --- | --- |
| [`src/reporting/transaction_report_coordinator.py`](../../src/reporting/transaction_report_coordinator.py) | `src/web/reporter.py` |
| [`src/reporting/report_files/`](../../src/reporting/report_files/) (`file_writer.py`, `models.py`) | `src/infrastructure/reporting/` (same file names) |
| [`src/reporting/run_summaries/`](../../src/reporting/run_summaries/) (`analytics.py`, `classification.py`, `console_summary.py`, `meta_payload.py`, `row_queries.py`) | `src/infrastructure/reporting/` (same file names) |

`src/web/__init__.py` and `src/infrastructure/reporting/__init__.py` stay and re-export their names from the new paths. Only the reporter got a new file name, the one in the plan's target layout. `models.py` went to `report_files/`, because `TransactionRow` is the row written to the CSV and JSONL files; the plan names no folder for it (open items).

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline 80faaad..structure/r5-reporting-service
git log --follow --oneline -- src/reporting/transaction_report_coordinator.py | Select-Object -Last 1
git diff --stat 80faaad structure/r5-reporting-service -- tests uv.lock
Get-ChildItem src/reporting -Recurse -Filter *.py | Select-String -Pattern '^\s*(from|import) src\.(\w+)' | ForEach-Object { $_.Matches[0].Groups[2].Value } | Group-Object | ForEach-Object { "$($_.Count) src.$($_.Name)" }
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
```

Expected: the four R5 commits listed in [Rollback](#rollback), `3184c92 Add transaction reporting functionality and enhance dashboard interactions` (history followed through the move), an empty diff, `12 src.reporting` and `6 src.shared`, `198 files already formatted`, `All checks passed!` and `Success: no issues found in 195 source files`.

The verification folders `structure-r5move-6e163090` (the move) and `structure-r5final-08a95fcb` (final code) under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` compare `reference` = `80faaad` (R4 final) with `current`. The R5 baseline is the R4 final run of the same code ([R4 F195, F196](2026-11-26-structure-r4-database-service.md#f195--verified--all-1452-existing-tests-pass-before-and-after-and-no-test-changed)), plus the focused R5 tests on `reference` (F200).

## F197 · VERIFIED · The move changed only import lines

**Claim.** Commit `1d8bd4f` moved eight files with `git mv`, left a stand-in at each old path and changed only import lines. The order of saving a result ([F124](../plans/2026-11-25-plan-project-structure.md#f124--verified--the-order-of-saving-a-result-matters)) is in code that did not change.

**Evidence.**

- `git diff --find-copies-harder -M --name-status 80faaad HEAD` pairs every moved file with its original at 96–100% similarity, for example `C099 src/web/reporter.py src/reporting/transaction_report_coordinator.py`.
- Compared with its original, each moved file changed only in imports: `file_writer.py` 2 lines, `analytics.py` 4, `classification.py` 2, `row_queries.py` 4, the other three 0. The reporter changed 24 lines. 12 of them are names inside multi-line import blocks, because Ruff's safe import sort (I001) moved the `report_files` imports above the `run_summaries` imports. `diff` shows nothing else.
- The importers `main.py`, `src/orchestration/transaction_processor.py`, `src/application/services/transaction_prechecks.py` (a `TYPE_CHECKING` import) and the two old package files changed only their import lines.
- `git log --follow` reaches the original history, for example `3184c92` for the reporter.

## F198 · VERIFIED · Old paths return the moved modules, and no module loads twice

**Evidence.** A fresh-process check on the `structure-r5move-6e163090` snapshot printed:

```text
old path is new module: 8 of 8
old package re-exports identical: 5 + 1 names; from src.web import reporter is the coordinator
files loaded: 466 | files with more than one module object: 0
```

It also asserted that `main.TransactionReporter` is the moved class. The reporter stand-in re-exports `TransactionRow` as well, because three test files import it from `src.web.reporter`; without it mypy reported `Module "src.web.reporter" has no attribute "TransactionRow"`.

Tests and the golden-master harness replace names on module objects reached through old paths: `reporter.now_iso`, `analytics.datetime`, `FileWriter._append_to_jsonl` and 16 `monkeypatch.setattr` calls on the reporter module, its `meta_payload`, `row_queries` and `analytics` modules or `MetricsCalculator`. Through the stand-ins they change the moved modules. The harness's fault injections fired as often as in R4: 6 times each at `after_csv_before_jsonl`, `after_upsert_before_commit` and `after_rollback`.

## F199 · VERIFIED · The report modules load in another order, which runs no different code

**Claim.** The old package file `src/infrastructure/reporting/__init__.py` used to load `analytics` (with `classification` and `models`) first. Now the reporter's own imports decide the order. The set of loaded modules is unchanged.

**Evidence.** The load-order script of R4 F191, run for `import main`, `import src.web.reporter`, `import src.orchestration.transaction_processor`, `import src.application` and `import src.infrastructure.database.recover_quota`, found the same modules on both sides once the new names are mapped to the old ones. The order changed for the first three. The modules whose set of predecessors changed are `analytics.py`, `classification.py`, `file_writer.py`, `meta_payload.py`, `row_queries.py`, `src/shared/__init__.py` and `src/shared/privacy.py`. The `ast` scan of these seven found only definitions and, in `privacy.py`, three compiled patterns, an empty set and a lock at top level. The new order therefore runs the same code.

## F200 · VERIFIED · All 1,452 existing tests pass, and no test changed

**Evidence.** `suite.ps1`, same isolation as R4. The focused selection is every test file that imports a report module or the reporter: `tests/contract/test_db_sync_lifecycle.py`, `test_import_initialization.py`, `test_quota_crash_recovery.py`, `test_reporter_aggregation.py`, `test_reporting_and_main.py`, `test_run_outcomes.py`, `test_terminal_file_recovery.py`, `test_transaction_processor.py` and `tests/unit/test_account_runner.py`, `test_database_report_syncer.py`, `test_reporter_meta_payload.py`, `test_reporter_row_queries.py`.

| Stage | Folder | Focused | Full suite |
| --- | --- | --- | --- |
| Baseline (`80faaad`) | `structure-r5move-6e163090` | `443 passed in 35.34s` | R4 final: `1452 passed in 56.76s` |
| Move (`1d8bd4f`) | `structure-r5move-6e163090` | `443 passed in 38.10s` | `1452 passed in 61.01s` |
| Final (`465b63e`) | `structure-r5final-08a95fcb` | `443 passed in 35.92s` | `1452 passed in 54.64s` |

No test failed, so the temporary pytest exception was not used. `git diff 80faaad HEAD -- tests uv.lock` prints nothing.

**Docstrings and strict list.** Commit `cfa0ee4` gives each moved module a docstring that says what it is for and who calls it, checked against `main.py` (the account runner gets a reporter factory and builds one reporter per account) and `git grep`. It also updates the R4 `Protocol` docstring to the reporter's new path. Commit `68d1d7f` adds 17 modules to the strict list: the three new packages, six moved modules and the eight stand-ins. `file_writer.py` and `transaction_report_coordinator.py` stay off: with them listed, mypy reported 6 errors, for example `file_writer.py:156: error: Function is missing a type annotation for one or more parameters`.

## F201 · VERIFIED · The golden master passes, including the interruption cases

**Evidence.**

| Folder | `current` | Result |
| --- | --- | --- |
| `structure-r5move-6e163090` | `1d8bd4f` (move) | `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, 5 minutes, `RAW PASS` for all 7 cases |
| `structure-r5final-08a95fcb` | `465b63e` (final) | `PASS 7 pairs, …`, 5 minutes, `RAW PASS` for all 7 cases; fault injections fired 6 times at each of the three stages, as in R4 |

Both also printed the unchanged receipt line and `DB failure then recovery: [quota, receipts, pending] [2, 0, 1] -> [3, 1, 0] ; second drain identical`.

**The plan's interruption points.** The harness compares the CSV rows, the JSONL rows, the committed quota and the receipts at each fault, on both sides:

- **Between the two files:** cases `jsonl` and `permanent` fail the JSONL append after the CSV row is written (`after_csv_before_jsonl`).
- **Between the files and the database:** cases `db_once` and `db_always` fail the database write after the upsert and before the commit (`after_upsert_before_commit`, then `after_rollback`).
- **After a commit:** **PARTIAL.** The harness's entry point can stop the process right after `sync_report_payloads` (`Q_CRASH=after_commit`), but no golden-master case sets it. What ran is the recovery drain after a database failure ("second drain identical") and the crash tests `test_journal_survives_abrupt_process_exit[begin|confirm|stage]` and `test_interrupted_append_matches_clean_bytes`, which pass (F200). A pair run with `Q_CRASH=after_commit` on both snapshots would close this gap.

The [later paired check, F204](2026-11-26-owner-decisions-and-r5-crash-check.md#f204--verified--recovery-after-a-committed-sale-matches-on-r4-and-r5), supersedes the after-commit coverage status above.

## F202 · VERIFIED · Logs change only where Q4, Q24 and Q25 allow

**Claim.** The reporter and the console summary log through `log_print`, which adds the caller's module, function and line to each JSON record:

```python
# src/shared/logging_utils.py:L267-L273
    source_module = caller.f_globals.get("__name__", "unknown") if caller else "unknown"
    source_function = caller.f_code.co_name if caller else "unknown"
    source_line = caller.f_lineno if caller else -1

    enriched_fields = {
        "source_module": source_module,
        "source_function": source_function,
```

Moving the reporter changed `extra.source_module` on 316 records. This was outside Structure Q4, so the move was checked against the owner first: Structure Q25 accepts `extra.source_module` and `extra.source_line` changing like the Q4 fields, in the JSON logs only. `extra.source_function` must stay identical, and does.

**Evidence.** The R4 log script, extended to set aside the two Q25 fields and to count their changes:

| Folder | `application.log` | console output | JSON records | Allowed changes |
| --- | --- | --- | --- | --- |
| `structure-r5move-6e163090` | 7 of 7 equal | 6 of 7 equal, 1 equal except one frame (Q24) | 1,549 equal | 6 tracebacks: frames of the reporter (8) and `file_writer.py` (2) at the new paths |
| `structure-r5final-08a95fcb` | 7 of 7 equal | 6 of 7 equal, 1 equal except the same frame (Q24) | 1,549 equal | 9 tracebacks: the same reporter and `file_writer.py` frames, plus 12 frames of `report_syncer.py` one line lower, because commit `cfa0ee4` lengthened its `Protocol` docstring |

The console difference is the traceback of the `permanent` case (`OSError: Terminal file persistence failed for 1 row(s)`): its frame `src\web\reporter.py`, line 707, in `write_files` became `src\reporting\transaction_report_coordinator.py`, line 707, in `write_files` (the line moves once the docstring is added).

**Names that changed** (Q4 and Q25 ask each phase doc to record them), in the move run:

```text
Q4 module name src.web.reporter -> src.reporting.transaction_report_coordinator: 121 records
Q25 source_module src.infrastructure.reporting.console_summary -> src.reporting.run_summaries.console_summary: 268 records
Q25 source_module src.web.reporter -> src.reporting.transaction_report_coordinator: 48 records
```

The final run printed the same three lines with the same counts.

## Rollback

Revert in reverse order: `465b63e` (guide links), `68d1d7f` (strict list), `cfa0ee4` (docstrings), `1d8bd4f` (move). Each commit passes the gate on its own.

## Open items

- **Two moved modules off the strict list (F200)** until a modernization task annotates them.
- **Missing contract tests** for the R5 old paths: part of the first item of the later test plan (Structure Q19).

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
