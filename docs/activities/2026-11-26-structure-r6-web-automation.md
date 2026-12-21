# Structure Phase R6 · Make the web page automation one folder

- **What is true now.** The web page automation lives in `src/web_automation/`, as in the plan's target layout. The shared result types it needs moved to `src/shared/` first (Structure Q29). `src/web_automation` imports only itself and `src.shared` ([F206](#f206--verified--the-web-page-automation-imports-no-other-service)). The puzzle-image class is now `PuzzleImageCapture`, and `Helpers` stays as an alias until R10 (Structure Q30, [F209](#f209--verified--helpers-is-renamed-to-puzzleimagecapture-and-stays-an-alias)). Every old import path still works ([F208](#f208--verified--old-paths-return-the-moved-modules-and-no-module-loads-twice)). Branch `structure/r6-web-automation`, from `forge` at `d9aed99`. Waits for owner review.
- **Behavior.** Unchanged. Inside the moved files only import lines changed, so no click, wait or retry is new ([F207](#f207--verified--the-moves-changed-only-import-lines)). The golden master in the local dummy shop passed after the move and at the end ([F211](#f211--verified--the-golden-master-passes-and-logs-change-only-where-q4-q24-and-q25-allow)). All 1,452 tests pass before and after, and no test changed ([F210](#f210--verified--all-1452-existing-tests-pass-before-and-after-and-no-test-changed)).
- **Owner answers applied.** Structure Q29 (the result types go to `src/shared/`) and Q30 (rename `Helpers` to `PuzzleImageCapture`), both 2026-11-26. Structure Q2 (English module names, Indonesian page titles in docstrings) applies to the two sales pages.

| Today | Old path (still works until R10) |
| --- | --- |
| [`src/shared/customer_workflow.py`](../../src/shared/customer_workflow.py), [`src/shared/transaction_outcome.py`](../../src/shared/transaction_outcome.py) | `src/application/models/` (same file names) |
| [`src/web_automation/browser_session/`](../../src/web_automation/browser_session/) `playwright_session.py`, `session_state.py` | `src/infrastructure/browser/playwright_session.py`, `src/web/session_state.py` |
| [`src/web_automation/pages/`](../../src/web_automation/pages/) `base_page.py`, `login_page.py`, `dashboard_page.py`, `sales_page.py`, `sales_check_page.py`, `customer_update_page.py`, `consent_page.py`, `workflow_component.py` | `src/infrastructure/browser/page_objects/` (`penjualan_page.py`, `cek_penjualan_page.py` for the two sales pages; the rest same names) |
| [`src/web_automation/dialogs/`](../../src/web_automation/dialogs/) `customer_type_modal.py`, `simple_warning_modal.py`, `update_required_modal.py`, `update_confirmation_modal.py`, `update_success_modal.py` | `src/infrastructure/browser/page_objects/` (same names) |
| [`src/web_automation/puzzle_capture/puzzle_image_capture.py`](../../src/web_automation/puzzle_capture/puzzle_image_capture.py) | `src/web/helpers.py` |
| [`src/web_automation/page_observation/`](../../src/web_automation/page_observation/) `precheck_observer.py`, `interaction_diagnostics.py` | `src/infrastructure/browser/precheck_observer.py`, `src/infrastructure/interaction_diagnostics.py` |

The old package files `src/infrastructure/browser/__init__.py`, `src/infrastructure/browser/page_objects/__init__.py` and `src/application/models/__init__.py`, and the five `src/web/pages/` modules, stay and re-export from the new paths. Splitting `dashboard_page.py` (2,154 lines) by job is R8, not R6: moves and splits never share a phase.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline forge..structure/r6-web-automation
git log --follow --oneline -- src/web_automation/pages/sales_page.py | Select-Object -Last 1
git diff --stat forge structure/r6-web-automation -- tests uv.lock
Get-ChildItem src/web_automation -Recurse -Filter *.py | Select-String -Pattern '^\s*(from|import) src\.(\w+)' | ForEach-Object { $_.Matches[0].Groups[2].Value } | Group-Object | ForEach-Object { "$($_.Count) src.$($_.Name)" }
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the R6 commits listed in [Rollback](#rollback), the original history of the sales page, an empty diff, `13 src.shared` and `19 src.web_automation`, `224 files already formatted`, `All checks passed!`, `Success: no issues found in 221 source files` and `Summary: 0 issues in 0 files`.

The verification folders `structure-r6move-77ecd73a` (current = the move, `c748afa`) and `structure-r6final-3f4b2a5a` (current = final code) under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` compare `reference` = `forge` (`d9aed99`) with `current`. The test cluster was stopped after a reboot; it was started with the command in the [Phase 1 doc](2026-11-23-phase-1-behavior-baseline.md) before the runs.

## F206 · VERIFIED · The web page automation imports no other service

**Claim.** R6's "done when" requires that `web_automation` imports no other service. Before R6, the page objects imported workflow types from `src/application/models/` ([F134](../plans/2026-11-25-plan-project-structure.md#f134--verified--imports-cross-the-layers-in-both-directions)). Commit `4951dc1` moves those types to `src/shared/` (Structure Q29), so the move in `c748afa` leaves no cross-service import.

**Evidence.** Counting the project imports in `src/web_automation` printed `13 src.shared` and `19 src.web_automation`; `src/shared` imports only `src.shared` (8). The two moved type modules import only `src.shared.nik_parser` and the standard library.

## F207 · VERIFIED · The moves changed only import lines

**Evidence.**

- `4951dc1` moves 2 files and `c748afa` moves 18 with `git mv`. Each old module became a stand-in in the same commit. `penjualan_page.py` and `cek_penjualan_page.py` got their English names (`sales_page.py`, `sales_check_page.py`); no class was renamed in these commits.
- Comparing each moved file with its original, only import blocks changed. In `base_page.py`, `dashboard_page.py` and `sales_check_page.py` some changed lines are names and parentheses inside multi-line imports, because Ruff's safe import sort (I001, 20 blocks in both commits) re-sorted them. `diff` shows nothing outside the import blocks.
- The importers `main.py`, the prechecks, the session recovery, the session export, the customer loop, `src/orchestration/__init__.py` and `src/orchestration/browser_session.py`, the old package files and `src/web/pages/*.py` changed only their import lines.
- The only strings that mention a moved name are a diagnostic label (`resource="interaction_diagnostics"`) and a page attribute name (`_taskbot_interaction_diagnostics`); neither is a module path.

**Load order.** The R5 load-order script, now a reusable `compare_load_order.py`, compared each step with its parent. For `import main`, `import src.orchestration.transaction_processor` and `import src.application` the same modules load; the order changed. Four imports now load fewer modules, because the new packages are docstring-only while the old ones loaded more: `import src.infrastructure.browser` no longer loads the reporter (34 → 26 modules), `import src.web.pages` (39 → 29), `import user_sessions` (39 → 20) and `import src.application.services.transaction_prechecks` (40 → 29). The `ast` scan of every module whose position changed (67 files) found at top level only definitions, constants, compiled patterns, type aliases, a lock, an empty set, a context variable, dataclass constants, a `datetime` constant, four computed paths and `logger = _base_logger.patch(...)`, which adds no sink and prints nothing. The new order and the skipped modules therefore change nothing observable.

## F208 · VERIFIED · Old paths return the moved modules, and no module loads twice

**Evidence.** A fresh-process check on the `structure-r6final-3f4b2a5a` snapshot printed:

```text
old path is new module: 20 of 20
old package exports that are the moved objects: 30
Helpers is PuzzleImageCapture everywhere; __name__ = PuzzleImageCapture
files loaded: 478 | files with more than one module object: 0
```

The 30 exports are those of the four old package files. Tests also import leaf modules through the old package, for example `from src.infrastructure.browser.page_objects import dashboard_page as module` (`tests/unit/test_dashboard_nib.py:13`). A second check printed `from-package imports are the moved modules: True` for `base_page`, `dashboard_page`, `penjualan_page` and `cek_penjualan_page`, so their patches reach the moved code. No test replaces a name on an old package file.

## F209 · VERIFIED · Helpers is renamed to PuzzleImageCapture and stays an alias

**Claim.** Commit `c402040` renames the class (Structure Q30) and adds `Helpers = PuzzleImageCapture` in the same module. The customer loop keeps importing and using `Helpers`, because `tests/contract/test_transaction_processor.py:618` replaces it there:

```python
    monkeypatch.setattr(transaction_processor, "Helpers", FakeHelpers)
```

If the loop used the new name, that replacement would no longer reach the code and the test would run the real class ([F135](../plans/2026-11-25-plan-project-structure.md#f135--verified--tests-swap-out-names-on-the-module-that-uses-them)). Switching the loop to the new name is left to the later test plan, which can update this test.

**Why behavior is unchanged.** The class object is the same under both names (F208). Its `__name__` is now `PuzzleImageCapture`, but `git grep` finds no code that prints a class name or `repr` of this object; the puzzle service only calls its methods. The JSON logs record the calling function and module, not the class (F211).

## F210 · VERIFIED · All 1,452 existing tests pass before and after, and no test changed

**Evidence.** `suite.ps1` in `structure-r6final-3f4b2a5a`, same isolation as R4 and R5. The focused selection is every test file that imports a moved module, the old page paths or `Helpers`, or the prechecks, session recovery and session export (22 files, from `tests/contract/test_import_initialization.py` to `tests/unit/test_transaction_outcome.py`; the full list is in the run logs):

| Stage | Focused | Full suite |
| --- | --- | --- |
| Baseline (`reference`, `d9aed99`) | `864 passed in 34.75s` | `1452 passed in 52.52s` |
| Final (`current`, `b30d4a1`) | `864 passed in 34.66s` | `1452 passed in 51.79s` |

No test failed, so the temporary pytest exception was not used. `git diff forge HEAD -- tests uv.lock` prints nothing.

**Docstrings and strict list.** Commit `7074995` gives the 17 moved modules without one a docstring that says what it is for and who calls it, checked against `git grep`. Two drafts were corrected against the code before the commit: the update success pop-up is the customer-update one (*Data Pelanggan berhasil*), and the base page holds click, fill and wait helpers. Commit `295e274` adds 38 modules to the strict list: the six new packages, the stand-ins and the moved modules that pass. Eight moved modules stay off: the five dialogs, the precheck observer, the dashboard page and the sales page. With them listed, mypy reported `Found 29 errors in 8 files`, for example `precheck_observer.py:13: error: Returning Any from function declared to return "str | None"`.

## F211 · VERIFIED · The golden master passes, and logs change only where Q4, Q24 and Q25 allow

**Evidence.**

| Folder | `current` | Result |
| --- | --- | --- |
| `structure-r6move-77ecd73a` | `c748afa` (move) | `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, 5 minutes, `RAW PASS` for all 7 cases; fault injections fired 6 times at each of the three stages, as in R4 and R5 |
| `structure-r6final-3f4b2a5a` | `b30d4a1` (final) | `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, 5 minutes, `RAW PASS` for all 7 cases; fault injections fired 6 times at each of the three stages, as in R4 and R5 |

The golden master runs the app in the local dummy shop through the ready, skip and stop paths of its seven cases, so the plan's outcome comparison is covered.

**Logs**, with the R5 script (Q4 fields, Q24 traceback frames, Q25 `log_print` caller fields set aside):

| Folder | `application.log` | console output | JSON records | Allowed changes |
| --- | --- | --- | --- | --- |
| `structure-r6move-77ecd73a` | 7 of 7 equal | 7 of 7 equal | 1,549 equal | 1 traceback: a frame of the customer loop on another line (its import block changed length) |
| `structure-r6final-3f4b2a5a` | 7 of 7 equal | 7 of 7 equal | 1,549 equal | 1 traceback: a frame of the customer loop on another line (its import block changed length) |

**Names that changed** (Q4 and Q25), the same in the move and final runs:

```text
Q4 module name src.infrastructure.browser.playwright_session -> src.web_automation.browser_session.playwright_session: 14 records
Q25 source_module src.infrastructure.browser.page_objects.base_page -> src.web_automation.pages.base_page: 111 records
Q25 source_module src.infrastructure.browser.page_objects.cek_penjualan_page -> src.web_automation.pages.sales_check_page: 36 records
Q25 source_module src.infrastructure.browser.page_objects.customer_type_modal -> src.web_automation.dialogs.customer_type_modal: 60 records
Q25 source_module src.infrastructure.browser.page_objects.dashboard_page -> src.web_automation.pages.dashboard_page: 180 records
Q25 source_module src.infrastructure.browser.page_objects.login_page -> src.web_automation.pages.login_page: 21 records
Q25 source_module src.infrastructure.browser.page_objects.penjualan_page -> src.web_automation.pages.sales_page: 72 records
Q25 source_module src.application.services.transaction_prechecks (line only): 145 records
```

The last line means the prechecks module kept its name, but its `log_print` calls moved down, because Ruff re-sorted its import block. The page objects' docstrings also shift lines; those records are already counted under their module change.

## Rollback

Revert in reverse order: `b30d4a1` (guide links), `295e274` (strict list), `7074995` (docstrings), `c402040` (rename), `c748afa` (move), `4951dc1` (result types). Each commit passes the gate on its own.

## Open items

- **Owner review of R6.**
- **The customer loop still uses `Helpers` (F209)** until the later test plan updates `tests/contract/test_transaction_processor.py`.
- **Eight moved modules off the strict list (F210)** until a modernization task annotates them.
- **Missing contract tests** for the R6 old paths: part of the first item of the later test plan (Structure Q19).
- **R7 · Make the business workflow one folder** is next and needs its own approval.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
