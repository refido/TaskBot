# Reconcile-only recovery command (P3)

Branch `refido/rekap-p2-reconcile`, based on local `forge` at `3adb8fc`.
Package P3 of the
[settlement and continuation plan](../plans/2026-12-06-plan-rekap-settlement-continuation.md#p3--reconcile-only-recovery-command).
Findings F583 to F587.

## Progress

- Done: `scripts/rekap_reconcile.py` with its switch
  `TASKBOT_REKAP_RECOVERY` (default 0), the shared validation in
  `recover_quota.py`, unit tests against fakes, a loopback dummy-shop
  integration test (4 cases), mutations and the owner guide entry. First
  round ended at `673d2d3` (review RQ3: changes requested).
- RQ3 round: done. Commit `27e63bf` fixes S1 to S4, N1 and N2 (see
  **Review RQ3 fixes**). The command now binds to P1 at `63396e8` and P4
  at `55ba907` by their real names, so the integrator needs no adapter.
  103 unit cases, 4 loopback cases, 2 contract cases and 23 mutations.
- The command cannot run in production yet. Its default dependencies
  refuse until P1, P4 and P5 are joined (see **Contract** and
  **Registration request**).
- Not run: the external golden master and PostgreSQL contracts. The test
  cluster was not allocated to this task. See **Limitations**.

## Review RQ3 fixes

| Item | Fix | Tests |
| --- | --- | --- |
| S1 dry run wrote files and migrated a legacy journal | `recover_quota.probe_journal` reads `pending.sqlite3` with a read-only SQLite URI before the lease opens. A missing journal or one without the `deferred` column is refused in both modes, so nothing is created or migrated. The engine factory receives `EngineScope(dry_run=True)` and must open P1's store without writing (registration request). | `test_missing_journal_is_refused_and_no_file_is_created`, `test_legacy_journal_is_refused_and_left_byte_identical`, `test_dry_run_on_a_deferred_journal_changes_no_file`, `test_probe_reads_the_journal_format_without_opening_it` compare every file's bytes and the directory listing |
| S2 login guard lifted before the read guard | `reader.install()` runs first, then `unroute` of the login guard. Playwright uses the route registered last, so the reader's guard takes over with no gap. | `test_read_guard_is_installed_before_the_login_guard_is_lifted` records route order and asserts no moment without a route |
| S3 holds were replayed forever, and `--run A --event X` could replay another run's event | Only a record whose verdict is in P1's `FINAL_VERDICTS` and whose state is not `complete` is replayed. A recorded hold (`HOLD_VERDICTS`) is decided again from fresh reads. Every selected event must be in the run's held set, and a record's `run_id` and `operator_id` must match the run. | `test_recorded_hold_is_decided_again_with_fresh_evidence`, `test_unfinished_hold_is_decided_again_not_replayed`, `test_pending_decision_of_another_run_is_never_resumed`, `test_record_of_another_run_under_this_run_is_refused`, `test_completed_final_decision_is_left_alone` |
| S4 invented contracts | P1 and P4 are imported by module name. The command calls `Settlement.plan`, `settle`, `replay` and `store.get`, and builds P1's `Observation` from P4's `DayGate` plus the exact search and detail. `SettlementHeld` holds that one event and the loop continues. P5's needs are listed as a request, not invented. | Evidence tests, `test_settlement_held_holds_that_event_and_continues`, `test_rekap_reconcile_contracts.py` against the real modules |
| N1 `assert` as a guard | Explicit `Refused` when the manager has no targets. | `test_manager_without_targets_is_refused_without_assert` |
| N2 Ctrl+C before the journal opened printed a traceback | `main` catches `KeyboardInterrupt` and exits 130 with one line. | `test_interruption_before_the_journal_opens_exits_cleanly` (3 stages) |

Changed tests: the first-round unit tests were written against my own
first-round Protocols, which RQ3 replaced. Each kept its intent under the
new contract; the before/after mapping is:

| First round | RQ3 round |
| --- | --- |
| `test_missing_package_contract_refuses_before_login[run_scope/day_check/settlement]` | `test_missing_package_refuses_before_login` with six factories |
| `test_dry_run_is_the_default_and_changes_nothing` | `test_dry_run_is_the_default_and_only_plans` |
| `test_each_touched_wib_day_is_checked_once` | `test_union_of_attempt_days_is_checked_once` (days now come from P4's `LocalSale.days`) |
| `test_apply_hands_each_decision_to_the_settlement_engine` | `test_apply_settles_each_event_through_the_engine` |
| `test_hold_decisions_are_never_applied` | `test_holds_are_settled_so_p1_records_their_effects` (P1 holds have report and batch effects) |
| `test_malformed_decisions_are_held` | `test_inconsistent_plans_are_held` (event ID, verdict, reason code) |
| `test_reason_codes_are_allow_listed_in_output` | `test_unlisted_reasons_are_masked_in_output` |
| `test_unusable_day_holds_without_an_evidence_decision` | `test_day_gate_hold_skips_the_search` |
| `test_read_failure_holds_everything_and_applies_nothing` | `test_read_failure_holds_everything_and_decides_nothing` |
| `test_restart_resumes_the_recorded_decision_without_new_evidence` | `test_restart_resumes_the_final_decision_without_new_evidence` |
| `test_dry_run_reports_a_pending_decision_without_applying_it` | `test_dry_run_reports_a_pending_final_decision_without_applying_it` |
| `test_pending_decision_of_another_run_is_not_resumed` | `test_pending_decision_of_another_run_is_never_resumed` (stronger) |

All other first-round tests are unchanged apart from the fakes they use.

## What the command does

`uv run --locked python -m scripts.rekap_reconcile --operator <id> --run <report run ID> [--event <event ID> ...] [--apply]`

It runs these checks in order before any login or shop read:

1. `TASKBOT_REKAP_RECOVERY=1` and `TASKBOT_QUOTA_DEFERRED_EVENTS=1`.
   `--apply` also needs `TASKBOT_REKAP_SETTLEMENT=1`. `DEBUG`, `PWDEBUG`
   and `TASKBOT_INTERACTION_DEBUG` must be off, because the guarded read
   refuses to run under them.
2. The operator has a configured login, and the shop address passes the
   reader's `shop_origins` check (HTTPS, or loopback `127.0.0.1` over HTTP).
   It has no user info, query or fragment. The read limits
   `TASKBOT_REKAP_*` are valid. The operator has a database destination.
3. P1 and P4 import, and the P5 sources, engine factory and policy exist.
4. The journal is probed read-only. A missing or legacy journal is refused
   (exit 2). Nothing has been opened or written at this point.
5. The command opens the operator's quota journal with the same writer
   lease TaskBot uses. A held lease means TaskBot or another recovery
   command is running, and the command exits 5. It keeps the lease until
   it exits, so TaskBot's worker skips that operator meanwhile
   (`journal_lease_free` in `run_execution.py`).
6. P5 reports no queued or running run for the operator (the fence).
   Otherwise the command exits 5.
7. The run exists, belongs to this operator, has the same destination table
   and has a terminal state (`completed`, `completed_with_errors`, `failed`,
   `needs_review`, `cancelled`). Without `--run`, the run is the one named
   in the selected events' journal source paths, which must agree.
8. The engine factory builds P1's `Settlement` for
   `EngineScope(operator, run, dry_run)`.

Then it sorts the selected events (default: the run's held set):

- **Final decision recorded.** P1's store has a `sold` or `not_sold`
  record for the event that is not `complete`. With `--apply` the command
  calls `Settlement.replay` with no login and no new evidence. A dry run
  only reports it. This also covers an event whose journal row W2's
  resolver already deleted. A complete final record is left alone.
- **Hold recorded, or no record.** The event must be open in the journal,
  recorded by this operator and by this run (journal source path). It is
  decided from fresh evidence.
- **Incomplete provenance.** No valid `started_at` with an offset (the
  manual recovery rule), or P5 has no `LocalSale` for the event. P1 gets an
  unavailable observation and holds it; no login is needed.
- **Evidence needed.** The command logs in once in a fresh browser. It
  blocks service workers, leaves WebSockets unconnected and allows only
  the shop origins until the guarded `BrowserReader` is installed. Then
  P4's `check_days` checks the union of the attempts' WIB days once.

P3 builds each attempt's P1 `Observation`:

| Evidence | Value |
| --- | --- |
| P4 `DayGate.hold_reason(sale)` set | unavailable observation, printed with P4's reason; no search |
| exact `reader.search(day, number)` on each of the sale's days | candidates are rows that `LocalSale.owns` places in the attempt window |
| `owns` raises (`attempt_boundary_unavailable`) | `Search.UNAVAILABLE`, `Detail.UNAVAILABLE` |
| more than one owned row, or an owned row missing from P4's day snapshot | `Search.AMBIGUOUS` |
| no owned row | `Search.EMPTY`, `Detail.NONE`, with `NegativeChecks` |
| one owned row | `Search.UNIQUE`, then `reader.detail` and `detail_matches`: `MATCH` with the canonical `transactionId`, `CONFLICT`, or `UNAVAILABLE` on a pagination or receipt error |
| stock, receipt | `Stock.UNKNOWN` (no owner-approved rule), `Receipt.ABSENT` (recovery has no receipt capture) |
| `day_safe` | `DayGate.ready(sale)` |

`NegativeChecks` for an empty search: seconds since the attempt finished,
`fresh_day_complete` over the sale's days with `not_before` = finish time
plus the policy's `visibility_horizon_seconds`, and one exact recheck when
the search ran after `not_before`.

A dry run calls only `Settlement.plan`. With `--apply` the command calls
`plan`, checks the command it returns (same event ID, verdict in
`VERDICTS`, reason in `REASON_CODES`; a new `not_sold` needs
`TASKBOT_REKAP_NO_SALE=1`), then `settle` with the same evidence. Holds are
settled too, so P1 records their report and batch effects.
`SettlementHeld` holds that event with its reason and the loop continues.
Any other engine error holds the event as `apply_failed` and the rest as
`apply_stopped`. The command never calls W2's resolver, `dismiss_no_sale`
or the journal itself.

Any read failure discards all evidence from that session and holds all
those events with the failure code before P1 sees them. Read failures
include lost session, throttling, an exhausted time or request budget, a
browser error or a failed login. Interruption (Ctrl+C) at any point exits
130 with one line, nothing applied and the lease released.

Exit codes: 0 means nothing is left held in the selected scope. 2 means a
prerequisite failed and nothing was read or changed. 3 means some events
stay held. 5 means TaskBot or another command holds the operator. 130
means interrupted.

Output: one line per event (`<event ID> <verdict> <reason>`) with P1's
verdict values, totals `sold`, `not_sold`, `held` (P1's `HOLD_VERDICTS`),
`resumed`, and reason counts. Reason codes must match
`[a-z][a-z0-9_]{0,63}`, or they print as `unlisted_reason`. Customer
numbers, names, receipt identities and raw errors are never printed. The
original stop cause is printed from P5 and never written.

## Contract

Defined in `scripts/rekap_reconcile.py`.

### P1 settlement engine (canonical `63396e8`)

Imported as `src.business_workflow.operator_run.rekap_settlement`. Names
used: `Verdict`, `Search`, `Detail`, `Stock`, `Receipt`,
`NegativeChecks`, `Observation`, `SettlementHeld`, `VERDICTS`,
`FINAL_VERDICTS`, `HOLD_VERDICTS`, `REASON_CODES`. The engine is P1's
`Settlement`, called as:

```python
settlement.plan(event_id, observation, policy)    # dry run and pre-check
settlement.settle(event_id, observation, policy)  # --apply
settlement.replay(event_id)                       # final record, not complete
settlement.store.get(event_id)  # SettlementRecord(command, state) or None
```

The command reads `record.command.event_id`, `operator_id`, `run_id`,
`verdict`, `reason` and `record.state`.
`tests/unit/test_rekap_reconcile_contracts.py` pins these names and
signatures with `pytest.importorskip`. It skips on this branch and passed
against a scratch overlay of the P1 (`63396e8`) and P4 (`55ba907`) files.

### P4 day check (canonical `55ba907`)

Imported as `src.business_workflow.operator_run.rekap_day`. Names used:
`DayPolicy.from_settings(settings)`, `collect_history(days, pages)`,
`check_days(reader, days, history, policy, *, clock)`, the returned
`DayGate` (`results[day].rows`, `policy`, `hold_reason(sale)`,
`ready(sale)`), `fresh_day_complete(gate, day, sale, *, not_before)`, and
`LocalSale` (`event_id`, `finished`, `days(policy)`, `owns(row, policy)`).

### Factories in `Dependencies`

```python
settlement_module: Callable[[], ModuleType]      # P1, by name
day_module: Callable[[], ModuleType]             # P4, by name
run_scope: Callable[[OperatorDatabaseManager], RunScope]      # P5
history: Callable[[OperatorDatabaseManager], HistorySource]   # P5
engine: Callable[[QuotaJournal, DatabaseReportSyncer, EngineScope], Settlement]
policy: Callable[[], Policy]                     # owner-approved P1 policy
clock: Callable[[], datetime]
```

`EngineScope(operator_id, run_id, dry_run)`. `run_id` is the report run
ID. The integrator builds P1's `SettlementStore` and `Settlement` with its
`SettlementContext` from it.

### Shared validation in `recover_quota.py`

- `open_recovery_journal(..., allow_deferrals=False)` gains the keyword.
  The existing CLI passes nothing, so its behavior is unchanged.
- `require_open_payload(journal, manager, event_id)` runs
  `require_open_event` and then loads the payload. `confirm_recovery` and
  `dismiss_no_sale` now call it, with the same order and errors as before.
- `attempt_start(value)` is the attempt-start check that was inside
  `_validated_receipt_time`, with the same message.
- `_event_error_message` is now `event_error_message`. It had one internal
  caller.
- RQ3: `JournalFormat`, `journal_destination(manager, operator_id)` and
  `probe_journal(manager, operator_id)`. The probe finds the journal folder
  the way `QuotaJournal` does and opens `pending.sqlite3` with
  `mode=ro`. It reports `missing` (no file or no `events` table),
  `legacy` (no `deferred` column) or `deferred`. It creates nothing.

## Registration request

For P5 (`refido/rekap-p2-reporting`), exactly what P3 needs:

- `RunScope.operator_busy(operator_id) -> bool`: a queued or running run
  exists for the operator.
- `RunScope.stopped_run(run_id) -> StoppedRun | None`, keyed by the
  report run ID (the folder name under `reports/`, which the journal
  records in each event's source path). CLI and API runs both resolve to
  it. `StoppedRun` has `run_id`, `operator_id`, `legacy_table`, `state`
  (run_store status), `stop_reason` (read only) and `held_event_ids`: the
  run's held set as journal event IDs.
- `HistorySource.sale(event_id) -> LocalSale | None` and
  `HistorySource.pages(operator_id, days) -> Iterable[HistoryPage]`, P4's
  types, across runs.

For P1 and the integrator:

- `engine` with `EngineScope.dry_run=True` must open the settlement store
  without writing. P1's `SettlementStore` creates `settlement.sqlite3`
  today; it needs a read-only open (or the factory skips the store when
  the file is missing), otherwise a dry run writes a file.
- `SettlementContext.run_id` must be the report run ID, so
  `record.command.run_id` matches `StoppedRun.run_id`. `item_ref` per
  event is still open.
- `policy` returns the owner-approved P1 `Policy`; the no-sale numbers
  wait for the pilot.

For P2, the in-run hook: persist `pre_click` per event. Without it every
`LocalSale` raises `attempt_boundary_unavailable` and every event holds.

Housekeeping:

- Add `scripts.rekap_reconcile` to the strict mypy module list.
- Add to `.env.example`, default 0: `TASKBOT_REKAP_RECOVERY=0`.

## F583 — VERIFIED — Prerequisites are checked before any login or read

`test_switches_are_checked_before_anything_else` covers every switch and
debug variable. It asserts that no dependency factory was called, no login
happened and every journal file is byte-identical. Other tests refuse a
bad shop address or a missing login before the run scope exists. They also
refuse an unknown database operator, a manager with no targets, a missing
P1 or P4 module or P5 factory, and the unjoined `default_dependencies`. A
live lease and an active run each exit 5 with no login. After a fence
refusal the lease is free again. While reading, the command still holds
the lease (`test_command_holds_the_writer_lease_while_reading`). These
tests also refuse before any login:

- a foreign run: missing, another operator, another table, or queued or
  running;
- an event of another run, or events of two runs without `--run`;
- an event whose journal source names another run;
- an event the run does not hold;
- an unknown event, with the existing recovery guidance.

## F584 — VERIFIED — A dry run writes no file, and applying goes only through P1

A missing journal is refused and the recovery directory stays empty. A
legacy journal is refused in dry-run and apply mode, every file stays
byte-identical, and the probe still reads it as legacy afterwards. A dry
run on a deferred journal leaves every file byte-identical and passes
`dry_run=True` to the engine factory. The dry run calls only `plan`, even
with the settlement and no-sale switches on. In apply mode each event goes
to `settle` once, and the journal rows remain identical. The command
itself never resolves or deletes a row. A plan with another event ID, an
unknown verdict or an unknown reason code is held as `decision_mismatch`.
A new no-sale verdict is held as `no_sale_switch_off` until
`TASKBOT_REKAP_NO_SALE=1`. Holds are settled so that P1 records their
report and batch effects. `SettlementHeld` holds one event and the next
is still settled.

## F585 — VERIFIED — Read failures and interruption leave every event held

Each case fails the second search after the first event's evidence was
complete: `session_lost`, `shop_throttled`, `request_budget_exhausted`,
`time_budget_exhausted` and a raw browser error. In every case P1 is never
called, both events are held with the failure code, the journal is
unchanged and the browser session is closed. The raw error text never
reaches the output. A failed login holds the event as `login_failed`.
Ctrl+C during a read exits 130, applies nothing and releases the lease.
Ctrl+C while loading settings, the manager or the run scope exits 130 with
one line and no traceback. A P4 day hold skips that event's search. A
checkpoint without a valid start time, or with no local history, is held
without a login.

## F586 — VERIFIED — A restart replays only final decisions of the run, and the Stop cause stays

`test_restart_resumes_the_final_decision_without_new_evidence` makes the
engine fail after recording a `sold` decision. The rerun calls `replay`
with no login and no new `plan`, counts `resumed=1` and exits 0. A final
decision whose journal row W2 already deleted is completed the same way. A
recorded hold, finished or not, is decided again from fresh reads. A
pending record of another run is never replayed: selecting its event under
this run is refused by the held set, and a record whose `run_id` differs
from the selected run is refused. A dry run reports a pending final
decision without replaying it. After success, a second apply finds nothing
to do and does not log in. `test_original_stop_cause_is_only_read` checks
that the command prints `original stop: stopped_by_owner`, calls only
`operator_busy` and `stopped_run` on P5, and leaves the run record
unchanged.

## F587 — VERIFIED — The loopback shop sees one fresh login and Rekap reads

`tests/integration/test_rekap_reconcile_loopback.py` runs the real
`guarded_shop_session` and the real evidence builder against `WorkerShop`
with a `RekapLedger`. The browser is isolated to loopback as in the shadow
tests. P1 and P4 are stand-ins that use the real reader's snapshot. For a
dry run and an apply, the shop's own ledger shows exactly one `login`
event, no lookup or submit, and no receipt. Rekap data requests only reach
the summary, report and detail APIs for this operator, with an exact
search for the customer, and the observation is a unique match with the
canonical transaction ID. The journal stays identical. A broken shop (503)
holds the event with `read_http_error` before P1 sees it. With the switch
off, the shop sees no traffic at all. The command imports no sales
processor and creates none. `test_read_guard_is_installed_before_the_login_guard_is_lifted`
covers the route order with fakes.

### Test-first evidence

First round: the unit tests ran first against a stub whose `main` returned
0: 56 failed and 3 passed. RQ3 round: the new unit file ran against the
committed command at `8569a96` in a scratch export and failed at
collection (`EngineScope` and the P1/P4 bindings did not exist). It passed
against the rewrite. Each RQ3 fix also has a mutation below that the new
tests kill.

### Mutations

The script `mutate.py` applied each mutation alone and ran the unit file,
restoring the source after each run. RQ3 round, all 23 killed:

| Mutation | Killing test |
| --- | --- |
| M1 Release the writer lease right after opening | `test_command_holds_the_writer_lease_while_reading` |
| M2 Skip the P5 fence | `test_active_run_fence_refuses_and_releases_lease`, `test_event_scope_without_run_still_checks_the_fence` |
| M3 Accept an event whose journal source names another run | `test_event_whose_journal_source_names_another_run_is_refused` |
| M4 Accept another operator's run | `test_foreign_or_live_run_is_refused[run1-another operator]` |
| M5 Accept a queued or running run | `test_foreign_or_live_run_is_refused[run3/run4]` |
| M6 Pre-login guard allows any origin | `test_login_guard_allows_only_the_shop_origins` (5 cases) |
| M7 Settle on a dry run | `test_dry_run_is_the_default_and_only_plans` and one more |
| M8 Decide evidence gathered before a read failure | `test_read_failure_holds_everything_and_decides_nothing` (5 cases) |
| M9 Skip P4's day hold | `test_day_gate_hold_skips_the_search`, `test_unlisted_reasons_are_masked_in_output` |
| M10 Drop the no-sale switch | `test_no_sale_needs_its_own_switch` |
| M11 Replay recorded holds (S3) | `test_recorded_hold_is_decided_again_with_fresh_evidence`, `test_unfinished_hold_is_decided_again_not_replayed` |
| M12 Ignore the recovery switch | `test_switches_are_checked_before_anything_else` (2) and `test_switch_must_be_exactly_one` |
| M13 Accept an event the run does not hold | `test_event_the_run_does_not_hold_is_refused`, `test_pending_decision_of_another_run_is_never_resumed` |
| M14 Skip the journal probe (S1) | `test_missing_journal_is_refused_and_no_file_is_created`, `test_legacy_journal_is_refused_and_left_byte_identical` |
| M15 Lift the login guard before installing the reader (S2) | `test_read_guard_is_installed_before_the_login_guard_is_lifted` |
| M16 Accept a record of another run (S3) | `test_record_of_another_run_under_this_run_is_refused` |
| M17 `SettlementHeld` stops the batch (S4) | `test_settlement_held_holds_that_event_and_continues` |
| M18 Skip the day-snapshot join | `test_owned_row_missing_from_the_day_snapshot_is_ambiguous` |
| M19 No interrupt handler in `main` (N2) | the interrupt tests; the uncaught interrupt aborts the pytest session |
| M20 Accept unknown reason codes | `test_inconsistent_plans_are_held[<lambda>2]` |
| M21 Trust rows when ownership is unknown | `test_attempt_boundary_error_makes_the_search_unavailable` |
| M22 Count a recheck before the horizon | `test_empty_search_before_the_horizon_has_no_recheck` |
| M23 Pass `dry_run=False` on a dry run | `test_dry_run_on_a_deferred_journal_changes_no_file` and one more |

First round (`673d2d3`) also killed "skip installing the read guard"
(loopback cases) and "register the login credentials before any login"
(`test_fake_sessions_register_no_private_values`); both guards are
unchanged.

## Verification

All test runs used `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`,
a scratch `--basetemp` and
`PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`.

```powershell
uv sync --locked
uv run --locked python -m pytest -q tests/unit/test_rekap_reconcile_command.py tests/unit/test_rekap_reconcile_contracts.py tests/integration/test_rekap_reconcile_loopback.py tests/contract/test_quota_crash_recovery.py tests/unit/test_deferred_quota_journal.py tests/unit/test_deferred_report_syncer.py --basetemp $scratch/focused
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-06-rekap-reconcile-command.md docs/guides/how-to-use-taskbot.md docs/plans/2026-11-23-findings.md
uv run --locked python -m scripts.compare_junit $scratch/base-default.xml $scratch/tip-default.xml
```

Results at `673d2d3`:

- Focused: 69 unit and 4 loopback cases pass, together with the existing
  recovery, journal and syncer tests.
- Ruff format, Ruff check and `mypy .` (379 files) pass. Markdown lint
  reports 0 issues in the three changed files.
- Default suite, `forge` `3adb8fc` (from `git archive`, same environment):
  1,989 passed, 1 failed, 109 skipped. The failure was
  `test_rekap_shadow::test_pilot_stock_distinguishes_unconfirmed_sale_outcomes[unconfirmed_absent-0-True-False]`,
  where the stock delta was `None` instead of 0.
- Default suite, candidate: 2,062 passed, 1 failed, 109 skipped.
  `compare_junit` found 73 added IDs (the new tests), 0 vanished and the
  same skips. The baseline failure passed. One new failure,
  `test_rekap_capture::test_capture_navigation_network_dom_measurements_and_hidden_search`
  (2 echo requests instead of 1), passed on a focused rerun. The branch
  does not touch the capture tool. Both are load-sensitive integration
  cases on a shared machine.

RQ3 round, at `27e63bf` (same environment and commands; the comparison
baseline is the first-round candidate `tip3-default.xml`):

- Focused: 160 passed, 2 skipped (the contract test, which needs P1 and
  P4). The contract test passed against a scratch overlay of the P1 and P4
  files.
- Ruff format, Ruff check and `mypy .` (379 files) pass. Markdown lint
  reports 0 issues in the three changed files.
- Default suite: 2,097 passed, 0 failed, 111 skipped. `compare_junit`
  against the first-round candidate: 0 new failures; the earlier
  load-sensitive `test_rekap_capture` failure now passes. 20 vanished and
  56 added IDs are all in `test_rekap_reconcile_command.py` (the renames
  in **Review RQ3 fixes** plus the new tests). The 2 new skips are the
  contract test.

### Default-suite regression found and fixed

The first candidate suite at `1f0c676` had 91 failures in reporting and
transaction tests, which all passed when run alone. Cause: `_login` called
`register_private_values(email, pin)` before any login. That registry is
process-wide, and one unit test used the PIN `p`, so every later report
had the letter `p` redacted. Commit `673d2d3` registers the credentials
only inside `guarded_shop_session`, just before the real login. The
loopback test isolates the registry, and
`test_fake_sessions_register_no_private_values` guards the fix (M15). The
first attempt at that suite also hit the 30-minute background limit and
was rerun.

## Limitations and open questions

- **Not joined.** P1, P4 and P5 are fakes here. The command refuses to run
  until the coordinator wires them. The crash table rows that cross
  packages need the joint replay suite with P1, which covers "after the
  report and batch effects, before W2's resolver" and "after the resolver,
  before the settlement record completes".
- **Fresh login.** The command logs in with the operator's normal
  credentials in a new browser. Plan gate 4 makes the owner approve that
  scope. `TASKBOT_REKAP_RECOVERY=1` is the only approval mechanism here.
  The owner may want a separate confirmation.
- **Operator API Q22 is unanswered.** It asks whether a manual no-sale
  corrects reports and batches. The command never uses the manual
  dismissal path, so it does not depend on the answer.
- **No-sale values wait for the pilot.** The stock field, lag horizon and
  recheck limits belong to P1's negative rule. The command does not need
  them. A new no-sale decision is held unless `TASKBOT_REKAP_NO_SALE=1`.
- **Conservative failure.** A read failure discards every decision from
  that session, including ones made before the failure. A rerun reads
  again.
- **Run ID.** `--run` takes the report run ID (folder name), not the API run
  UUID. P5 must map both kinds of runs to it.
- **Golden master and PostgreSQL contracts were not run.** The test cluster
  was not allocated to this task. With every switch off the new command
  refuses before any I/O, and no TaskBot run path imports it. The
  `recover_quota.py` changes keep the same order, messages and exit codes,
  and the existing recovery contract tests pass. The golden master's
  harness drives `recover_quota`, so it should still run at integration.
