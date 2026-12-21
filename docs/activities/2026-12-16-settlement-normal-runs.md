# Rekap settlement for normal runs

On 2026-12-16 the owner asked for two things. The first was to make the database queue work
with settlement. The second was a question: does a normal run already work? There are now
two features, Run and Batches. Why does the next pilot use only Batches? The owner asked to
build it for Run as well, if it was not there yet, and it must work in database mode and in
input mode. Branch `feature/settlement-normal-runs` is based on `forge` at `14a56e1`. Nothing
ran against the real shop or its database (DEC-091).

The first version (`62ed33d`) asked the fence only before each customer's first page step.
The review of 2026-12-16 reproduced a hold that appears after the customer's lookup: the
sale was still clicked. The second version adds the check just before the sale, in every
attempt, and the corrections listed under [Review corrections](#review-corrections).

## What was already there

- **Input mode.** The Run page sends its customer numbers to `POST /v1/runs/all`, which
  creates one batch per operator (`runs._queue_run_all`). These runs are batch runs and were
  already fenced and settled.
- **Database mode.** These runs have `source = 'database_queue'` and no batch. With the
  switch on, `run_execution.prepare_runs` refused them before login
  (`SettlementSourceUnsupportedError`), so the supervisor sent them to review. Their
  selection never consulted `held_customer_numbers`.
- **CLI.** `main.py` had no settlement hook and did not consult holds, with the switch on or
  off.

## What changed

| Part | Change |
| --- | --- |
| Worker preparation | `prepare_runs` no longer refuses database-queue runs. A source other than `batch` or `database_queue` is still refused before login (`SettlementSourceUnsupportedError`). Without migration 007 it refuses every run before login. |
| Selection | `AccountRunner._without_fenced` drops held customers from the queue's list before `max_items`, so the run still takes as many free customers as it may. |
| Before each customer | `TransactionProcessor.customer_fence` is asked before the first page step of every customer, in every run source. A held customer is skipped with no lookup, no report row and no quota write. |
| Just before each sale | The fence is asked again in `_submit_sale`, after the order check and its blocker check, before the Rekap pre-click evidence, the sale-session check and the click. Every attempt reaches it, including a retry. A held customer's open quota event is removed (`TransactionReporter.abandon_item`), no row is written, and the session returns to the dashboard; if that recovery fails, the run stops as `dashboard_unusable`. |
| Failed check | Any error reading the fence becomes `CustomerFenceError`. It is never retried and never reported as a sale: the customer's open quota event is removed first, then the run fails before the click. |
| Sale since the run started | The worker passes the run's claim time (`sold_since`). A customer with a sale written to any operator table at or after that time is fenced, at selection and at both checks. Only a sale sets `LAST_TRANSACTION_TIME`. Nothing is written, so the customer stays in the queue for later days. |
| Fence rule | `held_customer_numbers(..., queue_rules=True)` for the database queue: only a sale still being decided fences (an open hold, a decision not yet acknowledged, a `held` batch item). Batches keep the old rule. See F773. |
| Hold without a batch | `apply_settlement` rebuilds the hold of a database-queue run from its run row when no hold or batch item exists yet. Other runs still raise `LookupError`. |
| Owner's answer | `recover_quota confirmed` and `no-sale` end the hold of a run without a batch (`batch_store.settle_review_hold`). See F774. An answer against a settlement that already decided otherwise is refused before anything is recorded (F775). |
| Recovery command | `scripts.rekap_reconcile` accepts database-queue runs. Its refusal for other sources now reads `is not a batch or database-queue run`. |
| In-run settlement | The worker passes the settlement factory to every run, not only batch runs. |
| CLI | `main.py` exits before any login while `TASKBOT_REKAP_SETTLEMENT=1`, with `SETTLEMENT_REFUSAL`. |
| Run outcome | A customer skipped by the fence is not counted as requested, so it never makes the run `completed_with_errors`. |
| Shadow evidence | A customer held at the sale is counted as `fenced_attempts` in the pilot evidence, not as an unclassified attempt, so the observation stays complete. `rekap_shadow_evidence` prints it when present. |

With the switch off the worker passes neither the fence nor the settlement factory. The
processor's class default is `None`, and every changed store function keeps its old
behavior unless the new argument is given. The CLI is unchanged with the switch off.

## The path of one customer

1. **Claim.** `claim_runs` skips an operator whose quota journal still holds a deferred
   event, as before.
2. **Selection.** The queue SQL builds the list. The runner removes the customers fenced at
   that moment, then applies `max_items`.
3. **Customer boundary.** The processor asks again for that one customer. A held customer is
   not looked up.
4. **Last check.** After the order check, just before any sale evidence or click, the
   processor asks again. This covers a hold or a sale that another run, of this or another
   operator, recorded after the lookup. A retried attempt asks again.
5. **Sale.** Unchanged. In mode 1 an unconfirmed sale is deferred and the operator
   continues (DEC-077).
6. **Settlement in the run.** After the last customer `RunSettlement` reads Rekap. Each
   decision calls `apply_settlement`. For a database-queue run the first call creates the
   hold row from the run row, so the decision is durable before the run ends.
7. **End of run.** `finish_run` publishes every Unverified sale with its settlement so far.
   A decision already stored is kept. A run without a batch has no batch item to change.
8. **Reports.** The reporter's correction, `summary.json` and the API summary work by report
   run, the same for every source.
9. **Afterwards.** An open hold ends through `scripts.rekap_reconcile`, through
   `recover_quota confirmed` or `no-sale`, or through a later settlement. Until then it
   fences the customer for every source, and the journal fences the operator.

### Failures and concurrency

- **Worker killed during the run.** No hold may be published yet. The journal still fences
  the operator. The recovery command rebuilds the hold from the run row when it settles. The
  owner's `recover_quota` answer works with or without a hold row.
- **Database unreachable at the fence.** At selection: the account fails before login. At
  either check: the customer's open quota event is removed, the run fails before the click,
  and earlier deferred sales keep their events and the run in review.
- **Two operators at once.** Known paths are already serialized: one run per operator, the
  journal lock between a run and `recover_quota` of the same operator, the batch intake and
  take refusing a customer already in an operator table, and the queue never offering a
  customer that both operator tables hold. The check just before each sale covers any other
  order of events: a hold recorded by another run, or a sale written by any path after this
  run was claimed.
- **Late changes.** A customer held before its lookup is never looked up. A customer held,
  or sold elsewhere, after its lookup is looked up but never submitted. The browser test and
  the settlement harness cases show both against the test shop. A sale settled as sold
  fences the database queue again only through the queue's own rules, which see the written
  sale.
- **What the check cannot see.** A hold or sale recorded after the last check, while the
  click is already being sent, is not seen. The check narrows that window to the click and
  puzzle of one sale.

## F773 · VERIFIED · The batch fence would drop a sold customer from the database queue for good

`held_customer_numbers` fences a customer whose hold is `sold`, forever. For batches this is
the intended rule: a batch never sells to a customer again. The database queue sells to the
same customers every month. With the batch rule, the queue would have lost every customer
ever settled as sold, including those of earlier batch runs.

- **Fix:** with `queue_rules=True` only a sale still being decided fences. Once a decision is
  final, the queue's own rules see the written sale (`Outcome already recorded today`, the
  monthly quota) and already exclude the statuses that a not-sold settlement must not queue
  again.
- **Evidence:** `test_the_queue_fence_sees_only_sales_still_being_decided`, and two
  mutations that restored the batch rule, which the test caught.

## F774 · VERIFIED · The owner's answer could not end the hold of a run without a batch

`DatabaseReportSyncer.settle_review_batch` returned at once for a run without a batch. With
holds now published for database-queue runs, `recover_quota confirmed` or `no-sale` would have
closed the quota event and left the customer held for good, as F759 found for batches.

- **Fix:** `batch_store.settle_review_hold` settles the hold in the same transaction, with
  the rules of `_settle_held_review`. If Rekap settlement already decided the sale
  differently, the answer is refused. If it decided the same, the hold waits for that
  settlement's own acknowledge step. Without migration 007 or a hold row, nothing changes.
- **Evidence:** `test_the_owners_answer_settles_a_queue_run_hold` (both answers and a
  replay) and `test_the_owners_answer_never_overrides_a_settlement`. Two mutations caught.

## F775 · VERIFIED · An answer against a decided settlement ended with a traceback or a conflicting write

When the owner answers `no-sale` for a sale that Rekap settlement already decided as sold,
the `ValueError` from the batch step was not caught in `recover_quota.main`: the command
printed a traceback and the event stayed open. A `confirmed` answer against a `not_sold`
decision was worse: the receipt was recorded and the quota delivered before the batch step
refused, so the command ended with exit 9 and a sale the settlement had decided against.
Batches behaved like this since F759. It can happen only between a settlement's decision and
its last step, because after that the event is no longer open.

Fixed in this change.

- **Fix:** before the answer records anything, `recover_quota` asks
  `DatabaseReportSyncer.review_settlement_conflict`, which reads the run's Rekap hold and
  held batch item (`batch_store.review_settlement_conflict`). On a conflict it prints
  `SETTLED_REVIEW_REFUSAL` and exits with the existing failure code 1; nothing is changed. If
  the check cannot read the database it also exits 1 and changes nothing. A refusal raised
  later by the store (`SettlementConflictError`, a `ValueError`) is caught the same way. The
  same answer, an open hold or no hold proceed as before. No new exit code.
- **Evidence:** `test_an_answer_against_a_decided_settlement_is_refused` (both directions:
  exit 1, the message, no traceback, the event still open, the hold unchanged, no operator
  row) and `test_an_unchecked_settlement_refuses_the_answer`. Three mutations caught.

## Review corrections

The review of `62ed33d` asked for these. Each has its test.

| Point | Change | Evidence |
| --- | --- | --- |
| Late hold at the sale | Check just before the sale, in every attempt (see the table above). | `test_a_hold_that_appears_after_the_lookup_stops_the_click` reproduces the review's case: the hold appears during the order check; no pre-click evidence, no click, the quota event removed, one recovery. Real browser: `test_a_customer_held_during_the_run_is_never_sold[at_sale]`. |
| Read failure | `CustomerFenceError`, no retry, no row, event removed. | `test_an_unreadable_fence_at_the_sale_stops_without_retry`, browser case `[read_error]`. |
| Retries | Each attempt reaches the check. | `test_a_retried_attempt_is_checked_again_before_its_sale` (a button that was not ready, then a hold), `test_a_page_error_before_the_check_is_retried_then_checked`. |
| Recovery | Session recovery after a hold at the sale; its failure stops the run. An event that cannot be removed stops the run. | `test_a_failed_recovery_after_a_late_hold_stops_the_run`, `test_an_open_event_that_cannot_be_closed_stops_the_run`. |
| Switch off | No fence, no change. | `test_without_a_fence_the_sale_step_is_unchanged`, the switch-off harness cases and the golden master. |
| Stale selection | `sold_since` from the run's claim time. | `test_a_sale_written_after_the_run_started_fences_the_customer` (PostgreSQL); harness `api_db_settlement`. |
| Unknown source | Refused with the switch on. | `test_enabled_worker_refuses_an_unknown_source`. |
| F775 | Refused before any write, exit 1. | See F775. |
| End-to-end with the switch on | Two new harness cases through the real API, worker, DB2 preview, loopback shop and PostgreSQL. | `api_db_settlement`, `api_input_settlement` (below). |

## Test mapping

Two existing tests changed. No test was removed or skipped.

| Test | Before | After | Why |
| --- | --- | --- | --- |
| `tests/unit/test_rekap_settlement_worker.py::test_enabled_worker_refuses_database_queue_runs`, renamed `test_enabled_worker_prepares_database_queue_runs` | With the switch on, `prepare_runs` raises `SettlementSourceUnsupportedError` and takes no batch items. With it off, the run prepares and the schema is checked once. | With the switch on, the run prepares with no customer numbers, takes no batch items and checks the schema once. With it off, unchanged. New: on, without the migration, it still refuses. | DEC-091 replaces the refusal. The switch-off assertions are kept. |
| `tests/unit/test_rekap_settlement_run.py::test_only_a_stopped_batch_run_of_the_operator_is_accepted` | Source `input` is refused with `is not a batch run`. | Same source, same refusal, the message reads `is not a batch or database-queue run`. | The message names both accepted sources. |

New tests:

| File | Tests | What they cover |
| --- | --- | --- |
| `tests/unit/test_settlement_normal_runs.py` | 20 | Processor before each customer: no fence, a hold that appears during the run, a failed check (`CustomerFenceError`), Stop before the check. Processor at the sale: the review's late hold, a failed check without retry, a retry checked again, a page error retried then checked, a free customer checked twice and sold once, no fence, a failed recovery, an event that cannot be removed. Runner: selection before `max_items`, a fence at the customer boundary not counted as requested, a failed check before login, no fence. Worker: fence and settlement for both sources with `queue_rules` by source and `sold_since` from the run, nothing with the switch off. CLI: refusal with the switch on, unchanged with it off. |
| `tests/unit/test_rekap_settlement_worker.py` | 1 more | An unknown source is refused with the switch on and prepared with it off. |
| `tests/contract/test_settlement_normal_runs_postgres.py` | 14 | Real application database: in-run settlement of a queue run with the hold rebuilt from the run row, the recovery command for a stopped and a killed queue run, the owner's two answers and their replay, no override of a decided settlement, only a queue run rebuilds without an item, the fence rule by kind, a sale written after the run started, the F775 refusal in both directions and when the check cannot read, missing migration, a queue run without holds. |
| `tests/integration/test_rekap_in_run_settlement.py` | 4 more | Real browser against the test shop, settlement on: no hold, a hold before the customer (no lookup), a hold at the sale (lookup, no click, no row, shadow `fenced_attempts` 1, journal resolved), a failed check at the sale (run failed, no click, journal resolved). |
| `tests/harness/settlement_cases.py` | 2 cases | See below. |

### Settlement harness cases

`tests/harness/run.ps1 -Case api_db_settlement` and `-Case api_input_settlement` run the real
API process, the supervisor and worker, the loopback test shop and a disposable PostgreSQL
database with migration 007 and its grants. Both switches are on in the API and the worker.
Five synthetic customers, in DB2 preview order: `held` has another operator's open hold
before the run; `late` gets one from the shop at its lookup; `sold` is free; `stale` gets
another operator's sale written from the shop at its lookup; `cap` is beyond the limit.

| Case | Start | Result checked |
| --- | --- | --- |
| `api_db_settlement` | Database queue, `max_items` 3, the real DB2 preview lists all five. | The selection leaves out `held` before the limit, so the run takes `late`, `sold` and `stale`. Shop: lookups `late`, `sold`, `stale`; one submit and one receipt, `sold`. Both changed customers held at the sale (`stage = before_sale`). One report row and one quota receipt (`sold`); every other operator row unchanged; journal empty; the two foreign holds unchanged and no new hold; run `completed`. |
| `api_input_settlement` | Run-all input with `held`, `late`, `sold`, `cap` and `max_items` 2. | Intake skips `held` as `rekap_hold`. Shop: lookups `late`, `sold`; one submit, `sold`. `late` held at the sale. Items: `held` skipped, `late` pending again, `sold` done, `cap` pending. Same report, receipt, journal and hold checks; run `completed`. |

## Verification

All on the task worktree, with `PYTHON_DOTENV_DISABLED=1` and no real dotenv file. These
results are for the second version, after the review corrections.

- `uv run --locked ruff format --check .`, `ruff check .` and `mypy .`: clean, 386 source
  files.
- Focused: `test_settlement_normal_runs.py`, `test_rekap_settlement_worker.py`,
  `test_account_runner.py`, `test_rekap_settlement_run.py`, `test_rekap_reconcile_command.py`,
  `test_rekap_reconcile_contracts.py`, `test_transaction_processor.py`,
  `test_reporting_and_main.py`, `test_run_outcomes.py`, `test_manual_review_batch.py`,
  `test_rekap_pilot_observer.py`, `test_rekap_shadow_evidence.py`, and the browser files
  `test_rekap_in_run_settlement.py` and `test_rekap_reconcile_loopback.py`: 488 passed.
- Isolated PostgreSQL, one new `taskbot_quota_test_snr_*` database per file on cluster
  `taskbot_phase1`, port 55432, identity checked first and the database dropped after: new
  file 14, settlement run 3, batch fence 35, settlement 2, receipts 11, worker ownership 10,
  status rules 22, app store 29, void-sale 31, deduplication 58, operator views 10. All
  passed.
- API and run-all harness under
  `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\snr3-183707`, switch off: `api_direct`,
  `api_crash`, `api_sequence`, `api_db_inside`, `api_db_max`, `api_db_unresolved`,
  `api_db_switch_inflight`, `api_db_outside_cap`, `api_db_run_all`, `api_run_all_input`;
  switch on: `api_db_settlement`, `api_input_settlement`. All PASS.
- Mutations, each restored afterwards: 14 in the processor, runner, worker, CLI and
  preparation, all caught by the unit tests; 10 in the store, recovery syncer, recovery
  command and the F775 refusal, all caught by the PostgreSQL file.
- Full suite (`uv run --locked python -m pytest`), 4091 collected: the run stalled after 4046
  (3805 passed, 241 skipped, none failed), in `test_rekap_shadow.py`, with no output for more
  than ten minutes. Its process tree was stopped. The 45 remaining collected IDs, all in
  `test_rekap_shadow.py` from that test on, then ran alone: 45 passed. Together 3850 passed,
  241 skipped, none failed. The stall did not repeat, and `test_rekap_reconcile_loopback.py`,
  whose temporary folder was the newest at the stall, passed 4 of 4 alone.
- Golden master (`tests/harness/replay_external.ps1 -Mode golden`, output
  `golden-snr3-184217` under the verification folder): PASS, 7 pairs, 56 business file
  comparisons, raw PASS for all 7 cases, the database failure and recovery identical.
- GUI: not changed. The GUI starts runs through the same API routes, and no response shape
  changed, so the API contract projection and `drift.rs` are unaffected.

## Open points

- **The queue preview does not mark held customers.** The GUI and API preview read the
  operator tables with the preview login, which cannot read `taskbot_app.rekap_hold`. The run
  leaves held customers out. Marking them would need a grant or a second read: an owner
  decision.
- **A held customer's place.** A customer held at the sale is not retried in the same run.
  In a database-queue run the next free customer is not taken in its place, so the run may
  sell fewer than `max_items`; a batch item goes back to pending for a later run.
- **The CLI refusal** is a choice made for safety. The alternative is a CLI that checks holds
  but cannot record its own; that is weaker, because a later run would not see its
  unconfirmed sales until the owner answers them.

## For the owner's next pilot

Restart the backend from `forge` after the merge. Then a pilot may use the Run page in either
mode, or the Batches page, with the same switches as step 5. Read held and settled sales the
same way. In the run log, `rekap_hold_skipped` marks each customer left out because its
earlier sale is still being settled or was sold after the run started; `stage` says whether
it was before the customer or just before the sale. A failed fence read stops the run
(`rekap_fence_failed`); check the database, then start the run again. Do not start a run from the CLI while
`TASKBOT_REKAP_SETTLEMENT=1`: it refuses.
