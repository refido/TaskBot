# Structure Phase R7 · Make the business workflow one folder

- **What is true now.** The business workflow lives in `src/business_workflow/`, as in the plan's target layout, with `service_interfaces.py` describing what it uses from the other services ([F215](#f215--verified--service_interfacespy-describes-four-dependencies-and-mypy-checks-them)). All seven R7 modules and the five new packages are on the mypy strict list ([F217](#f217--verified--all-r7-modules-are-strictly-typed-and-no-line-that-runs-changed)). Every old import path still works ([F216](#f216--verified--old-paths-return-the-moved-modules-and-no-export-turns-into-a-module)). Branch `structure/r7-business-workflow`, stacked on `types/r6-web-automation-annotations` (now at `5732812`, merged in), which also waits for owner review. Waits for owner review.
- **Behavior.** Unchanged. The golden master passed after the move and at the end ([F219](#f219--verified--the-golden-master-passes-and-logs-change-only-where-q4-q24-and-q25-allow)). All 1,452 tests pass, and no test changed ([F218](#f218--verified--all-1452-tests-pass-after-one-fix-and-no-test-changed)).
- **Found on the way.** The first move broke one name of an old package: after a later import of the old submodule, `src.application.use_cases.process_account` became a module instead of the function. Four existing tests caught it, and commit `9013742` restores the old binding ([F216](#f216--verified--old-paths-return-the-moved-modules-and-no-export-turns-into-a-module)). Fifty guide and README line anchors had drifted since R5; they are repaired ([F220](#f220--verified--50-drifted-line-anchors-are-repaired)).

| Today | Old path (still works until R10) |
| --- | --- |
| [`src/business_workflow/operator_run/`](../../src/business_workflow/operator_run/) `account_runner.py`, `process_account.py` | `src/application/services/account_runner.py`, `src/application/use_cases/process_account.py` |
| [`src/business_workflow/customer_transaction/`](../../src/business_workflow/customer_transaction/) `transaction_processor.py`, `transaction_prechecks.py` | `src/orchestration/transaction_processor.py`, `src/application/services/transaction_prechecks.py` |
| [`src/business_workflow/session_recovery/session_recovery.py`](../../src/business_workflow/session_recovery/session_recovery.py) | `src/application/services/session_recovery.py` |
| [`src/business_workflow/pacing/rate_limiter.py`](../../src/business_workflow/pacing/rate_limiter.py) | `src/web/rate_limiter.py` |
| [`src/business_workflow/service_interfaces.py`](../../src/business_workflow/service_interfaces.py) | new |

The old package files `src/orchestration/__init__.py`, `src/application/services/__init__.py` and `src/application/use_cases/__init__.py` stay and re-export their names. The session export (`src/application/use_cases/export_session.py`, `src/infrastructure/sessions/`) is not part of R7.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline 478e10b..structure/r7-business-workflow
git diff --stat 478e10b structure/r7-business-workflow -- tests uv.lock
Get-ChildItem src/business_workflow -Recurse -Filter *.py | Select-String -Pattern '^\s*(from|import) src\.(\w+)' | ForEach-Object { $_.Matches[0].Groups[2].Value } | Group-Object | ForEach-Object { "$($_.Count) src.$($_.Name)" }
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the R7 commits listed in [Rollback](#rollback), an empty diff, the six service counts in F214, `236 files already formatted`, `All checks passed!`, `Success: no issues found in 233 source files` and `Summary: 0 issues in 0 files`.

The verification folders under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` are listed in F219; the final one is `structure-r7final2-b631ac96` (`reference` = `93e8652`, `current` = `2515ed1`). The R7 baseline is the annotation branch's final run on the same code ([F213](2026-11-26-web-automation-strict-annotations.md#f213--verified--tests-and-golden-master-pass-and-logs-change-only-in-source_line)) plus the focused R7 tests on `reference`.

## F214 · VERIFIED · The move changed only import lines, and the workflow imports only allowed services

**Evidence.**

- Commit `dae30db` moves six files with `git mv` and leaves a stand-in at each old path. Compared with its original, `transaction_processor.py` changed 8 lines, `transaction_prechecks.py` 2 and `session_recovery.py` 2, all inside import blocks; the other three are unchanged. The importers (`main.py` and the three old package files) changed only import lines.
- `src/business_workflow` imports `src.web_automation` (17), `src.shared` (12), `src.puzzle_solving` (5), `src.business_workflow` (5), `src.reporting` (3) and `src.database` (2). The plan allows all of them. The two database imports are type-only, in `service_interfaces.py`.

**Load order.** `compare_load_order.py` (R6 F207) against `478e10b`: `import main` loads the same 65 modules in another order, plus three fewer. `main.py` used to import `process_account` through the `src.application.use_cases` package, whose `__init__` also loads the session export (`export_session.py`, `export_service.py`, `xhr_tracker.py`). Those three hold only definitions and one `datetime` constant at top level, and the reordered modules are the ones scanned in R6. `import src.application.services` no longer loads the reporter, because the rate limiter left `src/web/`, whose `__init__` loads it. Nothing observable changes.

## F215 · VERIFIED · service_interfaces.py describes four dependencies, and mypy checks them

**Claim.** The plan asks for typing Protocols that describe what the workflow uses from the other services, for calls that exist today, with no call changes. `ddb1a2d` adds four:

| Protocol | Today's implementation | Calls described |
| --- | --- | --- |
| `BrowserSessionHandle` | `PlaywrightSession` (web page automation) | `with`, `initialize_session()`, `require_page()` |
| `PuzzleSolving` | `PuzzleService` (puzzle solving) | `solve(nik)` |
| `ReportDelivery` | `DatabaseReportSyncer` (database) | `syncer(reporter)`, `syncer(reporter, rows)` |
| `RunReport` | `TransactionReporter` (reporting) | `write_files()`, `print_summary()` |

The account runner looks up `prepare_delivery`, `finish_delivery`, `close`, `configure_batch_sync` and `flush_pending_batches` with `getattr` and treats them as optional, so they are named in the docstrings but are not part of the Protocols.

**Evidence.** Importing the module loads only `src`, `src.business_workflow` and the module itself. A `TYPE_CHECKING`-only function assigns each implementation to its Protocol. Changing `PuzzleSolving.solve(nik: str)` to `nik: int` for a moment made mypy report `Incompatible types in assignment (expression has type "PuzzleService", variable has type "PuzzleSolving")`. With the real text, `mypy .` passes. No existing code was changed to use the Protocols.

## F216 · VERIFIED · Old paths return the moved modules, and no export turns into a module

**What went wrong first.** After the move, four parametrizations of `tests/contract/test_import_initialization.py::test_public_exports_and_identity_after_different_import_orders` failed (`[src.application]`, `[src.infrastructure.browser]`, `[src.orchestration]`, `[src.web.pages]`) at:

```text
    assert getattr(application, name) is canonical
AssertionError
```

They passed on the baseline. A reproduction showed `getattr(src.application, "process_account")` returning a module. The old package `src.application.use_cases` exports the function `process_account`, which has the same name as its submodule. Its `__init__` used to import the old submodule first and then bind the name to the function. After the move it imported from the new path, so the old submodule was not loaded; a later `import src.application.use_cases.process_account` made Python bind the package attribute to that module. Code using the old path could have received a module instead of the function, so this was a behavior change, not a test problem.

**Fix.** Commit `9013742` makes that one `__init__` import through the old submodule path again, with a comment explaining why. A scan of every `__init__.py` under `src` for exported names equal to a submodule name found only this case. The `src/web/pages` hits were case-insensitive file-name matches (`Dashboard` and `dashboard.py`), which Python does not confuse.

**Evidence.** A fresh-process check on the final snapshot printed:

```text
old path is new module: 6 of 6
old package exports that are the moved objects: 12
src.application lazy exports: none is a module
after importing every submodule: lazy exports still not modules | files loaded: 477 | files with more than one module object: 0
```

## F217 · VERIFIED · All R7 modules are strictly typed, and no line that runs changed

**Claim.** With the R7 modules listed, mypy reported `Found 10 errors in 4 files`. Following the owner's request to fix strict-mode errors instead of deferring them, `088d4eb` adds the missing annotations, `3095747` lists 17 modules (the five new packages, the six moved modules and the six stand-ins), and `2515ed1` corrects two of the annotations (below). `service_interfaces.py` joined with `ddb1a2d`.

**Evidence.** The final changes, from `git diff -U0`:

- **Prechecks:** `page: Page`; the five optional page and dialog parameters typed as their classes `| None = None`; `parse_nik_func: Callable[[str], NIKResult]`; `-> str | None` on two probe helpers. `Page` and `NIKResult` are imported under `TYPE_CHECKING`.
- **Customer loop:** `**fields: Any` on `_log_transaction_stage`, with `Any` imported under `TYPE_CHECKING`.
- **`process_account`:** the parameter `account_runner` is typed with `_AccountRun`, a `TYPE_CHECKING`-only Protocol for the one call it makes (`run(config) -> tuple[str, bool]`). Compared with its pre-R7 original, only the docstring, the type-only import block and the `def` line differ; `return account_runner.run(config)` is unchanged.
- **Session recovery:** `page`, `dashboard` and `login` are typed `Any`, like `config: Any` beside them. Concrete types made mypy report errors in `tests/unit/test_session_recovery.py`, which passes duck-typed fakes, and `Page.wait_for_load_state` needs a narrower type than the existing `load_state: str`. Fixing either would change a test or a signature, which the agent rules forbid. These three and `**fields: Any` are the new `Any` uses in this phase.

`mypy .` prints `Success: no issues found in 233 source files`.

**The correction.** `088d4eb` first typed `process_account` by assigning the runner's result to a typed local. The first final golden master (`structure-r7final-2e713885`, `current` = `9013742`) then showed one JSON and one console traceback whose code line changed from `return account_runner.run(config)` to `account_result: tuple[str, bool] = account_runner.run(config)`. Structure Q24 allows only file paths and line numbers to change, so `2515ed1` moves the typing to the `def` line. The same pattern had been used in the precheck observer on the annotation branch; it is reverted there ([F221](2026-11-26-web-automation-strict-annotations.md#f221--verified--the-precheck-observer-is-restored-and-stays-off-the-strict-list)) and merged into this branch (`963a7f4`, `f2ef15d`).

**Docstrings.** Commit `2b79cee` gives the six moved modules a docstring that says what each is for and who calls it, checked against the call sites (for example, the customer loop in `transaction_processor.py` builds the prechecks service once and calls it for each customer).

Superseded in part by [F237](2026-11-27-structure-r8-split-reporter.md#f237--verified--five-annotations-from-r4-r6-and-r7-evaluate-again-supersedes-part-of-f212-and-f217): two of these annotations could not be evaluated at run time.

## F218 · VERIFIED · All 1,452 tests pass after one fix, and no test changed

**Evidence.** `suite.ps1`. The focused selection is the 17 test files that use the moved modules, `main` or the old package paths:

| Stage | Folder | Revision | Focused | Full suite |
| --- | --- | --- | --- | --- |
| Baseline | `structure-r7final-2e713885` (`reference`) | `478e10b` | `840 passed in 28.45s` | annotations: `1452 passed in 52.56s` |
| First run after the move | `structure-r7final-2e713885` | `f4a5363` | `4 failed, 836 passed in 27.87s` | `4 failed, 1448 passed in 52.94s` |
| After the binding fix | `structure-r7final-2e713885` | `9013742` | `840 passed in 27.92s` | `1452 passed in 52.65s` |
| Baseline, corrected annotation branch | `structure-r7final2-b631ac96` (`reference`) | `93e8652` | `840 passed in 25.39s` | `1452 passed in 53.11s` (`types-r6b-41a24c28`) |
| Final | `structure-r7final2-b631ac96` | `2515ed1` | `840 passed in 26.16s` | `1452 passed in 49.89s` |

The four failures are the ones in F216, with the same cause in both runs; the logs are kept as `r7-final-*-before-fix.*`. They were newly failing, their cause was a real behavior change, and the fix was in the code, so no test was changed or deferred. `git diff 478e10b HEAD -- tests uv.lock` prints nothing.

The plan's "an uncertain result never causes a second sale attempt" is covered by the contract tests `test_unconfirmed_sale_never_completes_or_retries` and `test_confirmation_error_is_recorded_without_resubmission`, both in the focused selection.

## F219 · VERIFIED · The golden master passes, and logs change only where Q4, Q24 and Q25 allow

**Evidence.**

| Folder | `reference` | `current` | Result |
| --- | --- | --- | --- |
| `structure-r7move-a7ad9e39` | `478e10b` | `dae30db` (move) | `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, `RAW PASS` for all 7 cases |
| `structure-r7final-2e713885` | `478e10b` | `9013742` | `PASS 7 pairs, …`; one traceback code line changed (F217), so not accepted |
| `structure-r7final2-b631ac96` | `93e8652` | `2515ed1` (final) | `PASS 7 pairs, …`, 5 minutes, `RAW PASS` for all 7 cases |

Every run also printed the unchanged receipt line and `DB failure then recovery: [quota, receipts, pending] [2, 0, 1] -> [3, 1, 0] ; second drain identical`, and the fault injections fired 6 times at each of the three stages. The golden master runs the ordinary sale, the customer update, the skips, the stock stop, file and database failures and the recovery in the local dummy shop, and compares outcomes, quota changes and receipts.

**Logs** in the final run, with the R5 script (Q4 fields, Q24 frame paths and lines and Q25 `log_print` caller fields set aside; code lines, exceptions and frame order compared): `application.log` equal in all 7 cases, all 1,549 JSON records equal, and the console output equal in 6 cases and, in the 7th (`permanent`), equal except frame paths and lines. The move run shows the same.

```text
Q4 module name src.application.services.account_runner -> src.business_workflow.operator_run.account_runner: 16 records
Q4 module name src.orchestration.transaction_processor -> src.business_workflow.customer_transaction.transaction_processor: 183 records
Q25 source_module src.application.services.transaction_prechecks -> src.business_workflow.customer_transaction.transaction_prechecks: 145 records
Q25 source_module main (line only): 12 records
Q24 frames: main.py (other line), account_runner.py, process_account.py, transaction_processor.py (new paths)
```

`main.py` records and frames moved lines because its import block changed.

## F220 · VERIFIED · 50 drifted line anchors are repaired

**Claim.** The R0 link checker (`check_guide_links.ps1`, every `[`symbol`](path#L<n>)` link must point at a line that holds its symbol) found 44 guide anchors off their line. Causes: R6 and R7 changed import blocks in files that did not move (for example `main.py`, eight lines), so the per-phase remapping skipped them; the annotation commits changed line counts; and the R5 docstring edit lengthened `report_syncer.py` by one line. Six README anchors into the prechecks and the customer loop had the same drift and were already inside the handlers at R5.

**Evidence.** Commit `f4a5363` moves each anchor to the nearest line that holds its symbol. Three matches were wrong, because the short symbol also appeared elsewhere (`self.reporter.skip`, `LANJUTKAN`, `Update`); they were set by hand. After the fix the checker printed:

```text
relative link targets checked: 164, missing: 0
code links checked: 145, symbol not on its line: 0
doc anchors checked: 13, heading not found: 0
```

Later phases should run the checker after every change to `src`, not only after moves.

## Rollback

Revert in reverse order: `2515ed1` (typing correction), `f2ef15d` and `963a7f4` (merges of the annotation branch), `9013742` (package binding fix), `f4a5363` (anchor repair), `c1cb198` (guide links), `3095747` (strict list), `088d4eb` (annotations), `2b79cee` (docstrings), `ddb1a2d` (service interfaces), `dae30db` (move). Do not revert `dae30db` without `9013742`.

## Open items

- **Approved.** The owner approved R7, and with it the annotation branch, on 2026-11-27; both were merged into `forge`.
- **Four new `Any` annotations (F217)**, kept until a test plan allows typed fakes for the session recovery.
- **Missing contract tests** for the R7 old paths and the `process_account` binding: part of the first item of the later test plan (Structure Q19).
- **R8 · Split the largest modules** is next and needs its own approval.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
