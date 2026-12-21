# Structure Phase R8 · Split the dashboard page by job (first R8 iteration)

- **What is true now.** `src/web_automation/pages/dashboard_page.py` (2,164 lines) is split into four modules by job. `Dashboard` inherits two mixins and keeps 44 methods; 28 precheck pop-up methods and 12 interaction debug probes moved word for word; the shop texts and outcome types moved to their own module ([F222](#f222--verified--the-split-moved-code-word-for-word)). Branch `structure/r8-split-dashboard-page`, from `forge` at `7c80fb4`. Waits for owner review.
- **Behavior.** Unchanged. Every `Dashboard` method has the same bytecode, constants, names and global-name resolution as before ([F223](#f223--verified--at-run-time-every-method-is-the-same-code-reading-the-same-objects)). All 1,452 tests pass, and no test changed ([F225](#f225--verified--all-1452-tests-pass-and-no-test-changed)). The golden master passes ([F226](#f226--verified--the-golden-master-passes-and-logs-change-only-where-q4-q24-and-q25-allow)).
- **What decided the split.** Five test files replace `expect` or `log_print` on the dashboard module. A moved method would read those names from its new module, and the replacement would no longer reach it. Tracing those tests fixed which 13 methods must stay ([F224](#f224--verified--every-method-a-test-patches-expect-or-log_print-for-stays-in-dashboard_pagepy)).

| Module | Holds | Lines |
| --- | --- | --- |
| [`dashboard_page.py`](../../src/web_automation/pages/dashboard_page.py) | `Dashboard`: locators, stock and profile, customer entry and `catat_penjualan`, the customer type, the customer-data prompts and the NIB reminder | 1,575 |
| [`dashboard_precheck_dialogs.py`](../../src/web_automation/pages/dashboard_precheck_dialogs.py) | `DashboardPrecheckDialogs`: read and close the not-registered, registration-limit, under-17, failed-puzzle, invalid-customer-number, unusual-transaction, cannot-transact, fraud and customer-number-mismatch pop-ups | 481 |
| [`dashboard_interaction_debug.py`](../../src/web_automation/pages/dashboard_interaction_debug.py) | `DashboardInteractionDebug`: the optional interaction debug probes | 192 |
| [`dashboard_texts.py`](../../src/web_automation/pages/dashboard_texts.py) | Shop texts, patterns, timing constants and outcome types | 114 |

`dashboard_page.py` stays the largest module: its `__init__` alone holds 402 lines of locators, and the customer-type and NIB methods must stay because of the test patches (F224). Splitting those further is a later R8 iteration or needs the later test plan.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline forge..structure/r8-split-dashboard-page
git diff --stat forge structure/r8-split-dashboard-page -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the four R8 commits in [Rollback](#rollback) plus the docs commit, an empty diff, `239 files already formatted`, `All checks passed!`, `Success: no issues found in 236 source files` and `Summary: 0 issues in 0 files`.

The verification folder is `structure-r8dashboard-103bd8e2` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` (`reference` = `forge` `7c80fb4`, `current` = `852f8fc`); the traces are in `structure-r8-trace`. The scripts named below are kept with the session's scratch files; their logic is described in each finding.

## F222 · VERIFIED · The split moved code word for word

**Claim.** Commit `92f5461` moves the module-level block between the imports and `class Dashboard` (32 texts, patterns, timing constants and outcome types) to `dashboard_texts.py`, and 40 methods to two mixin classes. Each moved method keeps its decorators, its text and the comment lines directly above it, in the original order.

**Evidence.** A script compared, for each of the 84 methods of the original `Dashboard` (`forge`), its text with the same method in whichever new class defines it:

```text
original methods: 84 | methods after split: 84
methods whose text changed: []
{'Dashboard': 44, 'DashboardPrecheckDialogs': 28, 'DashboardInteractionDebug': 12}
constants block found word for word in dashboard_texts.py: True
```

**Other changes in the commit.**

- `class Dashboard(BasePage)` became `class Dashboard(DashboardPrecheckDialogs, DashboardInteractionDebug, BasePage)`. Both mixins are based on `BasePage` and define no `__init__`, so `Dashboard.__init__` and its `super().__init__(page)` reach `BasePage.__init__` as before.
- Each mixin declares, inside an `if TYPE_CHECKING:` block in its class body, the `Dashboard` locators it uses (9 and 30) and the `Dashboard` methods it calls (`_is_visible`, and in the dialogs also `_read_simple_warning_modal_reason_if_present` and `reset_nik_input_or_return_to_dashboard`), copied from their real signatures. That block does not run, so it adds nothing at run time; mypy checks the declarations against `Dashboard`.
- `dashboard_page.py` imports the 24 texts it uses, and re-exports six names that other code reads through it: the five outcome types the old-path stand-in imports, and `_PERBARUI_DATA_NIB_PELANGGAN_MESSAGE`, which `tests/unit/test_page_objects.py` reads. Each re-export has a `# noqa: PLC0414` with its reason, as in `main.py`. Ruff's safe fix removed two imports the remaining code no longer uses (`Callable`, `get_page_diagnostics`). The registration-limit text constants `_REGISTRATION_REQUEST_LIMITED_MODAL_TITLE_TEXT` and `_REGISTRATION_REQUEST_LIMITED_MESSAGE_TEXT` are no longer names of `dashboard_page`; a scan of `src`, `tests` and the golden-master harness found no reader of them there.

The mixin pattern was checked first on a small example with `mypy --strict`: `Success: no issues found in 1 source file`.

## F223 · VERIFIED · At run time, every method is the same code reading the same objects

**Claim.** Text equality is not enough: a moved method now looks up its global names in its new module. Each lookup must find the same object.

**Evidence.** A probe imported `Dashboard` in a fresh process on each snapshot and, for every function reachable from it, recorded the bytecode, the names, the constants and, for every `LOAD_GLOBAL`, what the name resolves to in the function's own module:

```text
MRO before: ['Dashboard', 'BasePage', 'object']
MRO after:  ['Dashboard', 'DashboardPrecheckDialogs', 'DashboardInteractionDebug', 'BasePage', 'object']
old path is new module: True
methods before: 89 | after: 89 | same names: True
methods with any difference: 0
```

Method names stay unique across the classes, so every `self.` lookup finds the same function. Python 3.14 tracebacks print the function name, not its class: a traceback through a mixin method shows `in probe` (checked on a small example), so tracebacks change only in file path and line (Structure Q24). The loguru `function` field is also the plain name. No test or source file reads `Dashboard.__dict__`, `__mro__`, `__bases__` or `__qualname__`.

Superseded in part by [F236](2026-11-27-structure-r8-split-reporter.md#f236--verified--annotations-evaluate-as-in-the-original-modules-supersedes-part-of-f223-f227-and-f232): the probe did not compare evaluated annotations, which differed.

## F224 · VERIFIED · Every method a test patches expect or log_print for stays in dashboard_page.py

**Claim.** An `ast` scan of the test files that import the dashboard module found module-level replacements of only two names:

| Test file | Replaces on `dashboard_page` |
| --- | --- |
| `tests/unit/test_customer_data_close_wrapper.py` | `expect`, `log_print` (and asserts on the collected log lines) |
| `tests/unit/test_customer_type_modal.py` | `expect`, `log_print` |
| `tests/unit/test_dashboard_nib.py` | `expect`, `log_print` |
| `tests/unit/test_page_objects.py` | `expect` |
| `tests/unit/test_simple_warning_modal.py` | `log_print` |

A method that uses one of these names and moves to another module would read that module's `expect` or `log_print`, and the test's replacement would no longer reach it ([F135](../plans/2026-11-25-plan-project-structure.md#f135--verified--tests-swap-out-names-on-the-module-that-uses-them)).

**Evidence.** A profiler hook recorded which `dashboard_page.py` functions each of these files runs on `forge`. A method had to stay if it uses `expect` and a file replacing `expect` runs it, or uses `log_print` and a file replacing `log_print` runs it. That gave 13 methods: `catat_penjualan`, `select_jenis_pelanggan_if_needed`, `select_jenis_pelanggan`, `_find_customer_type_choice`, `_customer_type_modal_component`, `detect_perbarui_data_pelanggan_if_needed`, `detect_perbarui_data_nib_pelanggan_if_needed`, `attempt_continue_perbarui_data_nib_pelanggan`, `_dismiss_nib_tutup_with_confirmation`, `reset_nik_input_or_return_to_dashboard`, `ensure_on_dashboard`, `_read_simple_warning_modal_reason_if_present` and `close_perbarui_data_pelanggan_if_needed`. None of them moved. The same trace on the split code printed `every must-stay method that ran before still runs from dashboard_page.py: True`; four files run exactly the same `dashboard_page.py` functions as before minus the moved ones, and the fifth (`test_simple_warning_modal.py`) still runs `_read_simple_warning_modal_reason_if_present` there (its other two entries before were the module and class bodies, recorded only when the module is first imported).

## F225 · VERIFIED · All 1,452 tests pass, and no test changed

**Evidence.** `suite.ps1` in `structure-r8dashboard-103bd8e2`. The focused selection is the 20 test files that use the dashboard, the prechecks, the customer loop or the session export:

| Stage | Focused | Full suite |
| --- | --- | --- |
| `reference` (`forge`, `7c80fb4`) | `889 passed in 63.03s` | `1452 passed in 53.18s` |
| `current` (`852f8fc`) | `889 passed in 39.87s` | `1452 passed in 51.89s` |

No test failed, so the temporary pytest exception was not used. `git diff forge HEAD -- tests uv.lock` prints nothing.

**Strict list and docstrings.** Commit `9e79c16` adds the three new modules to the strict list (`dashboard_page.py` was already on it); `mypy .` prints `Success: no issues found in 236 source files`. Each new module and mixin class has a docstring that says what it holds and who uses it; `dbfd08c` updates the docstring of `dashboard_page.py`.

**Guide links.** `852f8fc` points 12 glossary links at the texts and the moved dialog method in their new files, maps 8 links into `dashboard_page.py` with difflib to the same source line, and sets the class link to the new class line. `check_guide_links.ps1` printed `code links checked: 145, symbol not on its line: 0`.

## F226 · VERIFIED · The golden master passes, and logs change only where Q4, Q24 and Q25 allow

**Evidence.** The pair harness in `structure-r8dashboard-103bd8e2` (`reference` = `7c80fb4`, `current` = `852f8fc`) printed `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures` in 5 minutes, `RAW PASS` for all 7 cases, the unchanged receipt and recovery lines, and fault injections 6 times at each of the three stages.

**Logs** (the R5 script, which sets aside the Q4 fields, Q24 frame paths and lines and the Q25 `log_print` caller fields, and compares everything else, including traceback code lines): `application.log` and the console output equal in all 7 cases, all 1,549 JSON records equal. The only allowed change:

```text
Q25 source_module src.web_automation.pages.dashboard_page (line only): 180 records
```

The dashboard's `log_print` calls moved up, because the methods above them left the module. No golden-master case reaches a moved method's log call, so no record names a new module.

## Rollback

Revert `852f8fc` (guide links), `dbfd08c` (docstring), `9e79c16` (strict list) and `92f5461` (the split). The split is one commit, so reverting it restores the original module.

## Open items

- **Owner review of this R8 iteration.**
- **Next R8 iterations**, one module per iteration: `transaction_prechecks.py` (about 1,170 lines), `transaction_report_coordinator.py`, `operator_store.py`, `puzzle_solver.py`, `interaction_diagnostics.py` and `transaction_processor.py`. Each needs the same trace of test patches first.
- **`dashboard_page.py` is still 1,575 lines.** The rest of the customer-type and NIB methods can move only when the tests stop replacing `expect` and `log_print` on this module, which belongs to the later test plan.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
