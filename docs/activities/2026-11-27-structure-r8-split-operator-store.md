# Structure Phase R8 · Split the operator store by job (fifth R8 iteration)

- **What is true now.** `src/database/operator_quota_store/operator_store.py` (1,305 lines) is split by job into four modules. Its settings and report-parsing definitions moved word for word to two modules, and the table setup to a mixin of `OperatorDatabaseManager` ([F240](#f240--verified--definitions-moved-word-for-word-and-are-the-same-code-at-run-time)). Branch `structure/r8-split-operator-store`, from `forge` at `3a01704`. Waits for owner review.
- **Behavior.** Unchanged: the golden master passes ([F243](#f243--verified--the-golden-master-passes)). All behavior differences checked at run time are explained.
- **Tests.** 11 more tests fail, and 46 more pass while testing less, because their stand-in for `logger` or `register_private_values` on `operator_store` no longer reaches moved code (Structure Q32). With the stand-ins also applied where the code lives now, all 221 tests of those files pass ([F242](#f242--verified--11-new-failures-and-46-weaker-passes-all-from-moved-patch-targets)).

| Module | Holds | Lines |
| --- | --- | --- |
| [`operator_store.py`](../../src/database/operator_quota_store/operator_store.py) | `OperatorDatabaseManager`: connecting, the monthly reset, syncing report rows, upserts, previous transactions | 632 |
| [`operator_targets.py`](../../src/database/operator_quota_store/operator_targets.py) | `DatabaseConfig`, `OperatorTarget`, `OperatorTargets`: settings and operator tables from the environment | 221 |
| [`report_payload_records.py`](../../src/database/operator_quota_store/report_payload_records.py) | Reading report files, the status mapping, `OperatorDbRecord`, `PreviousTransactionReport`, `SyncSummary`, the date and customer number parsers | 293 |
| [`operator_table_setup.py`](../../src/database/operator_quota_store/operator_table_setup.py) | `OperatorTableSetup`: create the database and tables, the delivery receipt table, the schema migration | 287 |

The database writes, the commit boundaries and the SQL did not change: no line inside a moved or remaining definition changed (F240).

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline forge..structure/r8-split-operator-store
git diff --stat forge structure/r8-split-operator-store -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the commits in [Rollback](#rollback) plus the docs commit, an empty diff, `250 files already formatted`, `All checks passed!`, `Success: no issues found in 247 source files` and `Summary: 0 issues in 0 files`. The verification folder is `structure-r8operator-cca29d46` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` (`reference` = `forge`, `current` = `1da1f8d`).

## F240 · VERIFIED · Definitions moved word for word and are the same code at run time

**Evidence.**

- **Top-level moves** (`7904c6a`, a new script that moves top-level definitions with their decorators and the comments above them): `moved definitions: 36 | text changed: []`. At run time, `functions and methods compared: 86 | with any difference: []` (bytecode, sorted constants, names, nested code and evaluated annotations of every moved function and every method of a moved class). `operator_store.py` still provides the 14 moved names any code reads through it (for example `DatabaseConfig`, `OperatorTargets`, `counts_toward_quota`), as the same objects; the 22 private helpers it no longer provides are read by nothing there.
- **The mixin** (`67cdb7c`): `original methods: 22 | methods after split: 22 | methods whose text changed: []`, and against the commit before it `methods with any difference: 0`.
- **`OperatorDatabaseManager` against `forge`:** 10 methods differ, all because classes and functions they use now live in the new modules. In two of them (`from_env`, `upsert_report_payload`) the bytecode differs too: `DatabaseConfig.from_env(...)` now calls a name bound by `import`, and Python 3.14 then emits `LOAD_ATTR` plus `PUSH_NULL` instead of the combined method-call form (an imported name could be a module). Both forms call the same class method. With the two forms counted as one, the manager's bytecode is identical; the only remaining difference is the printed address and file of nested generator code.

The new modules copy the original's `from __future__ import annotations`, so annotations stay strings and type-only imports go under `TYPE_CHECKING` (Structure Q33). `operator_targets.py` and `report_payload_records.py` are on the strict list (`2335721`). `operator_table_setup.py` is not: with it listed, mypy reported 35 errors around untyped `psycopg2` calls, the same reason `operator_store.py` was never on the list.

## F241 · VERIFIED · Module docstrings, comments and links

`25a4cb0` updates the docstring of `operator_store.py`. `e8406c6` corrects the comment above the mypy-only declarations in the non-dashboard mixins (it said "page object"). `1da1f8d` retargets 15 guide and README links to the same line inside the same definition in its new module; `check_guide_links.ps1` printed `code links checked: 145, symbol not on its line: 0`.

## F242 · VERIFIED · 11 new failures and 46 weaker passes, all from moved patch targets

**Evidence.** `suite.ps1`; the focused selection is the 17 test files that use the operator store, the sync or the quota journal:

| Stage | Focused | Full suite |
| --- | --- | --- |
| `reference` (`forge`) | `584 passed in 25.42s` | `40 failed` (the known ones) |
| `current` (`1da1f8d`) | `11 failed, 573 passed in 23.54s` | `51 failed, 1401 passed in 62.52s` |

`full now: 51 | forge: 40 | still failing from forge: 40 | now passing: 0 | new: 11`. Five test files replace `logger` or `register_private_values` on `operator_store`. The diagnostic plugin of the second iteration, on those files:

```text
mirror=0: 11 failed, 210 passed   affected tests: 56
mirror=1: 221 passed              affected tests: 57
new failures not among the affected tests: []
```

In mirror mode the plugin also tolerates a replaced name that no longer exists on `operator_store`: `register_private_values` moved with `DatabaseConfig`, so `tests/unit/test_operator_database.py::test_database_config_registers_password_as_private` failed at `monkeypatch.setattr` with `AttributeError: ... has no attribute 'register_private_values'`. The moved code involved: `ensure_database_and_tables`, `ensure_database_exists` and `ensure_tables_exist` (logging) and `DatabaseConfig.from_env` (registering the password as private).

For the test plan (failing / passing but no longer reaching the moved code):

| Test file | Failing | Passing, stand-in no longer reaches |
| --- | --- | --- |
| `tests/contract/test_database_setup_lifecycle.py` | 9 | 24 |
| `tests/unit/test_operator_database.py` | 2 | 0 |
| `tests/unit/test_remaining_owned_cleanup.py` | 0 | 21 |
| `tests/contract/test_monthly_quota_lifecycle.py` | 0 | 1 |

The per-test list is `patch-reach-mirror1.jsonl` in the verification folder. The behavior these tests cover is proven through the mirror run, the run-time comparison (F240) and the golden master, which creates and fills the operator tables in each case.

## F243 · VERIFIED · The golden master passes

**Evidence.** `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, `RAW PASS` for all 7 cases, the unchanged receipt and recovery lines (`DB failure then recovery: [quota, receipts, pending] [2, 0, 1] -> [3, 1, 0] ; second drain identical`), fault injections 6 times at each stage. Logs (R5 script): `application.log` and console output equal in all 7 cases, all 1,549 JSON records equal. The allowed changes: 56 database log records now name `src.database.operator_quota_store.operator_table_setup` (Q4), and 9 traceback frames in `operator_store.py` sit on other lines (Q24).

## Rollback

Revert `1da1f8d` (links), `25a4cb0` (docstring), `2335721` (strict list), `e8406c6` (comments), `67cdb7c` (the mixin) and `7904c6a` (the top-level moves).

## Open items

- **Owner review.**
- **57 tests for the test plan (F242)**, in addition to the earlier R8 lists.
- **Next R8 iterations:** `puzzle_solver.py`, `interaction_diagnostics.py` and `transaction_processor.py`.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
