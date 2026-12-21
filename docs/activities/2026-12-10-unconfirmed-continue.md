# DEC-077 · Continue after a confirmation timeout in mode 1

## Progress

- Done: the fix-up PostgreSQL gate passed all 39 switch-off harness cases,
  all 22 replay invocations, and 40 supplemental batch and settlement checks.
  The catalog was clear, the manifest was restored, and the Forge GUI
  launcher comparison passed.
- Done: merged Forge `4180b4e` at `14e9c7a` and closed R1 with the deletion
  and retention guards in `5de9510`. The focused and mutation checks
  passed. The final offline suite passed 3,122 tests with 150 skipped.
- RUC follow-up: merged Forge `c002256` at `4d76bfe`, preserving both the
  RS4 and DEC-077 browser fixture inputs. The findings index has 568 unique
  IDs. RUC fixes and mutation checks are complete. The offline suite passed
  3,116 tests with 150 skipped. The full run logged to
  `taskbot-ruc-ad766cb183b3-local/ruc-full.log` in the temporary directory.
- Done: Phase A source trace and design on `refido/unconfirmed-continue` from
  Forge `19c636a`.
- Done: the coordinator approved Phase B with a narrower settlement contract.
- Done: timeout health gate, release and retry boundary, brakes, Recovery
  presentation and operator guide. Focused tests exercised both modes through
  the normal browser account entry point, with the shop bound to loopback.
- In progress: the switch-off compatibility gate. The broad offline run and
  focused reruns are recorded below.
- Done: merged Forge with HK and reran the focused offline checks.
- Done: the mode-0 golden master, all 20 API cases and 38 other invocations
  passed. Every completed pass kept the same postmaster. Evidence is in
  `uc-b8866506-mode0-20261211-021650` under Phase 1 verification.
- Done: after the owner-controlled restart, the `postgres` replay passed all
  112 tests. Both reruns kept the same postmaster and the shared manifest
  retained its pre-audit bytes.
- Done: the one leftover fixture matched the interrupted replay's creation
  window and harness prefix. After authorized removal, `review_audit`
  passed with zero test databases and zero test roles.
  Harness and golden-master runs wait for HK and a coordinator-assigned slot.

## Phase A design

DEC-077 permits supervised manual settlement in mode 1. Mode 0 keeps
DEC-053, including its report, API and exit-code behavior on a clean mode-0
history. Outstanding mode-1 events and prior confirmed settlements remain
enforceable after switch-off. DEC-060's automatic-settlement gate remains open.
The design builds on the [DEC-075 review flag](2026-12-09-sale-check-review-flag.md),
the [deferred journal](2026-12-06-deferred-quota-journal.md), and the
[Phase 3 contract](../plans/2026-12-06-plan-rekap-settlement-continuation.md).

The coordinator approved Phase B with ordinary completed-sale semantics for
confirmed settlements and no permanent or cross-operator customer exclusion.
The original batch item ends `done`; later database-selected and direct-input
runs use ordinary sale and quota rules. A definitive failed puzzle resets the
streak. An outstanding mode-1 event fences its operator after switch-off and
when quota delivery is removed. Keep existing test assertions. Any amendment
requires approval of the exact node IDs.

### F731 · VERIFIED · The timeout currently takes the ordinary stop path

`TransactionProcessor._confirm_sale` in the
[processor](../../src/business_workflow/customer_transaction/transaction_processor.py)
has both the exact outcome and the submitted attempt. In mode 1 only, admit
`completed_off_receipt_route` under the existing DEC-075 rule (first attempt,
receipt route still absent after the bounded wait), plus exactly
`TransactionOutcome(status="unknown", reason="confirmation_timeout")` when the
health check below passes. `confirmation_error`, `sale_interrupted`,
`missing_success_evidence`, `customer_update_result`, empty reasons and unknown
reasons remain stop-for-review outcomes. An exception in the observer always
takes the `confirmation_error` branch, regardless of its message. The blocked
`customer_data_required`, `max_kuota` and `zero_stock` paths retain their
existing outcomes. The failed-puzzle path retains its own reporting and retry
policy. An absent or failing reporter/journal deferral stops the account.

### F732 · VERIFIED · Recovery can erase the timeout's original health evidence

`_record_unconfirmed_transaction` currently writes the row, captures an
artifact, then calls `_handle_session_recovery`. In
[session recovery](../../src/business_workflow/session_recovery/session_recovery.py),
`handle_session_recovery` may restore a login both before the dashboard probe
and after the fallback `goto`. A dashboard observed afterwards proves little
about the session which submitted the sale.

- Arm an attempt-local health observation in `_submit_sale` just before
  `proses_penjualan`, only when mode 1 has a configured deferred journal.
  Observe the original page, its context/browser and the same-origin shop
  response stream through `_confirm_sale` and dashboard recovery. Record
  sticky fixed classifications for `close`, `crash`, browser `disconnected`,
  login navigation, 401/403, 429 and 5xx on shop document/XHR/fetch responses.
  Inspect the original page immediately at the timeout, before the shared
  recorder can navigate: `Page.is_closed`, `Browser.is_connected`, the
  existing `is_login_page` login controls, browser-internal error URL, and
  `Dashboard.registration_request_limited_modal`. Validate the configured
  shop origin and current document. Use the same evidence during recovery.
  A visible verified shop error screen or a failed health probe vetoes
  continuation. Phase B will verify the actual error signals in the loopback
  fixtures and existing page objects. Raw URLs, DOM text and response bodies
  stay out of the new evidence. Remove listeners on all exits.
- Persist the uncertainty before navigating. Let the timeout branch recover
  through the existing actionable dashboard probe and its hard-navigation
  fallback, with a no-login policy at both login branches. Preserve the
  original Page, BrowserContext and Browser. A redirect to sign-in or a need
  to restore the login ends this attempt's eligibility, even if another
  login could make a dashboard usable. Recheck sticky events and page state
  after the probe. A failed or unverifiable probe stops for review. Where the
  cause denotes session loss, retain it for the existing shadow after-review
  guard. On known rejection, DEC-075 off-receipt completion and mode 0,
  preserve the existing recovery policy.
- Use the existing known zero-stock stop if positively observed. An
  actionable dashboard establishes session fitness. Stock counts and stock
  deltas have no role in settlement or as a new numeric reserve.

### F733 · VERIFIED · A normal loop return can currently clear the streak

`process_all_niks` resets when no new hold appears. The duplicate return in
`process_single_nik` and handled technical errors therefore clear it today.
Use an explicit definitive-result signal from the existing success, known
rejection and terminal failed-puzzle branches. A positive terminal failed
puzzle is definitive under the Phase 3 contract and keeps its existing
within-customer behavior. A duplicate, excluded prior settlement, unreached
item or technical failure never breaks the streak. No change to the public
contract of `process_single_nik` is required. After each durable deferral,
increment the total and streak only once. Stop after two consecutive or
three total holds, whichever arrives first, before another customer starts.
Record which brake fired. If both fire together, the consecutive brake wins
as the reported cause. The underlying review history remains in order.

### F734 · VERIFIED · Batch finalization and recovery can both expose a held customer

The [reporter](../../src/reporting/transaction_report_coordinator.py) keeps
`error_label=sale_unconfirmed`, [the worker](../../api_worker.py) reduces that
to `error`, and [the batch store](../../src/database/app_store/batch_store.py)
retries it below the configured limit. `release_run_items` also returns every
interrupted `in_run` item to `pending`. DEC-075's operator fence and the
processor's per-instance sets both lose the confirmed exclusion after the
journal event is delivered and deleted.

Proposed boundary, to implement and test before adding continuation:

1. Mark mode-1 provenance in the durable checkpoint before any submit, with
   an internal API run reference for batch-originated attempts. Continue to
   recognize existing deferred events from DEC-075 without requiring new
   fields. The mode-1 operator claim fence covers active receipt checks as
   well as deferred and pending-delivery checks. A crash before `defer` then
   remains fenced. `prepare_delivery` independently rejects unresolved
   checkpoints under the writer lease.
2. In the mode-1 batch finalizer pass the unconfirmed classification, keep
   the item pending behind the operator fence, and preserve its attempt
   budget. Record its distinct outcome while pending. Use the journal, not a
   final report row, as authority when a worker died before finalization.
   The interrupted recovery path may release items to pending, but claim and
   intake remain fenced until settlement. Unreached items remain pending.
3. A manual confirmation delivers the ordinary receipt and completes the
   exact batch item while the journal still fences the operator. Target the
   same operator, run, batch and item in `pending` or `in_run`. An interrupted
   run or late finalizer cannot release a `done` item. If receipt delivery
   commits before the batch effect, replay validates the same receipt and
   retries the idempotent batch update before SQLite acknowledges the event.
   For older DEC-075 holds, use the existing report-run/operator association
   when unambiguous. A standalone run has no app batch effect. `no-sale`
   returns the exact item to `pending` without consuming its retry budget,
   then clears the event. If the run finalizes later, its `in_run` guard
   preserves the settlement. The resulting batch state survives
   `finish_if_done`.
4. Database selection and direct input see a settled sale exactly as they
   see an ordinary completed sale. Test using normal quota enforcement and
   shop submit counts. When quota delivery configuration is missing, check
   existing local journals before starting any browser. An operator with
   outstanding mode-1 work is directed to `recover_quota <operator> list`.

### F735 · VERIFIED · Durable deferral already has a report and journal boundary

`TransactionReporter._record_row` appends the terminal row before control
returns to the caller. `defer_review_hold` invokes
[the syncer](../../src/database/quota_delivery/report_syncer.py) for its
documented current event. [QuotaJournal.defer](../../src/database/quota_delivery/quota_journal.py)
makes deferral durable before releasing the pointer. Reuse this sequence.
If the process stops between the row and deferral, retain the active, open
attempt. If it stops after commit but before any in-memory update, restart
lists the deferred attempt. A new run owns an empty deferral set and can never
inherit the preceding run's allowance. Test both interruption windows and
the delivery-commit/acknowledgement window using the real journal in scratch.

### F736 · VERIFIED · Review state currently hides the stop cause

`AccountRunner` uses `needs_review` when there are durable holds, including
after a later error. `run_execution.finish_run` maps that status to
`sale_unconfirmed`. [The run summary](../../src/api/run_summary.py) exposes
only `dashboard_unusable` as a stop reason today. In mode-1 review results
retain those existing status semantics and project a separate review object
with the original durable hold count, fixed stop cause and a link to
`/v1/recovery`. Use a verified snapshot of the journal for interrupted-run
counts, with unavailable evidence distinct from zero. A run reaching the end
with holds shows `queue_completed`. A stopped run shows the actual brake,
unsafe-timeout cause, denied uncertainty, dashboard failure, stock stop,
owner stop or interruption as applicable. Keep the original report immutable.

### F737 · VERIFIED · Recovery already presents multiple events

Use the [Recovery inventory](../../src/controllers/recovery_review.py) for
live outstanding counts and per-event state, matching operator and report-run
reference where available. Historical hold count and currently outstanding
count can legitimately differ after a settlement. Add a conditional review
projection to the run record and summary, omitted on clean mode-0 responses.
Check the default OpenAPI payload alongside the run response comparisons.
Reuse the GUI's existing Recovery view from the run detail. Show count, stop
cause and a Recovery link carrying the operator and run where known. For an
operator with a run queued behind a journal fence, show the existing recovery
inventory status and its link without reclassifying the run. Keep masked
identity, evidence availability and existing explicit reveal intact. CLI
handles settlement for this phase.

### F738 · VERIFIED · Exit 3 can follow a successful requested action

[`recover_quota.main`](../../src/database/quota_delivery/recover_quota.py)
checks for remaining events after the requested action and delivery. For a
mode-1 event print its own outcome before the remaining-work guidance. A
verified delivered confirmation reports `Requested event confirmed and
delivered.` A persisted confirmation awaiting delivery reports `Requested
event confirmed. Delivery pending. Run drain.` A committed dismissal
reports `Requested event cleared as no sale.` Preserve exit 3 when another
event still needs a receipt check and keep the next-event command guidance.
Use durable state to distinguish pending delivery from delivery completed.
Keep rejection, unavailable, conflict and declined-action paths distinct.
Test recovery with the switch off and mode-1 events still outstanding.

### F739 · PARTIAL · Source-based test mapping for owner review

No existing expectation is proposed for replacement. Preserve the following
case IDs and their existing assertions. Phase B adds dedicated mode-1 cases
with the behaviors listed below. Source review identifies the candidates.
An actual before/after run is pending.

- `test_transaction_processor.py::test_unconfirmed_sale_stays_open_and_stops_the_operator`,
  `::test_unconfirmed_sale_preserves_actual_snapshot_failure`,
  `::test_unconfirmed_sale_on_a_blocked_dashboard_still_needs_review`, and
  `test_process_single_nik_paths.py::test_confirmation_timeout_then_blocked_dashboard_stops_for_review`
  keep their current stop assertions. Add `timeout_mode_0_stops`,
  `timeout_mode_1_healthy_holds` and `timeout_mode_1_unhealthy_stops`.
- `test_transaction_processor.py::test_review_flag_mode_1_flag_sale_flag_keeps_the_operator_running`,
  `::test_review_flag_mode_1_two_flags_in_a_row_stop_the_operator`,
  `::test_review_flag_mode_1_does_not_process_a_held_customer_again`, and
  `::test_review_flag_mode_1_crash_after_a_hold_still_needs_review` retain
  DEC-075 coverage. Add `third_total_hold_stops`,
  `duplicate_keeps_hold_streak` and `technical_failure_keeps_hold_streak`.
  `test_rekap_shadow.py::test_sale_without_receipt_route_is_counted_by_puzzle_attempts[1-False]`
  keeps its DEC-075 assertion mapping.
- `test_api_app_store_postgres.py::test_batch_outcomes_retries_and_finishing`
  and `::test_interrupted_run_releases_its_items` keep legacy retry/release
  assertions. Add `mode_1_batch_settlement` and
  `mode_1_interrupted_batch_settlement`, each with checks before and after
  `confirmed` and `no-sale`, plus database queue and direct input cases.
- `test_quota_crash_recovery.py::test_recovery_drain_delivers_known_outcomes_before_guiding_open_item`
  and `test_quota_receipts_postgres.py::test_deferred_resolution_replays_committed_receipt_and_preserves_other_hold`
  retain their current semantics. Add `mode_1_cli_action_succeeds_with_event_remaining`
  for both actions, and extend coverage in a new companion crash test for
  the settlement and exclusion effects. Existing assertion edits, if any
  emerge on execution, require a separate approval with exact node IDs.

### F740 · VERIFIED · Phase B evidence and acceptance gates

Run the failing tests first for each milestone and record the failing IDs,
then rerun them against the fix. Cover both modes through CLI and API and
verify the managed GUI inherits the effective setting. Include all allow-list
and denial branches, lost/closed/crashed page, disconnected browser, sign-out
before and during recovery, shop error, 429, failed dashboard, missing
journal/health, failed puzzle, order of durable writes, restart, another
operator and mixed runs. Assert shop submit counts from the synthetic shop,
including after interrupted-run settlement. Show the three-hold mixed run in
the API run record, summary and GUI and verify Recovery availability separately
from a zero count. Verify mode-0 files, API bytes and golden master after HK.

Kill mutations that admit a broad exception, reset on a duplicate, permit a
fourth hold, bypass health, proceed before durable deferral, retry a confirmed
batch item, or suppress the completed-action outcome on exit 3. Update
[the operator guide](../guides/how-to-use-taskbot.md) with end-of-run settlement
steps only after the designed behavior exists.

## Phase B evidence

### Test mapping

The original cases in F739 keep their assertions. The new contract tests in
`test_transaction_processor.py` cover mode 0 and mode 1, denied results,
unhealthy recovery, definitive failed puzzle, duplicate and technical failure
streaks, three total holds, a report that survives failed deferral, and both
successful CLI actions returning exit 3. The existing abrupt-process test in
`test_deferred_quota_journal.py` still checks the window after durable deferral
and before the in-memory active pointer clears. The new
`test_report_and_checkpoint_survive_process_exit_before_defer` kills its process
after the real reporter writes the unconfirmed row. A fresh process sees both
the report and the open checkpoint, and the operator remains fenced.

`test_mode_1_batch_settlement_prevents_retry_after_confirmed_delivery`
exercises normal finalization, interrupted-run release and late finalization
against an isolated PostgreSQL database. Each case retains the fence before
settlement and across a simulated process crash after PostgreSQL commit and
before SQLite acknowledgement. Replay leaves one receipt, completes the
original batch item once, and reoffers only the item settled as no sale.
Submit counts are read from the independent loopback dummy shop across both
attempts. The test database was dropped after execution.

`test_confirmation_timeout_with_live_dashboard_at_normal_account_entry`
exercises the real Firefox account path in both modes on the loopback shop.
Mode 0 stops after one customer lookup and one submit. Mode 1 records the hold,
looks up the next customer, and shows one hold and `queue_completed`. The
follow-up customer's known rejection does not submit a second sale.

`test_mode_1_summary_and_record_expose_hold_count_without_changing_legacy_bytes`
checks the HTTP run record, summary, stable mode-0 summary bytes and ETag.
The GUI's new `recovery_link_filters_to_the_run_and_clears_a_previous_selection`
case verifies run-scoped navigation and privacy state reset. The existing
Recovery contract retains incomplete-evidence and explicit reveal coverage.

### Red runs and mutations

- Four red cases initially showed the lost retry budget, missing active
  checkpoint fence, and lost fence when quota configuration was removed in
  either mode. The batch and fence tests subsequently passed.
- The timeout continuation, duplicate and total-cap tests produced three
  failures with one mode-0 test already passing. Both CLI confirmation cases
  initially returned exit 3 with no output for the requested action.
- Seven mutations failed their expected regression cases: admitting
  `confirmation_error`, clearing the streak on duplicate return, raising the
  total cap from three to four, bypassing the timeout health veto, marking
  continuation despite failed deferral, leaving a confirmed batch item pending
  (all three PostgreSQL variants), and suppressing the successful no-sale
  action message on exit 3. The source changes were restored after each run.

### Candidates kept

- The exact two-reason allow-list, with positive same-session dashboard
  recovery for timeouts and bounded hold counts.
- The original journal and receipt writer, with an idempotent exact-batch
  effect before acknowledging the journal. The owner declined a permanent
  customer exclusion. Database-selected and direct input keep the ordinary
  completed-sale behavior.
- The existing Recovery inventory and CLI settlement. Run views add the
  historical hold count and stop cause, then link to live Recovery evidence.

### Verification on December 10–11

Commands used `PYTHON_DOTENV_DISABLED=1`, a private `LOCALAPPDATA`, a private
pytest base directory and the installed Playwright browser path.

- `uv run --locked python -m pytest tests/contract/test_api_app_store_postgres.py -k mode_1_batch_settlement -q`
  passed all three cases with `TASKBOT_QUOTA_TEST_DB=taskbot_quota_test_uc_b8866506`.
  The preflight verified PostgreSQL at `127.0.0.1:55432`, cluster
  `taskbot_phase1` and the exact database name. The cluster remained running.
- `uv run --locked python -m pytest tests/integration/test_rekap_shadow.py -k confirmation_timeout_with_live_dashboard_at_normal_account_entry -q`
  passed both modes through Firefox and the loopback shop.
- `cargo test --locked --manifest-path gui/Cargo.toml --lib --quiet` passed
  268 tests with 5 ignored. The build used a private `CARGO_TARGET_DIR`.
- The Python health, API summary, Recovery and supervisor contracts passed
  alongside the processor, journal and browser confirmation cases in the
  173-case focused run.
- `uv run --locked python -m pytest tests/unit/test_manual_review_batch.py -q`
  passed all six cases, including the abrupt exit before deferral.
- The changed Python files passed Ruff format and lint checks. `uv run
  --locked mypy .` passed across 331 source files. Markdown lint passed on the
  activity note, operator guide and findings index.

### Compatibility failures and fixes

The initial `uv run --locked python -m pytest tests/unit tests/contract -q`
run recorded 2,919 passed, 147 skipped and the following three failures in
590 seconds.

- `tests/unit/test_database_report_syncer.py::test_main_import_constructor_and_shared_setup_lock`
  caught `_api_run_id=None` in the default syncer's instance fields. Commit
  `05b3985` made `None` a class default and writes the instance field only
  when the API worker supplies a run reference.
- `tests/contract/test_terminal_client_http.py::test_summary_304_is_reused`
  returned exit code 4. The HTTP handler read `run.counts` directly even
  when the summary loader had already supplied the complete legacy payload.
  The test's stand-in run has no `counts` attribute, so the first summary
  request failed before the watcher could reuse its ETag. Commit `40a8b54`
  moved the metadata lookup to `load_projected_summary`. The HTTP handler
  now chooses the response model from the projected payload.
- `tests/contract/test_terminal_client_http.py::test_summary_if_none_match`
  received a response without an ETag. The same direct `run.counts` lookup
  failed on the first GET before `_conditional_summary` could hash the
  payload. Commit `40a8b54` restored that legacy request path through the
  projected payload and the existing conditional response function.

`uv run --locked python -m pytest tests/unit/test_database_report_syncer.py tests/unit/test_manual_review_batch.py -q`
then passed all 35 cases. The follow-up `uv run --locked python -m pytest
tests/contract/test_terminal_client_http.py tests/contract/test_api_run_summary.py
tests/contract/test_rekap_summary.py -q` passed all 30 cases. The full offline
set has yet to be rerun after the fixes.

`git diff f8daad7 -- tests/` reports 721 insertions across six Python test
files and zero removed lines. No existing assertion line changed. The three
failing test functions are unchanged.

The preflight and focused runs did not launch either harness PowerShell
entry point or bind the API's reserved port. The switch-off golden master
and archived replay still require coordinator release of HK and a slot.
The latest PostgreSQL readiness probe reported rejecting connections. The
probe made no database change and the cluster was left alone. Automatic
command review also blocked recursive removal of the verified task-owned
`taskbot-uc-b8866506-cargo` scratch directory. It remains under the system
temporary directory.

### Verification after the HK merge

Merged Forge `d2c0431` at `d356c2f`. The findings index conflict resolved to
561 unique IDs and preserved the findings from both branches. The test diff
from `d2c0431` has the same 721 added lines and zero removals as the earlier
comparison.

- The focused offline pytest run passed 310 cases across the sale processor,
  session health, batch fence, journal and crash recovery, summary HTTP,
  terminal client and worker supervisor contracts.
- The two mode cases in `test_confirmation_timeout_with_live_dashboard_at_normal_account_entry`
  passed again in Firefox on loopback.
- `cargo test --locked --manifest-path gui/Cargo.toml --lib recovery_tests --quiet`
  passed 10 cases. Cargo formatting passed.
- Ruff lint and format checks passed on the branch's 22 changed Python files.
  Mypy passed across 333 files. Markdown lint passed on the activity note
  and findings index.

RS4 held the PostgreSQL slot during these checks. The database-backed
verification ran after the coordinator handed over the slot.

### Mode-0 harness and golden master

The PostgreSQL readiness probe on `127.0.0.1:55432` succeeded before the
serialized run. Code was frozen at the `d356c2f` merge for this gate, followed
by documentation-only commits. The invocation mode was
`TASKBOT_QUOTA_DEFERRED_EVENTS=0`. The PowerShell wrappers clear inherited
application settings and the isolated subprocess uses the default-off switch.

- `tests/harness/run.ps1 -Case <case> -Artifact <fresh-verification-path>`
  passed all 38 workflow cases, including the 20 `api_*` cases and
  `api_parity`. `review_audit` was queued last and never launched.
- `tests/harness/replay_external.ps1 -Mode <mode> -Output <fresh-verification-path> [-Case <case>]`
  passed 21 invocations across `golden`, `paired`, `routes`, `month`,
  `persistence`, `recovery` and `workers`. The golden run passed seven raw
  comparisons of eight business files each, for 56 byte-for-byte matches.
  Each of the 59 passing rows in `case-results.csv` has matching before and
  after `.postmaster.json` evidence. All 60 started invocations saw the same
  postmaster at entry.
- `tests/harness/replay_external.ps1 -Mode postgres` exited 1. The connection
  closed unexpectedly in `postgres_contracts.run` and the wrapper recorded
  no postmaster after the case. The next `pg_isready -h 127.0.0.1 -p 55432`
  reported `no response`. The evidence establishes the disappearance during
  that invocation. The cause and disposable-resource cleanup for the failed
  case remain unverified. The cluster was left stopped.
- The runner stopped before `review_audit` could write
  `t5-run-manifest.json`. A fresh SHA-256 comparison matched the pre-audit
  digest, so the shared manifest is intact.

The coordinator attributed the outage to a Windows restart initiated from
the Start menu (Windows event 1074). The owner restored the cluster and
reassigned the slot for the two outstanding checks. The original handoff
reply was blocked when the Orca launcher could not find the adjacent
`Orca.exe`. The launcher was available again after the restart.

### Replay and catalog audit after restart

The retry evidence is under Phase 1 verification in
`uc-b8866506-retry-20261211-153202`. Only the two remaining checks ran.

- `tests/harness/replay_external.ps1 -Mode postgres -Output <retry-path>`
  exited 0. The five contract modules passed all 112 tests. The JUnit totals
  were 28 app-store, 66 API HTTP, 2 DB1 queue, 10 customer views, and 6 quota
  receipt tests. The original failed invocation remains in the evidence.
- `tests/harness/run.ps1 -Case review_audit -Artifact <retry-audit-path>`
  exited 1. Its catalog recorded zero test roles, one test database, and a
  passed `FORCE` cleanup exercise. The remaining database name did not match
  any line of this task's original interrupted replay logs. Ownership and
  cleanup remain open. No database was removed outside the tracked checks.
- The postmaster PID and creation time matched before and after both reruns
  and across them. The closing `pg_isready -h 127.0.0.1 -p 55432` returned
  `accepting connections`. The shared manifest SHA-256 matched both the
  pre-audit value and the value from the original slot.

### Catalog audit after interrupted-fixture cleanup

The catalog identified `taskbot_quota_test_7817b2151fdf`. PostgreSQL mapped it
to the default tablespace and OID `1857275`. The OID folder was created at
`2026-12-11T10:28:26.365828+07:00`, after the interrupted replay started at
`10:28:14.0371103+07:00` and before Windows event 1074 at
`10:29:52.4780474+07:00`. The name matches the harness fixture allow-list.

After the coordinator authorized cleanup of a matching fixture, I rechecked
the name, OID, creation window, and cluster identity. I used the harness's
`DROP DATABASE ... WITH (FORCE)` cleanup path and confirmed the catalog no
longer contained the fixture. A single rerun of `tests/harness/run.ps1 -Case
review_audit -Artifact <fresh-audit-path>` exited 0. It found zero test
databases, zero test roles, and passed the `FORCE` cleanup exercise. The
audit evidence is `t5-review-audit-uc-b8866506-after-orphan-cleanup` under
Phase 1 verification. The shared manifest was restored byte for byte and
matched its original SHA-256. The same restarted postmaster handled the
replay and both audits, and the closing readiness probe returned
`accepting connections` on port 55432.

All 39 tracked cases and 22 replay cases passed across the attempts. The
mode-0 golden master matched 56 business files byte for byte. The work
remains scoped to supervised manual settlement under DEC-077.

## RUC fix-up

### Red runs and mutation checks

- `test_mode_zero_ignores_unreadable_foreign_journal_without_quota_delivery`
  failed in both variants before the fix. An empty hashed folder and an
  invalid SQLite file each raised the operator's recovery instruction. The
  reader now fences only when it actually read a review event for this
  operator. This restores the `d2c0431` proceed behavior for unreadable
  journals and retains the tested switch-off fence for readable holds.
- The `_customer_outcomes` tests failed before the helper existed. They
  exercise the helper used by `api_worker` in both modes. A held row reaches
  the batch store as `sale_unconfirmed` in mode 1 and `error` in mode 0.
- `test_confirmed_cli_distinguishes_receipt_delivery_from_pending_batch`
  failed with exit 1 and `Delivery pending` after a successful receipt
  write. The syncer now marks the partial result, and recovery reports
  `Receipt delivered. Batch settlement pending.` with exit 9, preserving
  the event for `drain`.
- The settlement and real processor-health cases passed on the existing
  implementation. Their red runs were deliberate mutations. M1 left a
  confirmed item pending and M8 allowed a completed item to update again.
  Both failed the new mock-cursor contract. M3 dropped the worker's held
  status and M9 omitted the no-sale batch release. Each failed its new
  offline test. M10 bypassed the real processor health veto, and all five
  end-to-end processor variants failed. Reintroducing unreadable-folder
  fencing and suppressing the batch-pending CLI result also failed their
  new cases. The original source was restored after each mutation.

### Count semantics and candidate scope

The API keeps `hold_count` and documents it as events to settle, including
an undeferred event that stopped the run. The processor tests prove that
an unhealthy timeout yields one event to settle and zero deferred holds.
The GUI labels the number **Events to settle**. Its transport test covers
a known stop cause, an unknown cause and a missing Recovery path. The
operator guide now names the definitive failed puzzle, per-run reset, and
the two forms of pending settlement.

The changed fence helper is called only when quota delivery has no manager.
The tracked pilot, recovery and API harnesses provision a test database and
configure the quota writer. `api_db_missing` removes the preview login while
keeping quota delivery configured. The new offline regression exercises the
affected no-manager path, so no PostgreSQL slot was needed for the fix-up.

### RUC verification

The fix-up is `0bbb7ec` on the merged branch. The focused offline pytest
selection passed 323 tests, and
`cargo test --locked --offline --manifest-path gui/Cargo.toml --lib run_review_maps_known --quiet`
passed the new GUI transport case. `uv run --locked ruff format --check .`
checked 343 files, `uv run --locked ruff check .` passed, and `uv run --locked
mypy .` passed across 335 source files. Markdown lint passed for this note,
the guide and the findings index. The test diff from the merge has no
removed or replaced assertion lines.

The full offline run uses `uv run --locked python -m pytest -q -p no:randomly`
with a private `--basetemp`, disabled dotenv loading and no PostgreSQL opt-in.
It exited 0 after 2,032 seconds with 3,116 passed and 150 skipped. Automatic
command review blocked removing the task-owned Cargo scratch target.

### F742 · VERIFIED · Unsettled sales keep their batch available for settlement

Commit `5de9510` closes [R1](../plans/2026-12-12-accepted-risks.md#r1--a-held-customer-can-be-queued-again-after-their-batch-is-deleted)
for recorded batch holds. Deletion and retention share the held-item predicate
for pending and in-run items with the `sale_unconfirmed` outcome. The active-run
check still takes precedence on DELETE. The HTTP response uses status 409 and
code `batch_has_held_sale`. The GUI displays the recovery instruction for that
code. The OpenAPI error envelope represents conflict codes as strings.

The six R1 Python cases failed on the merged baseline. DELETE proceeded for all
four pending and in-run settlement variants, retention expired four batches
instead of two, and the HTTP route returned 204. The Rust transport test failed
because the GUI displayed a generic conflict notice. All six Python cases passed
with the guard. The DELETE cases exercise successful deletion after both
confirmed and no-sale settlement. Retention still expires ordinary and terminal
batches. Removing the DELETE guard failed the HTTP case. Removing the retention
guard or omitting `in_run` from the shared condition failed the retention case.

The offline batch fixture executes the SQL predicate and updates in SQLite with
time and locking syntax adapted for the fixture. The HTTP test uses the ordinary
DELETE route. PostgreSQL, the harness and the golden master were outside the
allocated slot for this fix-up.

The following focused rerun passed 77 tests with 15 skipped in 56.27 seconds.

```powershell
uv run --locked python -m pytest -q -p no:randomly --basetemp <private-pytest-dir> `
    tests/contract/test_batch_held_sale.py tests/unit/test_manual_review_batch.py `
    tests/contract/test_api_http.py tests/contract/test_api_run_summary.py
```

`cargo test --locked --offline --manifest-path gui/Cargo.toml --lib write_transport::tests --quiet`
passed both transport tests. The full GUI library suite initially passed 268,
failed two launcher tests and ignored five. A serial retry with loopback listed
in `NO_PROXY` passed 269, failed one and ignored five. The remaining
`backend::tests::monitor_requires_confirmation_for_running_and_queued_work`
failure also reproduced independently with pre-R1 `write_transport.rs` from
`14e9c7a`, where the launcher returned `Some((Close, Unknown))`.

Ruff format checked 344 files, Ruff lint passed and mypy passed across 336
source files. The GUI formatting check and Markdown lint passed. The findings
index has 569 unique and sorted IDs. The RUC test diff from `4d76bfe` removes
or replaces no existing Python or Rust assertions.

The full post-R1 offline suite exited 0 with **3,122 passed and 150 skipped**
in 1,975.72 seconds. It used the task-owned scratch `LOCALAPPDATA`, disabled
dotenv loading, the installed Playwright browser path and no PostgreSQL opt-in.

```powershell
uv run --locked python -m pytest -q -p no:randomly --basetemp <private-pytest-dir> `
    --tb=short --show-capture=no
```

### Follow-up PostgreSQL slot and Forge comparison

The follow-up slot tests code at `2ecfc01`. The first `pg_isready -h 127.0.0.1
-p 55432` returned `accepting connections`. The run evidence is under
`uc-cf7c2bc86d67-fixup` in Phase 1 verification. The supplemental runner used
the harness's disposable `taskbot_quota_test_` database and its allow-list,
with the real application migration applied by the contract fixture.

`run-supplement.ps1` ran `uv run --locked python -m pytest` against the six
tracked `test_batch_held_sale.py` cases, six companion cases on PostgreSQL,
and 28 `test_api_app_store_postgres.py` cases, including the confirmed and
no-sale settlement checks. All 40 passed in 76.44 seconds. The companion
cases exercise deletion before and after either settlement, retention and
HTTP DELETE on PostgreSQL. The closing catalog verified that the supplemental
database was dropped. `supplemental-contracts.postmaster.json` records
matching PID and start time before and after.

The launcher failure did not reproduce on Forge `4180b4e`. The exact
`backend::tests::monitor_requires_confirmation_for_running_and_queued_work`
test passed all four runs against a clean Git archive of the Forge GUI.
The full serial Forge library suite passed 269 tests with five ignored.
The same exact launcher test passed both targeted reruns on `2ecfc01`.
The comparison used `cargo test --locked --offline --manifest-path
<gui-manifest> --lib --quiet` and `-- --test-threads=1`, with loopback in
`NO_PROXY`. The targeted cases also used `--exact`.

#### Switch-off harness, external replays and cleanup

The isolated PowerShell launchers ran with `TASKBOT_QUOTA_DEFERRED_EVENTS=0`
at invocation and the default-off switch in their clean child environment.
The verification commands and results were as follows.

- `tests/harness/run.ps1 -Case <case> -Artifact <fresh-verification-path>`
  passed all 39 cases, including all 20 API cases and `api_parity`. The
  first `review_audit` invocation rejected the nested artifact path with
  exit 2 before auditing. A fresh, top-level `t5-review-audit-uc-cf7c2bc86d67-fixup`
  path satisfied the audit's path check, and the retry exited 0.
- `tests/harness/replay_external.ps1 -Mode <mode> -Output <fresh-verification-path> [-Case <case>]`
  passed 22 invocations covering all eight modes. `postgres` passed all
  112 tests across five opt-in contract modules. `golden` matched 56 business
  files byte for byte across seven raw comparisons.
- The final audit found zero disposable test databases and zero test roles.
  Its `FORCE` cleanup check passed. The shared `t5-run-manifest.json` was
  restored from its pre-run copy and compared byte for byte. The before and
  after SHA-256 was `A85AD13D67A8D00141815B3D6F5151E41BBEF5DE152E36270406BA9938C85B9E`.

All 62 tracked attempts, including the rejected audit invocation, and the
supplemental run kept postmaster PID `29064` with start time
`2026-12-11T15:12:25.5599534Z`. The closing `pg_isready -h 127.0.0.1 -p 55432`
returned `accepting connections`. No cluster restart was performed. The
case results, JUnit reports and postmaster evidence remain under Phase 1
verification. Automated command review blocked recursive cleanup of the
temporary Forge GUI archive. The database catalog cleanup succeeded.
