# Follow-up plan · Split `process_single_nik` into steps

- **What this is.** A plan for a later refactor of [`TransactionProcessor.process_single_nik`](../../src/business_workflow/customer_transaction/transaction_processor.py#L141), the 380-line method that runs one customer from navigation to the confirmed sale. Structure Phase R8 left it as one method, because a split without code change cannot cut a method apart ([R8 F251–F255](../activities/2026-11-27-structure-r8-split-transaction-processor.md#what-stays-and-why)).
- **Status.** The owner approved the proposal on 2026-11-27 under Structure Q34 and Q35. The completed split was approved by the owner on 2026-11-29. It merged into `forge` on 2026-11-27 (`dd05657`). The line numbers below describe the method before the split. [Owner decisions](2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions) · [Activity doc](../activities/2026-11-27-split-process-single-nik.md)
- **Recommendation.** Do it after R9, in two steps. First add one contract test for each way the method can end, on the unchanged code. Then extract its phases into methods of the same class, one phase per commit, with the golden master and those tests as the gate.

## What the method does today

Line numbers are from `forge` at `1d41413`. The method has five parts:

| Part | Lines | What it does |
| --- | --- | --- |
| Guard and start | [L143–155](../../src/business_workflow/customer_transaction/transaction_processor.py#L143) | Returns at once for a customer already confirmed or left unconfirmed in this run, so a sale is never submitted twice. Opens the report row and sets the retry budgets. |
| One attempt | [L163–289](../../src/business_workflow/customer_transaction/transaction_processor.py#L163) | Session probe, rate-limit wait, navigation, the prechecks, the two stock and quota checks around **Cek Pesanan**, **Proses Penjualan**, the puzzle. |
| Error policy | [L291–430](../../src/business_workflow/customer_transaction/transaction_processor.py#L291) | Five `except` clauses decide per error whether to stop the account, end this customer, or retry it. |
| Confirmation | [L432–506](../../src/business_workflow/customer_transaction/transaction_processor.py#L432) | Outside the retry loop: reads the sale result, records an unconfirmed sale, or completes a confirmed one (quota checkpoint, return to the dashboard, the completed row). |
| Recovery after a recorded skip | [L508–520](../../src/business_workflow/customer_transaction/transaction_processor.py#L508) | Recovers the session after a skip that needs it, outside the retry loop. |

### How the method can end

These are the paths the refactor must keep. The last column names the contract test in `tests/contract/test_transaction_processor.py` that covers the path today.

| # | Trigger | Result | Covered by |
| --- | --- | --- | --- |
| 1 | Customer already confirmed or unconfirmed in this run | Return, no new row | `test_confirmed_nik_guard_is_scoped_to_processor_execution` |
| 2 | Prechecks return `SKIP` | Return; the prechecks wrote the skip row | `test_process_single_nik_stops_when_prechecks_skip` |
| 3 | Prechecks return `SKIP_REQUIRES_RECOVERY` | Recovery after the loop; events `skipped_nik_recovery_started`, then `…_succeeded` or `…_failed` | `test_failed_recovery_does_not_retry_or_replace_a_recorded_parsing_skip` and others |
| 4 | Prechecks return `RESTART_AFTER_UPDATE` | Restart the same customer once, without using a retry; a second request raises `CustomerUpdateLoopError` and ends it | `test_successful_update_restarts_same_nik_without_consuming_retry_budgets`, `test_repeated_update_after_same_nik_restart_is_terminal_without_retry` |
| 5 | A blocker before or after **Cek Pesanan** | Return; the skip is recorded by the prechecks service | `test_inline_transaction_blocker_stops_before_cek_pesanan_and_puzzle` |
| 6 | Empty stock (`OutOfSellableStockError`) | Records the out-of-stock skip unless already recorded (`reported`), then re-raises; `process_all_niks` stops this account | `test_dashboard_zero_stock_records_one_terminal_row_before_stopping`, `test_stock_empty_after_captcha_still_stops_remaining_accounts_niks` |
| 7 | `CustomerUpdateFailedError` | Error row, event, screenshot, recovery; ends the customer | Not covered in this file (only `tests/unit/test_customer_workflow.py` raises it) |
| 8 | Puzzle not solved | `failed_puzzle_solve` row, recovery; ends the customer | `test_process_single_nik_reports_failed_puzzle_and_recovers` |
| 9 | `SessionExpiredError` | One retry with a retry record and recovery; then an error row | `test_process_single_nik_retries_once_after_session_expired_then_errors` |
| 10 | Any other error | Two retries; then `transaction.failed` with traceback and an error row | `test_process_single_nik_retries_general_errors_twice_then_completes`, `test_process_single_nik_errors_after_general_retry_limit` |
| 11 | Sale result cannot be read | Unconfirmed sale recorded once, never retried | `test_confirmation_error_is_recorded_without_resubmission` |
| 12 | Sale result not confirmed (a `completed` without evidence becomes `missing_success_evidence`) | Unconfirmed sale recorded once, never retried | `test_unconfirmed_sale_never_completes_or_retries` (the rewritten reason is not asserted) |
| 13 | Confirmed sale | Quota checkpoint, outcome log, return to the dashboard, completed row, success counted | `test_process_single_nik_completes_and_records_success`, `test_confirmed_sale_is_logged_with_positive_evidence` |
| 14 | Confirmed sale, then a failure afterwards | Logged as a post-processing failure; the sale stays confirmed and is never retried | `test_confirmed_sale_dashboard_failure_does_not_repeat_submission`, `test_post_success_failures_never_retry_transaction` |
| 15 | Quota checkpoint fails after a confirmed sale | `report.quota_checkpoint_failed` logged; the completed row is still written | Not covered (no test mentions `checkpoint_confirmed_sale`) |

### What I found while reading it

- **The order of the `except` clauses carries meaning.** `CustomerUpdateLoopError` is a subclass of `CustomerUpdateFailedError` ([customer_workflow.py:49](../../src/shared/customer_workflow.py#L49)), so a second update request is terminal only because that clause comes before the general retry clause. Reordering the clauses would silently turn it into a retry.
- **Two variables live past the loop.** `cek_penjualan` and `puzzle_outcome` are bound only on the path where the puzzle is solved, and are used after the loop ([L435](../../src/business_workflow/customer_transaction/transaction_processor.py#L435)). This is correct only because of the `break` and the `if puzzle_solved:` test; mypy does not check it.
- **The same report fields repeat four times.** The calls to `reporter.error` and `reporter.failed_puzzle_solve` pass the same puzzle and customer fields in four places (L314, L335, L359, L417).
- **Three retry budgets are counted in different ways.** Session retries and general retries raise `attempt_number`; a restart after an update does not, and has its own budget.
- **Some names must stay.** Reports store the retry process as `"process_single_nik"` (`_RETRY_PROCESS`), a test replaces the method itself on an instance (`tests/contract/test_run_outcomes.py`), and tests replace `Penjualan` and `CekPenjualan` on this module.

## 5W1H

### What

Split `process_single_nik` into named steps on the same class, with no change to what it does:

- `process_single_nik`: the guard, the start, the retry loop, and the call to each step.
- `_run_attempt`: one attempt (L163–289). It returns an explicit result (skipped, recover after skip, restart after update, sale submitted with its puzzle outcome and sale page) instead of using `return`, `break` and `continue` across 130 lines.
- `_handle_attempt_error`: the five `except` clauses in their current order, returning retry or stop. Empty stock is still re-raised by the loop itself, so the traceback stays the same.
- `_confirm_sale` and `_finish_confirmed_sale`: the confirmation phase and the confirmed-sale bookkeeping.
- `_recover_after_recorded_skip`: the last 13 lines.
- A small `@dataclass(slots=True)` that holds one customer's run (customer number, start time, attempt number, the three budgets, the customer information and the puzzle fields), plus one helper that writes the repeated report fields.

### Why

- **Readability.** The main safety rules are hard to see in 380 lines: never resubmit a sale, observe the result outside the retry loop, and treat a confirmed sale as final even when cleanup fails. Each would sit in one short, named method.
- **Testability.** Each step can be tested on its own, for example the error policy with a raised error and no page.
- **Typing.** The state and the attempt result become typed values, so mypy checks what is now held in loose locals and control flow.
- **Safer changes later.** A new blocker or retry rule then touches one step, not the whole method.

### Who

- **The agent** writes the contract tests and the refactor, runs every check and writes the activity note.
- **The owner** answers Q34 and Q35, reviews the test commit and the refactor separately, and merges into `development`.
- **The operator** watches the first normal daily run after the owner merges, as for the other phases.

### When

After R9 and after the owner approves Q34 and Q35. Not in the same branch or week as R10, so that a golden-master difference has only one possible cause. The contract tests (step 1) can start as soon as Q35 is approved, because they do not change production code.

### Where

- **Code.** Only [`transaction_processor.py`](../../src/business_workflow/customer_transaction/transaction_processor.py). The new methods stay in this module, so the tests that replace `Penjualan` and `CekPenjualan` here keep reaching them. A separate module would need the reworked tests first.
- **Tests.** One new contract test file, for example `tests/contract/test_process_single_nik_paths.py`, if Q35 approves it.
- **Docs.** An activity note `docs/activities/YYYY-MM-DD-split-process-single-nik.md`, this plan, and the guide and README links that point into the method (`where-to-look.md` lines 13, 14 and 22, `README.md` line 105).

### How

1. **Baseline.** Branch from `forge`. Record the full-suite failures by test ID and run the golden master on the unchanged code.
2. **Contract tests first, on the unchanged code.** For each of the 15 paths, assert what the method causes: which reporter methods are called with which fields, the workflow events, the retry records, the log event names, the two customer sets, the limiter calls, the recovery calls and the error raised. Fill the two gaps (paths 7 and 15) and assert the rewritten reason of path 12. All tests must pass before any production line changes. This is a separate commit.
3. **Extract one step per commit**, in this order: the report-fields helper, the state dataclass, the recovery tail, the confirmed-sale bookkeeping, the confirmation, the error policy, the attempt. After each commit, run the focused tests, the new contract tests, Ruff and mypy.
4. **Gate.** Run the full suite with the same failures as the baseline, the golden master, and the log comparison. Only the fields Q34 allows may differ, and every changed traceback is listed. Also run the run-time check that `process_all_niks` and the reporter calls see the same objects.
5. **Record.** Write the activity note with the commits, the commands and the results, update the links, and wait for owner review.

**Rollback.** Revert the refactor commits in reverse order; the contract tests stay, because they describe the current behavior.

## Goal and acceptance

- **Goal.** `process_single_nik` becomes a short loop of named steps. Every path keeps its rows, events, retries, log events and the confirmed-sale rules.
- **Accepted when:**
  - each of the 15 paths has a contract test that passes before and after;
  - the full suite fails the same tests with the same messages;
  - the golden master passes;
  - logs are equal apart from what Q34 allows;
  - Ruff and mypy pass, with the module still on the strict list;
  - no new method is longer than about 80 lines.

## Benefits

- The never-resubmit and confirmed-is-final rules become visible in short methods with their own tests.
- The four repeated report calls collapse into one helper, so a new report field is added once.
- mypy checks the attempt result and the state, including the two variables that today depend on control flow.
- Later work on the customer loop (new blockers, the read-only API in R9, a GUI) can read and test one step instead of the whole method.

## Risks

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| A sale is submitted twice, because the result reading slips into the retry loop | Low | Critical | Contract tests 11–14 assert `proses_penjualan` once; the confirmation stays outside the loop; review this point in every commit |
| Reordered `except` clauses turn a terminal error into a retry (path 4) | Medium | High | Keep the clause order exactly; test path 4 and path 7 |
| A retry budget is counted differently | Medium | High | Assert the retry records (number, trigger, limit) per path |
| Traceback frames and the `function` field of log records change (one more frame, a new function name) | Certain | Low | Owner decision Q34; list every changed frame in the log comparison |
| A test's replacement of `Penjualan` or `CekPenjualan` stops reaching the code | Low | Medium | Keep every step in `transaction_processor.py` |
| A report changes because the retry process name changes | Low | Medium | Keep `_RETRY_PROCESS = "process_single_nik"`; the golden master compares the report files |
| A bare `raise` in a helper re-raises the wrong error | Low | High | Re-raise empty stock only in the loop's own `except` clause |
| `KeyboardInterrupt` gets caught | Low | High | Keep `except Exception`, never `BaseException` |

## Recommendations and best practices

- **Characterize, then refactor.** The contract tests come first, in their own commit, on unchanged code. If one fails there, it is a finding, not something to fix inside the refactor.
- **One concern per commit**, as in R8: a move is never mixed with a logic change, so the golden master can show which commit broke what.
- **Return explicit results.** `_run_attempt` returns a small enum or dataclass instead of passing control through `break` and `continue`. The loop then reads as a list of decisions.
- **Keep the error policy in one place**, in the current order, with a comment on why `CustomerUpdateLoopError` must stay terminal.
- **Keep the comments on the safety rules** next to the code they protect, word for word ("CAPTCHA completion is not sale confirmation", "Success is terminal …").
- **Prefer plain methods over a framework.** A state-machine library or a separate attempt class would add more change than benefit for one method. Reconsider only if the loop gains new states.
- **Keep public names and signatures.** `process_single_nik(nik)` and `process_all_niks()` keep their signatures, because the account runner and tests call them.

## Options considered

| Option | Benefit | Cost | Verdict |
| --- | --- | --- | --- |
| A. Leave the method as it is | No risk | The safety rules stay hard to see and to test | Acceptable until R9, not long term |
| B. Steps as methods of the same class, contract tests first | Readable, testable, typed; test patches keep working | Traceback frames and the `function` log field change (Q34) | **Recommended** |
| C. A separate attempt class or state machine in its own module | Cleanest separation | Breaks the module-level test patches; larger change; needs the reworked tests first | Later, with the test plan, if the loop grows |

## Owner decisions

- **Structure Q34:** may this refactor change traceback frames and the `function` field of log records? **Answer (2026-11-27):** yes; every change must be documented.
- **Structure Q35:** may the agent add the contract-test file of step 2 under the temporary pytest exception? **Answer (2026-11-27):** yes.

Both are recorded in the [owner questions file](2026-11-26-plan-owner-questions-and-answers.md#waiting-on-the-owner).
