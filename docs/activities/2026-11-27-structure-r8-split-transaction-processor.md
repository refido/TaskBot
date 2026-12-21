# Structure Phase R8 · Split the transaction processor by job (eighth and last R8 iteration)

- **What is true now.** `src/business_workflow/customer_transaction/transaction_processor.py` (861 lines) keeps the customer loop. Its logging and recording helpers moved word for word to the mixin `TransactionRecords`, and its calls into the services to the mixin `TransactionServiceSteps` ([F251](#f251--verified--methods-moved-word-for-word-and-are-the-same-code-at-run-time)). Branch `structure/r8-split-transaction-processor`, from `forge` at `1b550ce`. Waits for owner review.
- **Behavior.** Unchanged. The run-time comparison finds no difference, the project modules load in the same order ([F252](#f252--verified--the-same-modules-load-in-the-same-order)), and the golden master passes ([F254](#f254--verified--the-golden-master-passes)).
- **Tests.** No new failure ([F253](#f253--verified--no-new-test-failure-no-stand-in-loses-its-reach)). The split keeps every method that reads a name tests replace on this module in `transaction_processor.py`.

| Module | Holds | Lines |
| --- | --- | --- |
| [`transaction_processor.py`](../../src/business_workflow/customer_transaction/transaction_processor.py) | The two errors; `TransactionProcessor`: `process_all_niks`, `process_single_nik`, recording an unconfirmed sale, navigating, the sale-page helpers, building the three services | 714 |
| [`transaction_records.py`](../../src/business_workflow/customer_transaction/transaction_records.py) | `TransactionRecords`: logging outcomes and stages, workflow events and retries, failure screenshots, a failure after a confirmed sale | 148 |
| [`transaction_service_steps.py`](../../src/business_workflow/customer_transaction/transaction_service_steps.py) | `TransactionServiceSteps`: the rate-limiter waits, the prechecks, the puzzle, the session recovery calls | 88 |

## What stays, and why

- **Methods that read a replaced name.** Tests in `tests/contract/test_transaction_processor.py` replace 8 names on this module: `CekPenjualan`, `Dashboard`, `Helpers`, `Login`, `Penjualan`, `PuzzleSolver`, `log_print` and `solve_slider_with_puzzle`. The 7 methods that read them stay: `__init__`, `process_single_nik`, `_return_to_dashboard`, `_check_transaction_blocker`, `_read_customer_information`, `_get_precheck_service` and `_get_puzzle_service`. `_get_session_recovery_service` stays with the other two getters, and `_merge_customer_information` beside `_read_customer_information`, so building the page objects and services stays in one place.
- **The two errors.** Moving `OutOfSellableStockError` and `PuzzleSolveFailedError` would change their `__module__`. The last line of a traceback names the class with its module, and Structure Q24 allows only file paths and line numbers to change. The errors stay, and so do the two methods that raise them, `_record_unconfirmed_transaction` and `_navigate_to_transaction`; a mixin importing them would import this module in a cycle.
- **`process_single_nik` (380 lines).** It is one method. Splitting it would change its code and add traceback frames, which an R8 split without code change cannot do. See [Open items](#open-items).

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline forge..structure/r8-split-transaction-processor
git diff --stat forge structure/r8-split-transaction-processor -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the commits in [Rollback](#rollback) plus the docs commit, an empty diff, `260 files already formatted`, `All checks passed!`, `Success: no issues found in 257 source files` and `Summary: 0 issues in 0 files`. The verification folder is `structure-r8txn-6956ffaa` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` (`reference` = `forge` at `1b550ce`, `current` = `9591aea`).

## F251 · VERIFIED · Methods moved word for word and are the same code at run time

**Evidence.** `89ab0c4`: `original methods: 28 | methods after split: 28 | methods whose text changed: []`, as `{'TransactionProcessor': 12, 'TransactionRecords': 6, 'TransactionServiceSteps': 10}`. The run-time probe (bytecode, sorted constants, names, nested code, globals and evaluated annotations), `forge` against `9591aea`:

```text
MRO after:  ['TransactionProcessor', 'TransactionRecords', 'TransactionServiceSteps', 'object']
old path is new module: True
methods before: 28 | after: 28 | same names: True
methods with any difference: 0
```

`transaction_processor.py` has no `from __future__ import annotations`, so the mixins import the names their method annotations use at run time (Structure Q33), and the annotations evaluate to the same objects. Both mixins are on the strict list (`6d455f4`), like `transaction_processor.py`. The module no longer imports `Any` and `artifact_nik`, which only moved methods used; no code or test reads them through it.

## F252 · VERIFIED · The same modules load in the same order

**Claim.** The first version imported the mixins in the top import block. Their run-time annotation imports then loaded `src.shared.transaction_outcome` and the `src.puzzle_solving` package before `src.business_workflow.pacing.rate_limiter`, earlier than on `forge`. `9d1bf4d` imports the mixins after the other imports and the two errors, with a comment saying why; every module they import is loaded by then.

**Evidence.** `import_order.py` on both snapshots, the two new mixin modules left out:

```text
import src.business_workflow.customer_transaction.transaction_processor: same 95 modules in the same order
import src.orchestration.transaction_processor: same 98 modules in the same order
import src.business_workflow.operator_run.account_runner: same 8 modules in the same order
import main: same 110 modules in the same order
```

## F253 · VERIFIED · No new test failure; no stand-in loses its reach

**Evidence.** `suite.ps1`; the focused selection is every test file that uses the transaction processor, plus the import test:

| Stage | Focused | Full suite |
| --- | --- | --- |
| `reference` (`forge`) | `222 passed in 25.88s` | `55 failed, 1397 passed in 79.77s` |
| `current` (`9591aea`) | `222 passed in 23.75s` | `55 failed, 1397 passed in 65.05s` |

Full suite against `forge`: `same failing tests: True`, `new failures: [] | now passing: [] | message changed: []`. The 55 are the earlier R8 decisions (Structure Q32). In one of them, `test_network_diagnostics_log_only_sanitized_metadata_and_timing`, pytest lists the items of a set in another order, which differs per process; the lines are the same. The 55 on `forge` are also the same tests with the same messages as in the seventh iteration.

The diagnostic plugin of the second iteration, with the 8 replaced names, on the three test files that use the processor: `172 passed`, `affected tests: 0`. Neither mixin module reads any of the 8 names (`reads a replaced name: []` for both).

## F254 · VERIFIED · The golden master passes

**Evidence.** `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, `RAW PASS` for all 7 cases, the unchanged receipt and recovery lines (`DB failure then recovery: [quota, receipts, pending] [2, 0, 1] -> [3, 1, 0] ; second drain identical`). Logs (R5 script): `application.log` and console output equal in all 7 cases, all 1,549 JSON records equal. The allowed changes: 179 records now name `src.business_workflow.customer_transaction.transaction_records` (Q4), and 1 traceback frame in `transaction_processor.py` sits on another line (Q24).

## F255 · VERIFIED · Docstring, links and plan status

`efa85a7` updates the docstring of `transaction_processor.py`. `9591aea` retargets 5 guide links and 1 README link to the same line in the same method (`c3c841f` did so before `9d1bf4d` moved the lines again); `check_guide_links.ps1` printed `code links checked: 145, symbol not on its line: 0`. The **Status** line at the top of the project structure plan still described the second R8 iteration; the docs commit corrects it.

## Rollback

Revert `9591aea` and `c3c841f` (links), `9d1bf4d` (import placement), `efa85a7` (docstring), `6d455f4` (strict list) and `89ab0c4` (the mixins).

## Open items

- **Owner review.** With this iteration all seven modules of the R8 list are split.
- **`process_single_nik` (380 lines) stays one method.** Splitting it into steps would make the loop easier to read and test. It changes the code and adds traceback frames, so it needs its own decision and the reworked tests. Recommendation: add it to the test plan as a refactor after R8, with contract tests for the retry and recovery paths first.
- **Next phase:** R9 (read-only API), with its own approval.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
