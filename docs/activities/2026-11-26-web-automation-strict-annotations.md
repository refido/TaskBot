# Strict typing for the last eight web automation modules

- **What is true now.** Seven of the eight modules that Phase R6 left off the mypy strict list are annotated and on the list. The precheck observer stays off: it cannot be typed strictly without changing a line a traceback prints ([F221](#f221--verified--the-precheck-observer-is-restored-and-stays-off-the-strict-list), supersedes part of F212). Branch `types/r6-web-automation-annotations`, from `forge` at `4dcb8f9` (R6 merged). Requested by the owner on 2026-11-26 before Phase R7. Waits for owner review.
- **Behavior.** Unchanged. All 1,452 tests pass, and the golden master passes, at the final revision too ([F221](#f221--verified--the-precheck-observer-is-restored-and-stays-off-the-strict-list)).
- **Modules.** `dialogs/customer_type_modal.py`, `dialogs/simple_warning_modal.py`, `dialogs/update_confirmation_modal.py`, `dialogs/update_required_modal.py`, `dialogs/update_success_modal.py`, `page_observation/precheck_observer.py`, `pages/dashboard_page.py` and `pages/sales_page.py`, all under `src/web_automation/`.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline forge..types/r6-web-automation-annotations
git diff --stat forge types/r6-web-automation-annotations -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
```

Expected: the commits listed in [Rollback](#rollback), an empty diff, `224 files already formatted`, `All checks passed!` and `Success: no issues found in 221 source files`. The verification folders under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` compare `reference` = `forge` (`4dcb8f9`) with `current`: `types-r6-e81de4f5` (`current` = `e80a512`, first run) and `types-r6b-41a24c28` (`current` = `93e8652`, final).

## F212 · VERIFIED · The 29 strict-mode errors are fixed with annotations only

**Claim.** With the eight modules listed, R6 recorded `Found 29 errors in 8 files` ([R6 F210](2026-11-26-structure-r6-web-automation.md#f210--verified--all-1452-existing-tests-pass-before-and-after-and-no-test-changed)). Commit `4f3d5d7` fixes them, and `e80a512` adds the eight modules to the strict list. `mypy .` then printed `Success: no issues found in 221 source files`.

**What changed**, from `git diff -U0` of `4f3d5d7`:

- **Return types:** `-> Locator` on the dialogs' `_dialog` and `_button` helpers and on the dashboard's `_customer_entry_outcome_locator` and `_precheck_modal_locator`; `-> dict[str, Callable[[], bool]]` on `_debug_interaction_state_probes`, the type that `poll_state_changes` takes.
- **Parameter types:** `Locator` and `Locator | None = None` for the warning-modal arguments, `_dismiss_simple_warning_modal`, `_is_visible` and `_read_customer_information_value`. In `customer_type_modal.py`, `expect_locator: Callable` became `Callable[[Locator], LocatorAssertions]`, which matches Playwright's `expect` passed by the dashboard.
- **Imports:** `Locator` and `LocatorAssertions` are imported under `if TYPE_CHECKING:` where the module did not import them already, as the agent rules require.
- **The precheck observer.** Its three methods return values from duck-typed dashboards typed `Any` (the code also accepts test doubles). Instead of `cast()`, each result is first assigned to a typed local variable, for example:

```python
            visible_entry: str | None = snapshot()
            return visible_entry
```

The same calls run in the same order, with the same exception handling, so the returned values are the same.

**Why runtime is unchanged.** No default value, call or branch changed. Python 3.14 does not evaluate annotations unless code reads them, and `git grep` finds no `get_type_hints`, `__annotations__`, `inspect.signature` or `annotationlib` in `src`, `tests`, `main.py` or `scripts`. No new `Any`, `cast()` or suppression was added.

Superseded in part by [F237](2026-11-27-structure-r8-split-reporter.md#f237--verified--five-annotations-from-r4-r6-and-r7-evaluate-again-supersedes-part-of-f212-and-f217): tests do read signatures at run time.

Superseded in part by [F221](#f221--verified--the-precheck-observer-is-restored-and-stays-off-the-strict-list): the precheck observer change is reverted.

## F213 · VERIFIED · Tests and golden master pass, and logs change only in source_line

**Evidence.** `suite.ps1` in `types-r6-e81de4f5`. The focused selection is the 22 test files that use the eight modules, the page objects or the prechecks:

| Stage | Focused | Full suite |
| --- | --- | --- |
| Baseline (`reference`, `4dcb8f9`) | `913 passed in 49.95s` | R6 final: `1452 passed in 51.79s` |
| After (`current`, `e80a512`) | `913 passed in 48.57s` | `1452 passed in 52.56s` |

Golden master: `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, 5 minutes, `RAW PASS` for all 7 cases, the unchanged receipt and recovery lines, and fault injections 6 times at each of the three stages.

**Logs** (the R5 script): `application.log` and the console output are equal in all 7 cases, and all 1,549 JSON records match. Two modules' `log_print` records moved down, because the new import lines shift their code (Structure Q25 allows `extra.source_line` to change):

```text
Q25 source_module src.web_automation.dialogs.customer_type_modal (line only): 60 records
Q25 source_module src.web_automation.pages.sales_page (line only): 72 records
```

## F221 · VERIFIED · The precheck observer is restored and stays off the strict list

Supersedes the precheck-observer part of [F212](#f212--verified--the-29-strict-mode-errors-are-fixed-with-annotations-only). Recorded on 2026-11-27.

**Claim.** F212 said the observer's typed locals return the same values. That is true, but they changed the lines that run its calls, for example `return snapshot()` became `visible_entry: str | None = snapshot()`. A traceback through the observer would then print a different code line, and Structure Q24 allows only file paths and line numbers to change. No golden-master traceback passes through the observer, so F213's comparison could not show it. The same pattern in R7 did show it ([R7 F219](2026-11-27-structure-r7-business-workflow.md#f219--verified--the-golden-master-passes-and-logs-change-only-where-q4-q24-and-q25-allow)).

**What was tried.** Declaring the locals' types on their own lines leaves the running lines unchanged, but mypy still reported `precheck_observer.py:23: error: Returning Any from function declared to return "str | None"  [no-any-return]`: `getattr(dashboard, "get_visible_customer_entry", None)` returns `Any | None`, which narrows the declared type back to `Any`. Removing the error needs a change to the `return snapshot()` line, or a suppression comment on it, which also changes the printed line. That line runs on every customer check, and the real dashboard method can raise. Under the agent rules (§5, only fix through changing behavior → stop), the module stays off the strict list.

**Evidence.** Commit `93e8652` restores the observer to its `forge` text (`git diff --quiet forge -- src/web_automation/page_observation/precheck_observer.py` succeeds) and removes it from the strict list; `mypy .` prints `Success: no issues found in 221 source files`. The other annotations of `4f3d5d7` change only `def` lines and type-only imports, which a traceback does not print. Rerun in `types-r6b-41a24c28` (`current` = `93e8652`): focused `913 passed in 46.90s`, full `1452 passed in 53.11s`, golden master `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures` with `RAW PASS` for all 7 cases and the same fault counts. Logs: `application.log` and the console output equal in all 7 cases, all 1,549 JSON records equal, and the same two `source_line` shifts as in F213.

## Rollback

Revert `93e8652` (observer restored), `e80a512` (strict list), then `4f3d5d7` (annotations).

## Open items

- **Approved.** The owner approved this branch with R7 on 2026-11-27, and it was merged into `forge`.
- **The precheck observer stays off the strict list (F221).** The owner chose to keep it unchanged and type it in the test plan, once the tests use typed fakes ([Structure Q31](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions)).

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
