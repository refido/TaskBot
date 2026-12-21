# Structure Phase R4 · Make the database service independent

- **What is true now.** The database code lives in `src/database/`, split into `operator_quota_store/` and `quota_delivery/` as in the plan's target layout. It imports only `src.database` and `src.shared`. The report sync no longer imports the reporter ([F190](#f190--verified--the-database-sync-no-longer-imports-the-reporter)). Every old import path still works, and so does the old recovery command ([F193](#f193--verified--old-paths-return-the-moved-modules-and-the-old-recovery-command-behaves-the-same)). Branch `structure/r4-database-service`, from `forge` at `a556074`. Waits for owner review.
- **Behavior.** Unchanged. The golden master passed after each step. Text and console logs are identical apart from clock readings. The JSON logs change only as Structure Q4 (module names) and Q24 (traceback file paths and line numbers) allow ([F196](#f196--verified--the-golden-master-passes-and-logs-change-only-where-q4-and-q24-allow)). All 1,452 tests pass before and after, and no test changed ([F195](#f195--verified--all-1452-existing-tests-pass-before-and-after-and-no-test-changed)).
- **Owner answers applied.** Structure Q24 (new in this phase, answered 2026-11-26): tracebacks may change in file path and line number only.
- **Found on the way.** The recovery command prints its module docstring as `--help`, so that docstring cannot be edited in a move ([F194](#f194--verified--the-recovery-commands-docstring-is-its-help-text)).

| Today | Old path (still works until R10) |
| --- | --- |
| [`src/database/operator_quota_store/operator_store.py`](../../src/database/operator_quota_store/operator_store.py) | `src/infrastructure/database/operator_store.py` |
| [`src/database/operator_quota_store/_operator_sql.py`](../../src/database/operator_quota_store/_operator_sql.py) | `src/infrastructure/database/_operator_sql.py` |
| [`src/database/quota_delivery/report_syncer.py`](../../src/database/quota_delivery/report_syncer.py) | `src/infrastructure/database/report_syncer.py` |
| [`src/database/quota_delivery/quota_journal.py`](../../src/database/quota_delivery/quota_journal.py) | `src/infrastructure/database/quota_journal.py` |
| [`src/database/quota_delivery/recover_quota.py`](../../src/database/quota_delivery/recover_quota.py) | `src/infrastructure/database/recover_quota.py` (also `python -m` with this path) |

`src/infrastructure/database/__init__.py` stays and re-exports its seven names from the new path.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline a556074..structure/r4-database-service
git log --follow --oneline -- src/database/quota_delivery/report_syncer.py | Select-Object -Last 1
git diff --stat a556074 structure/r4-database-service -- tests uv.lock
Get-ChildItem src/database -Recurse -Filter *.py | Select-String -Pattern '^\s*(from|import) src\.(\w+)' | ForEach-Object { $_.Matches[0].Groups[2].Value } | Group-Object | ForEach-Object { "$($_.Count) src.$($_.Name)" }
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the R4 commits listed in [Rollback](#rollback), `7a9ca01 Add comprehensive tests for cleanup logging, precheck observation, and account processing` (history followed through the move), an empty diff, `6 src.database` and `5 src.shared`, `187 files already formatted`, `All checks passed!` and `Success: no issues found in 184 source files`. The Markdown lint reports 0 issues once the owner's pending edit of `AGENTS.md` and `CLAUDE.md` is fixed (open items).

The verification folders under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` hold the snapshots, test logs and golden-master runs: `structure-r4base-793aecaf` (the starting revision on both sides), `structure-r4sync-cd8b7145` (step 1), `structure-r4move-593a0371` (the move) and `structure-r4final-8f7817c0` (final code). Each compares `reference` = `a556074` with `current`.

## F190 · VERIFIED · The database sync no longer imports the reporter

**Claim.** The plan asked to remove the sync's import of the reporter first, as its own commit. The sync used `TransactionReporter` only as a type in two annotations; at run time it already received the reporter object from its caller. Commit `c93ded3` replaces the import with a typing `Protocol`, `QuotaDeliveryReport`, that names the three things the sync reads and sets: `jsonl_path`, `operator_id` and `configure_quota_journal(begin=, confirm=, stage=, check=)`. No call and no signature changed. The plan's wording, "passing the needed function in", is not needed: the reporter object is already passed in.

**Evidence.**

```python
# src/infrastructure/database/report_syncer.py before c93ded3 (L17, L54, L102)
from src.web.reporter import TransactionReporter
    def prepare_delivery(self, reporter: TransactionReporter) -> bool:
        reporter: TransactionReporter,
```

After the change the module imports `Callable` and `Path` only under `if TYPE_CHECKING:` ([report_syncer.py:23-25](../../src/database/quota_delivery/report_syncer.py#L23)). `git grep` found no code that reads annotations at run time (`get_type_hints`, `__annotations__`, `inspect.signature`, `annotationlib`), and no test that reads `report_syncer.TransactionReporter`. The `Protocol` is checked by mypy: `Success: no issues found in 176 source files` on that commit.

## F191 · VERIFIED · The app loads the same modules in the same order; the recovery command loads 11 fewer

**Claim.** Removing an import can change what runs at import time (agent rules §2). It does not here.

**Evidence.** A script imported one statement in a fresh process on each snapshot and printed the project modules it loaded, in load order (`structure-r4sync-cd8b7145`, `imports-*.txt`):

```text
== import main: reference 86 modules, current 86 modules            (no difference)
== import src.infrastructure.database.recover_quota: reference 24 modules, current 13 modules
== import src.infrastructure.database.report_syncer: reference 23 modules, current 12 modules
== import src.infrastructure.database: reference 10 modules, current 10 modules
```

The app loads the reporter (position 20) long before the sync (position 61), so the import never changed when the reporter loads. The recovery command and the sync alone no longer load `src.web`, `src.web.reporter`, `src.shared.nik_parser` and the eight `src.infrastructure.reporting` modules. An `ast` scan of those 11 modules found only definitions plus four constants at top level: `DEFAULT_MAPPING_PATH` (a path, not read), two compiled patterns and a type alias. The third-party modules loaded by the recovery command are the same on both sides: `colorama`, `dotenv`, `loguru`, `psycopg2`, `win32_setctime`.

After the move (F192), `import main` was checked again on the staged tree: the 85 non-package modules load in the same order once the new paths are mapped back to the old ones. The only difference is package files: `src/infrastructure/database/__init__.py` is no longer loaded by the app, and the three new package files are. All four hold only a docstring or name re-exports.

## F192 · VERIFIED · The move changed only import lines

**Claim.** Commit `9654ab8` moved five files with `git mv` and left a stand-in at each old path. Inside the moved files only import lines changed. The same commit points `main.py` and `scripts/db_management.py` at the new paths, so mypy passes on every commit: `main.py` imports three private names through the sync module, and a stand-in exports only public names.

**Evidence.**

- `git diff --find-copies-harder -M --name-status c93ded3 9654ab8` pairs each moved file with its original: `C100` `_operator_sql.py`, `C099` `operator_store.py`, `C100` `quota_journal.py`, `C094` `recover_quota.py`, `C098` `report_syncer.py`.
- Comparing each moved file with its original, the only changed lines are imports: 4 in `operator_store.py`, `report_syncer.py` and `recover_quota.py`, 0 in the other two; 0 non-import lines.
- `main.py` changed 5 import lines. Ruff's safe import sort (I001) then moved the `BrowserSession` import below the database import. The load-order check in F191 covers that.
- An `ast` scan of the five moved modules and `src/shared/` found only definitions, constants, compiled patterns, a lock and the `if __name__ == "__main__"` guard at top level.
- `git log --follow` reaches the original history, for example `7a9ca01` for `report_syncer.py`.

## F193 · VERIFIED · Old paths return the moved modules, and the old recovery command behaves the same

**Claim.** The five old modules are stand-ins that replace themselves with the moved module, as in R2 and R3. The old recovery stand-in runs `main()` instead when started with `python -m`, so `python -m src.infrastructure.database.recover_quota` still works. Test and harness patches on old paths therefore reach the moved code.

**Evidence.** A fresh-process check on the `structure-r4move-593a0371` snapshot printed:

```text
old path is new module: 5 of 5
old package re-exports identical: 7 names
database files loaded: 9 | files with more than one module object: 0
```

It also asserted that `main.DatabaseReportSyncer` and `main._database_report_payload` are the moved objects.

The old command was run on both snapshots with `PYTHON_DOTENV_DISABLED=1`, `PGPORT=1` and no `.env` in the snapshot. All three runs stop inside argparse, before any setting is read. The outputs are byte-identical: `--help` (16 lines, exit 0), no arguments (exit 2), and `operator_01 confirmed abc not-a-time` (exit 2, `argument receipt_time: Provide the receipt time in ISO format with its time zone`). The usage line still reads `python.exe -m src.infrastructure.database.recover_quota`.

Tests replace names on module objects and classes only: 8 times on `operator_store` imported through the old path (including `operator_store.psycopg2`), once on `report_syncer` through the old path, once on `sys.modules[syncer_type.__module__]` (`tests/unit/test_database_report_syncer.py:48`, which now names the moved module), plus `patch.object` on `OperatorDatabaseManager`. The golden-master harness replaces `quota_journal.uuid`, `report_syncer.recovery_directory` and methods of `QuotaJournal` and `OperatorDatabaseManager` through the old paths. Its fault injections fired the same number of times in the baseline and after the move: 6 each at `after_csv_before_jsonl`, `after_upsert_before_commit` and `after_rollback`.

## F194 · VERIFIED · The recovery command's docstring is its help text

**Claim.** The agent rules ask for a docstring on every module that says what it is for and who calls it. `recover_quota.py` passes its docstring to argparse, so changing it would change the command's `--help` output:

```python
# src/database/quota_delivery/recover_quota.py:L28
    parser = argparse.ArgumentParser(description=__doc__)
```

**What was done.** Commit `93e8345` adds or extends docstrings in the other four moved modules. `recover_quota.py` keeps its docstring word for word and names its callers in a comment below it. `git grep __doc__` finds no other reader of a module docstring. F193's `--help` comparison ran on the move commit. The final golden master runs on code that includes the docstrings.

## F195 · VERIFIED · All 1,452 existing tests pass before and after, and no test changed

**Evidence.** `suite.ps1` (isolated snapshot, test cluster `127.0.0.1:55432`, `PGPORT=1` for the app, no dotenv file). The focused selection is every test file that touches the database package, plus the fresh-process import test and the reporting contract tests:

| Stage | Folder | Focused | Full suite |
| --- | --- | --- | --- |
| Baseline (`a556074`) | `structure-r4base-793aecaf` | `586 passed in 29.36s` | `1452 passed in 56.54s` |
| Step 1 (`c93ded3`) | `structure-r4sync-cd8b7145` | `586 passed in 28.43s` | `1452 passed in 56.69s` |
| Final (`c786f1d`, code of `b9daa82`) | `structure-r4final-8f7817c0` | `586 passed in 29.43s` | `1452 passed in 56.76s` |

The focused command was `uv run --locked pytest` with `tests/contract/test_database_setup_lifecycle.py`, `test_db_sync_lifecycle.py`, `test_monthly_quota_lifecycle.py`, `test_quota_crash_recovery.py`, `test_quota_receipts_postgres.py`, `test_reporting_and_main.py`, `test_run_outcomes.py`, `test_transaction_processor.py`, `test_import_initialization.py` and `tests/unit/test_account_runner.py`, `test_database_report_payload_lifecycle.py`, `test_database_report_syncer.py`, `test_environment.py`, `test_operator_database.py`, `test_process_accounts.py`, `test_remaining_owned_cleanup.py`. No test failed, so the temporary pytest exception (agent rules §5) was not used. `git diff a556074 HEAD -- tests uv.lock` prints nothing.

**Strict list.** Commit `b9daa82` adds eight modules: `src.database`, `src.database.operator_quota_store`, `src.database.quota_delivery` and the five stand-ins. With the five moved modules also listed, `mypy .` reported `Found 114 errors in 6 files`, all missing annotations (for example `quota_journal.py:38: error: Missing type arguments for generic type "tuple"`), plus one in `main.py` caused by `implicit_reexport = false` on the sync module. Those five stay off the list until a modernization task annotates them.

## F196 · VERIFIED · The golden master passes, and logs change only where Q4 and Q24 allow

**Evidence.** The pair harness of R1–R3. Each run compares `reference` (`a556074`) with `current`:

| Folder | `current` | Result |
| --- | --- | --- |
| `structure-r4base-793aecaf` | `a556074` (same revision) | `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, 5 minutes |
| `structure-r4sync-cd8b7145` | `c93ded3` (step 1) | `PASS 7 pairs, …`, 5 minutes |
| `structure-r4move-593a0371` | `9654ab8` (move) | `PASS 7 pairs, …`, 5 minutes, `RAW PASS` for all 7 cases |
| `structure-r4final-8f7817c0` | `c786f1d` (final) | `PASS 7 pairs, …`, 5 minutes, `RAW PASS` for all 7 cases; fault injections fired 6 times at each of the three stages, as in the baseline |

Every run also printed `All receipt columns matched: [('clean', 1), ('permanent', 1), ('jsonl', 1), ('db_once', 1), ('db_always', 0), ('updates', 5), ('common', 8)]` and `DB failure then recovery: [quota, receipts, pending] [2, 0, 1] -> [3, 1, 0] ; second drain identical`. These cover the plan's "done when": database rows and receipts after success (`clean`, `updates`, `common`), after a failure before commit (`db_once`, `db_always`) and after a restart that drains the journal.

**Logs.** A new script compares each pair's logs. It masks the run id (also inside database names) and the snapshot folder, removes clock readings, and sets aside the fields that differ between two runs of one revision (`time`, `elapsed`, `process`, `thread`, `extra.timestamp_iso`, `extra.reference_time`) and the Q4 fields. Inside tracebacks it allows each frame's file path and line number to differ (Q24); the exception, function names, code lines and frame order must match. On the same-revision baseline every record matched without the Q24 allowance.

| Folder | `application.log` | console output | JSON records | Allowed changes |
| --- | --- | --- | --- | --- |
| `structure-r4sync-cd8b7145` | 7 of 7 equal | 7 of 7 equal | 1,549 equal | 6 tracebacks: 12 frames in `report_syncer.py` with other line numbers |
| `structure-r4move-593a0371` | 7 of 7 equal | 7 of 7 equal | 1,549 equal | 9 tracebacks: frames of `operator_store.py` (9), `quota_journal.py` (3) and `report_syncer.py` (12) at the new paths |
| `structure-r4final-8f7817c0` | 7 of 7 equal | 7 of 7 equal | 1,549 equal | the same 9 tracebacks and frames as the move run |

**Module names that changed** (Q4 asks each phase doc to record them), the same in the move and final runs:

```text
src.infrastructure.database.operator_store -> src.database.operator_quota_store.operator_store: 190 records
src.infrastructure.database.report_syncer -> src.database.quota_delivery.report_syncer: 51 records
```

## Rollback

Revert in reverse order: `c786f1d` (guide links), `b9daa82` (strict list), `93e8345` (docstrings), `9654ab8` (move), `c93ded3` (the `Protocol`). Each commit passes the gate on its own, so each can be reverted separately.

## Open items

- **Owner review of R4.** R5 is stacked on this branch.
- **Five moved modules off the strict list (F195)** until a modernization task adds the annotations.
- **Missing contract tests** for the R4 old paths and the old recovery command: part of the first item of the later test plan (Structure Q19).
- **Agent rule files.** The owner's edit of `AGENTS.md` and `CLAUDE.md` (the temporary pytest exception) is not committed. markdownlint reports `MD036/no-emphasis-as-heading` at line 119 of both: the bold line `**Temporary pytest exception for project structure and database phases**` should be a heading, for example `### Temporary pytest exception for project structure and database phases`. §4 still cites `src/infrastructure/config/environment.py:L15-L58`; the code is now at `src/shared/environment.py:L21-L64`.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
