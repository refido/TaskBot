# Structure Phase R8 · Split the prechecks service by job (third R8 iteration)

- **What is true now.** `src/business_workflow/customer_transaction/transaction_prechecks.py` (1,177 lines) is split by job. `TransactionPrechecksService` inherits two mixins and keeps `handle_pre_checks`, the state resolution and the customer-update steps (17 methods). The pop-up handlers and the stock and quota checks moved word for word ([F232](#f232--verified--the-split-moved-code-word-for-word-and-is-the-same-code-at-run-time)). Branch `structure/r8-split-prechecks`, stacked on the second R8 iteration (`structure/r8-dashboard-by-job`, `cd7a8ea`), which waits for owner review. Waits for owner review.
- **Behavior.** Unchanged. The golden master passes ([F234](#f234--verified--the-golden-master-passes-and-logs-change-only-where-q4-q24-and-q25-allow)). No test that passed before fails now: the 40 failures are the ones the second iteration recorded, with the same messages ([F233](#f233--verified--no-new-test-failure-the-40-are-already-failing-with-the-same-cause)).
- **No test patch is affected.** Tests replace only `BrowserPrecheckObserver` on this module, which `__init__` uses, and `__init__` stays.

| Module | Holds | Methods | Lines |
| --- | --- | --- | --- |
| [`transaction_prechecks.py`](../../src/business_workflow/customer_transaction/transaction_prechecks.py) | `TransactionPrechecksService`: `handle_pre_checks`, the state resolution, logging and the customer-update steps; `PrecheckObserver` | 17 | 651 |
| [`precheck_modal_handlers.py`](../../src/business_workflow/customer_transaction/precheck_modal_handlers.py) | `PrecheckModalHandlers`: what to do with each dashboard pop-up | 12 | 422 |
| [`transaction_blocker_checks.py`](../../src/business_workflow/customer_transaction/transaction_blocker_checks.py) | `TransactionBlockerChecks` (zero-stock and maximum-quota checks, skip recording) and `TransactionBlockerOutcome` | 6 | 207 |

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline cd7a8ea..structure/r8-split-prechecks
git diff --stat cd7a8ea structure/r8-split-prechecks -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the commits in [Rollback](#rollback) plus the docs commit, an empty diff, `244 files already formatted`, `All checks passed!`, `Success: no issues found in 241 source files` and `Summary: 0 issues in 0 files`.

Verification folders under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification`: `structure-r8prechecks-d1a23576` (`current` = the split, `6571981`) and `structure-r8prechecksfinal-6702d5d9` (`current` = final code); both compare with `reference` = `cd7a8ea`.

## F232 · VERIFIED · The split moved code word for word and is the same code at run time

**Evidence.** The generalized split script of the second iteration, configured with the service's attribute types (for the `TYPE_CHECKING` declarations) and its class attributes. Against the module before the split:

```text
original methods: 35 | methods after split: 35
methods whose text changed: []
{'TransactionPrechecksService': 17, 'PrecheckModalHandlers': 12, 'TransactionBlockerChecks': 6}
```

`TransactionBlockerOutcome`, a frozen dataclass that `check_transaction_blocker` builds, moved with the checks; its text is identical, and `transaction_prechecks.py` re-exports it (with a `# noqa: PLC0414` reason) because the old-path stand-in imports it.

The run-time probe, now also comparing the bytecode, constants and names of nested functions and comparing `frozenset` constants sorted (their printed order depends on per-process string hashing, which first showed up as false differences):

```text
MRO after:  ['TransactionPrechecksService', 'PrecheckModalHandlers', 'TransactionBlockerChecks', 'object']
old path is new module: True
methods before: 35 | after: 35 | same names: True
DIFFERS check_transaction_blocker globals ... 'TransactionBlockerOutcome': '...transaction_prechecks...' -> '...transaction_blocker_checks...'
methods with any difference: 1
```

The one difference is the moved dataclass, now found in the module that defines it. The final code against the tested split: `methods with any difference: 0`. The stricter probe also reran the second iteration's dashboard check: `methods with any difference: 0`.

The two new modules are on the strict list (`c2de2cb`); `mypy .` prints `Success: no issues found in 241 source files`.

Superseded in part by [F236](2026-11-27-structure-r8-split-reporter.md#f236--verified--annotations-evaluate-as-in-the-original-modules-supersedes-part-of-f223-f227-and-f232): the probe did not compare evaluated annotations, which differed.

## F233 · VERIFIED · No new test failure: the 40 are already failing with the same cause

**Evidence.** `suite.ps1`. The focused selection is the 12 test files that use the prechecks or the customer loop:

| Stage | Focused | Full suite |
| --- | --- | --- |
| `reference` (`cd7a8ea`, second iteration) | `21 failed, 622 passed in 40.34s` | second iteration: `40 failed, 1412 passed` |
| `current` (`6571981`) | `21 failed, 622 passed in 39.92s` | `40 failed, 1412 passed in 55.42s` |
| final (`structure-r8prechecksfinal-6702d5d9`, `fdab926`) | — | `40 failed, 1412 passed in 53.31s`, the same 40 tests |

Comparing the JUnit reports: `full now vs iteration-2 final: same tests: True | same messages: True` and `focused now vs focused baseline: same tests: True | same messages: True | count 21`. Under the agent rules (§5) these are already failing, with the cause recorded in [R8 second iteration F229](2026-11-27-structure-r8-dashboard-by-job.md#f229--verified--72-tests-lost-a-stand-in-40-of-them-fail-and-the-cause-is-proven-for-all). `git diff cd7a8ea HEAD -- tests uv.lock` prints nothing.

## F234 · VERIFIED · The golden master passes, and logs change only where Q4, Q24 and Q25 allow

**Evidence.** `structure-r8prechecks-d1a23576`: `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, `RAW PASS` for all 7 cases, the unchanged receipt and recovery lines, fault injections 6 times at each stage. Final folder (code bytecode-identical to `6571981`): the same `PASS` line and `RAW PASS` for all 7 cases; logs equal as below.

**Logs** (R5 script): `application.log` and console output equal in all 7 cases, all 1,549 JSON records equal; only `log_print` caller fields changed (Q25):

```text
Q25 source_module ...transaction_prechecks -> ...precheck_modal_handlers: 5 records
Q25 source_module ...transaction_prechecks -> ...transaction_blocker_checks: 1 records
Q25 source_module ...transaction_prechecks (line only): 139 records
```

**Docs.** `dc8d350` updates the module docstring; `fdab926` traces 14 guide and README links to the same line inside the same method in its new module (`check_guide_links.ps1`: 145 code links, 0 off their line).

## Rollback

Revert `fdab926` (links), `dc8d350` (docstring), `c2de2cb` (strict list) and `6571981` (the split).

## Open items

- **Owner review** of this iteration and of the second, which it is stacked on.
- **Next R8 iterations:** `transaction_report_coordinator.py`, `operator_store.py`, `puzzle_solver.py`, `interaction_diagnostics.py` and `transaction_processor.py`, each with a trace of the names tests replace on it first.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
