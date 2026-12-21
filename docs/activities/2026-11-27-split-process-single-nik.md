# Split `process_single_nik` into steps (follow-up of R8, Structure Q34 and Q35)

- **What is true now.** [`TransactionProcessor.process_single_nik`](../../src/business_workflow/customer_transaction/transaction_processor.py#L192) is a 46-line retry loop. It calls named steps for one attempt, the error policy, the confirmation and the recovery after a skip. One customer's state is a typed record, `_CustomerRun`. The longest new method is 62 lines. The split was approved by the owner on 2026-11-29. It merged into `forge` on 2026-11-27 (`dd05657`). [Owner decision](../plans/2026-11-26-plan-owner-questions-and-answers.md)
- **Behavior.** Unchanged for every path. The 32 contract tests of the 15 paths pass before and after; the full suite fails the same 55 tests; the golden master passes ([F263](#f263--verified--tests-golden-master-and-logs)).
- **What changes, as Structure Q34 allows** (every change is listed in [F264](#f264--verified--every-observable-change-structure-q34)):
  - the `function` field of 7 kinds of log record;
  - the frames of logged tracebacks;
  - the traceback text stored in the `error` field of error rows, which gains one or two frames. Statuses, reasons, error labels and all other fields are equal.
- **Plan.** [Follow-up plan](../plans/2026-11-27-plan-split-process-single-nik.md), approved in [Structure Q34 and Q35](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions).

| Method | Lines | What it does |
| --- | --- | --- |
| `process_single_nik` | 46 | The guard against a second submission, the retry loop, the out-of-stock stop, and the dispatch of the attempt's result |
| `_run_attempt` | 53 | Session probes, rate-limit wait, navigation, the prechecks |
| `_prepare_restart_after_update` | 20 | The one restart after a customer update; a second request raises `CustomerUpdateLoopError` |
| `_submit_sale` | 62 | The sale page: both blocker checks around **Cek Pesanan**, **Proses Penjualan**, the puzzle |
| `_handle_attempt_error` | 17 | The error policy, in the order of the old `except` chain |
| `_end_after_customer_update_failure`, `_end_after_puzzle_failure` | 18, 21 | The two terminal errors |
| `_retry_after_session_expiry`, `_retry_after_error` | 30, 35 | The two bounded retries |
| `_report_error` | 18 | The error row with the attempt's puzzle and customer fields (was written out three times) |
| `_confirm_sale`, `_finish_confirmed_sale` | 38, 52 | Reading the sale result once, after the loop; completing a confirmed sale |
| `_recover_after_recorded_skip` | 15 | The recovery after a skip that needs it, outside the loop |

`_CustomerRun`, `_AttemptEnd` (skipped, recover after skip, restart) and `_SubmittedSale` are module-level records in the same file. All steps stay in `transaction_processor.py`, so the tests that replace `Penjualan` and `CekPenjualan` on this module keep reaching them. The module grew from 714 to 822 lines, from the new signatures, docstrings and records. It stays on the mypy strict list.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline docs/usage-guide-after-r9..refactor/split-process-single-nik
git diff --stat docs/usage-guide-after-r9 refactor/split-process-single-nik
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected:

- **Commits:** the commits in [Rollback](#rollback) plus the docs commit.
- **Diff:** only `transaction_processor.py`, `tests/contract/test_process_single_nik_paths.py`, the guide, the README and docs.
- **Checks:** `264 files already formatted`, `All checks passed!`, `Success: no issues found in 261 source files` and `Summary: 0 issues in 0 files`.

The verification folder is `split-nik-e0e82073` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification`:

- `reference` is the code before the split (`8082d63`).
- `current-60db6e2` is the split code, on which the golden master ran.
- `current` is the final commit.
- `step.ps1 <label>` exports `HEAD` and runs the gate tests; `revisions.txt` lists every step.

## F262 · VERIFIED · The contract tests pin every path before the split, and catch mistakes

**Claim.** [`tests/contract/test_process_single_nik_paths.py`](../../tests/contract/test_process_single_nik_paths.py) covers the 15 paths of the plan in 32 tests. They run the real method and replace only the page objects, the reporter, the limiter and the helpers that call the services. Those helper names do not change in the split, so the same tests gate every step. Each test asserts one ordered trace of the calls and the log event names. The tests fill the plan's two gaps: a failed customer update, and a failed quota checkpoint. They also assert the rewritten `missing_success_evidence` reason.

**Evidence.**

- **On the unchanged method** (`8082d63`): `31 passed`. Every expectation was written from reading the code and none had to be corrected.
- **Mutation check on the original method** (`mutate_process_single_nik.py`): 10 deliberate mistakes, each caught by 1 to 4 tests (`mutations: 10 | not caught: []`). They include reordering the `except` clauses, a third general retry, forgetting the confirmed customer, and counting a completion without evidence as confirmed.
- **Mutation check on the split method** (`mutate_split_nik.py`): 6 mistakes. One was not caught at first: dropping the per-attempt reset of the puzzle result.

  That mistake matters. If an attempt records an unsolved puzzle and then fails before raising the puzzle error, it is retried, and a later error row would carry `puzzle_solved=False`. The reporter would then file the row as a failed puzzle instead of an error. `936d3f7` adds a test that pins this. It passes on the method before and after the split (`32 passed` on both), and with it both mutation checks catch every mistake (`mutations: 6 | not caught: []`, `mutations: 10 | not caught: []`).

## F263 · VERIFIED · Tests, golden master and logs

**Evidence.**

- **Each step.** `step.ps1` after each of the four refactor commits: `224 passed`. The selection is the new path tests, `test_transaction_processor.py`, `test_run_outcomes.py`, `test_account_runner.py` and the import test.
- **Full suite.** On the code before and after: `55 failed, 1443 passed`, `same failing tests: True`, `new failures: [] | now passing: [] | message changed: []`. In one of the 55, pytest lists the items of a set in another order. On the final commit (`2f03d05`): `225 passed` for the selection and `55 failed, 1444 passed` for the full suite, with the same failing tests and the added test passing.
- **Golden master** (code before the split against `60db6e2`): `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, `RAW PASS` for all 7 cases, and the unchanged receipt and recovery lines.
- **Logs** (R5 script). `application.log` and console output are equal in all 7 cases. Of the 1,549 JSON records, the 5 that differ are listed in F264.

## F264 · VERIFIED · Every observable change (Structure Q34)

**Code changes beyond moving lines.**

1. Ten locals of the method became fields of `_CustomerRun`, for example `attempt_number` → `run.attempt_number`.
2. The three identical `reporter.error(...)` calls became `_report_error(run, exc)`. It is called while the exception is still being handled, because the reporter stores `traceback.format_exc()`.
3. The four `except` clauses after the out-of-stock clause became one `except Exception` that calls `_handle_attempt_error`. That method checks `CustomerUpdateFailedError`, `PuzzleSolveFailedError` and `SessionExpiredError` with `isinstance`, in the same order. The out-of-stock clause and its bare `raise` stay in the loop.
4. `return`, `break` and `continue` inside the attempt became results: `_AttemptEnd.SKIPPED`, `RECOVER_AFTER_SKIP` or `RESTART`, or a `_SubmittedSale`.
5. After an unsolved puzzle, `if not puzzle_solved: raise …` was always true. The raise is now unconditional.
6. New docstrings, one comment on the `SKIPPED` case, and the standard-library imports `dataclasses` and `enum`. The comments on the safety rules are kept word for word.

**Log records.** The `function` field of a log call now names its new method:

| Event | `function` before | `function` after |
| --- | --- | --- |
| `customer.update.restart_same_nik` | `process_single_nik` | `_prepare_restart_after_update` |
| `customer.update.failed` | `process_single_nik` | `_end_after_customer_update_failure` |
| `transaction.puzzle_failed` | `process_single_nik` | `_end_after_puzzle_failure` |
| `transaction.session_expired` | `process_single_nik` | `_retry_after_session_expiry` |
| `transaction.retrying_after_general_error`, `transaction.failed` | `process_single_nik` | `_retry_after_error` |
| `report.quota_checkpoint_failed` | `process_single_nik` | `_finish_confirmed_sale` |

The stage events (`transaction.stage.*`) and `transaction.outcome` are logged by the mixin methods `_log_transaction_stage` and `_log_transaction_outcome`, so their `function` stays the same.

In the golden master these changes show in 5 records:

- **The 4 `customer.update.restart_same_nik` records** of the `updates` case (`function process_single_nik -> _prepare_restart_after_update`).
- **3 tracebacks in the `permanent` case.** They differ in the snapshot folder of each frame path. The `transaction.post_processing_failed` traceback also changes in two places: its first frame (`line 489, in process_single_nik` → `line 596, in _finish_confirmed_sale`) and one source line it shows (`jenis_pengguna=customer_information…` → `jenis_pengguna=run.customer_information…`). The full list is `log-differences.txt` in the verification folder.

**Error rows.** No golden case writes an error row. `split_nik_error_rows.py` therefore runs the seven error paths with the real `TransactionReporter`, on the code before and after:

| Path | Row status | Rows equal apart from the traceback | Frames added to the stored traceback |
| --- | --- | --- | --- |
| General error after two retries | `error` | yes | `_run_attempt` |
| Session expired twice | `error` | yes | `_run_attempt` |
| Customer update failed | `error` | yes | `_run_attempt` |
| Second update request | `error` | yes | `_run_attempt`, `_prepare_restart_after_update` |
| Error on the sale page | `error` | yes | `_run_attempt`, `_submit_sale` |
| Unsolved puzzle | `failed_puzzle_solve` | yes | `_run_attempt`, `_submit_sale` |
| Unconfirmed result | `error` | yes | none |

"Rows equal" covers status, reason, error label and the puzzle fields. The classifiers read that traceback text, so the new function names and code lines were checked against all 36 classifier markers in `classification.py`. The new module has no marker hit that the old one did not have, and the one it has is a class constant that never appears in a traceback.

## Rollback

Revert `2f03d05` (links), then `60db6e2`, `bd94578`, `32f235d` and `2fc1e0f` (the four steps, in that order). The tests `8082d63` and `936d3f7` can stay: they pass on the method before the split.

## Deviations from the plan

- **Four refactor commits instead of seven.** The state record came first, together with the report helper, because the helper reads the record.
- **The error policy before the attempt.** The extracted attempt then only had to return results.
- **One test after the split** (`936d3f7`), found by the mutation check. It passes on the old method too.

## Open items

- **Owner review.**
- **R10** waits until the owner asks for it (Structure Q15).

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
