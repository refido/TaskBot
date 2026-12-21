# Rekap settlement engine and durable application

Package P1 of the
[Phase 2 and 3 plan](../plans/2026-12-06-plan-rekap-settlement-continuation.md#p1--settlement-engine-and-durable-application).
Branch `refido/rekap-p2-settlement`, based on `forge` at `3adb8fc`.
Everything is off by default. `TASKBOT_REKAP_SETTLEMENT=0` refuses every
settlement call, and `TASKBOT_REKAP_NO_SALE=0` keeps every attempted-sale
negative cell held. All test data is synthetic, and nothing contacted a
shop.

## Progress

- Done: pure decision table, durable settlement store, the
  exactly-once applier with crash replay, the journal port on
  `DatabaseReportSyncer`, an opt-in PostgreSQL contract, 19 mutations.
- Commits: `cc903ba` (table and store), `2817685` (applier), `7cb9c9c`
  (syncer port), `fe2832f` (PostgreSQL contract), `85ae194` (test
  import), `e52569c` (this note).
- Review RQ1 follow-up: `c803e15` (code and tests), `63396e8` (note). See
  "Review RQ1 follow-up" below. The PostgreSQL contracts and the golden
  master were rerun at `63396e8` and passed.
- Owner decision DEC-062 (2026-12-06, Operator API Q26) replaced the keyed
  claim store with a count rule. See "DEC-062 count rule" below. Where
  older sections still mention claims, they describe the superseded
  design.
- Not wired into a run. The in-run hook belongs to the integration owner,
  the reconcile-only command to P3. Nothing calls `Settlement` yet outside
  tests, so the switch-off behavior is unchanged by construction.
- If you continue this work: read "Contract" and "Registration request"
  below. The PostgreSQL cluster was handed over to P5 after the runs
  recorded here.

## Files

| File | Role |
| --- | --- |
| `src/business_workflow/operator_run/rekap_settlement.py` | New. Decision table (`decide`), input mappers, ports, `Settlement` applier. |
| `src/database/quota_delivery/rekap_settlement_store.py` | New. `SettlementStore`, `SettlementCommand`, `Checkpoint`. |
| `src/database/quota_delivery/quota_journal.py` | Keeps its private `folder` on the instance, for the store. |
| `src/database/quota_delivery/report_syncer.py` | `deferred_checkpoint`, `delivered`, `open_settlement_store`. |
| `tests/unit/test_rekap_settlement_table.py` | Product test of every tuple against a transcribed oracle. |
| `tests/unit/test_rekap_settlement_store.py` | Store invariants. |
| `tests/unit/test_rekap_settlement_count.py` | Count-rule evidence from attempts and Rekap rows. |
| `tests/unit/test_rekap_settlement_apply.py` | Applier, crash replay and input mapping, with P4/P5 fakes. |
| `tests/unit/test_rekap_settlement_syncer.py` | Real journal and syncer, faked PostgreSQL writer. |
| `tests/contract/test_rekap_settlement_postgres.py` | Opt-in, on the test cluster. |

## F573 — VERIFIED — The decision table is pure code and pilot rows hold

`decide(evidence, policy, *, day_safe, negative)` applies the plan's rows
1–15 in order and returns the verdict, the row, a reason code and the rule
version. Holds on a terminal local outcome (confirmed or no sale) are
audit holds. Holds on an attempted sale are Unverified holds.

- Without an approved `StockRule` every stock value is normalized to
  `Unknown` first, so rows 4, 9 and 12 cannot fire and row 13 cannot be
  reached. Row 14 holds.
- Row 13 settles not sold only when the environment switch
  `TASKBOT_REKAP_NO_SALE=1` (read by `decide` itself) and the policy's
  `no_sale_enabled` are both on, a `NoSaleRule` and a `StockRule` exist, and
  `NegativeChecks` show the horizon elapsed, a fresh complete day and the
  required exact rechecks. `NoSaleRule` and `StockRule` have no defaults;
  a zero horizon or zero rechecks is rejected. Each missing condition holds
  with its own reason.
- Row 12 follows `StockRule.unchanged_with_positive`: unset holds,
  `"conflict"` routes to row 4, `"unavailable"` routes to row 11.
- An unsafe day turns rows 11 and 13 into holds (`day_unsafe`). Row 10, a
  definitive local no sale with no contradicting evidence, keeps its
  outcome even when the day is unavailable.

`test_rekap_settlement_table.py` transcribes the plan's table as data and
checks all 1,600 tuples under the default policy and under a fully
approved policy. Under the default policy no attempted sale is ever
not sold and rows 4, 9, 12 and 13 never appear; under the approved policy
all 15 rows appear. Named cases cover a disabled negative policy, an
incomplete legacy event, an exact hit with missing detail, a receipt
collision, a local confirmation with an empty search and an unlinked
receipt.

## F574 — VERIFIED — Decisions are durable and a count rule limits sales per row

`SettlementStore` is a SQLite file in the quota journal's private folder.
It can only be opened from an open `QuotaJournal` with deferrals enabled,
so it shares that destination's exclusive writer lease.

- `record(command)` writes the decision in one transaction. A final
  decision (sold or not sold) is immutable; a hold can be replaced by a
  later decision. Sold needs a time-zone-aware shop time.
- States advance `decided → published → resolved → complete` one step at a
  time. `pending()` lists unfinished settlements for replay and recovery.
  Records are kept after `complete`: a sold record is the durable sale that
  the count rule reads through `sold_among(event_ids)`. There is no key,
  retention, horizon or account-scope setting.
- The count rule (DEC-062) keeps one shop row from settling two events.
  See "DEC-062 count rule".

## F575 — VERIFIED — Settlement applies effects once, in the plan's order

`Settlement.settle(event_id, observation, policy)` refuses when the switch
is off. If a final decision is already stored it replays it without a new
evidence decision. Otherwise it classifies, records, and replays:

1. Persist the decision (`store.record`).
2. `EffectsPort.publish(command)`: report correction and batch hold or
   release, durable and pending. State `published`.
3. Only for a final verdict on an attempted sale: W2's
   `resolve_deferred(event_id, confirmed_at=<shop time or None>)`. State
   `resolved`. A hold stops at step 2, with its journal row intact.
4. `EffectsPort.acknowledge(event_id)`, then `store.complete`.

The shop time is the Rekap row's timestamp converted to WIB at microsecond
precision, never the recovery time. A sold verdict without a shop
row holds (`shop_row_missing`), and the count rule can hold a sold verdict
(see "DEC-062 count rule"). A sale whose WIB month differs from
the WIB month at application holds (`month_boundary_unsupported`) unless
the context sets `cross_month_approved`. A shop time outside
`[attempt start, now]` holds (`shop_time_outside_attempt`) before any
decision is recorded, because W2's resolver would reject it after the
decision became immutable. A final verdict on a host whose UTC offset is not
+07:00 holds (`host_offset_not_wib`). Both the WIB month and the host offset
are checked again in `_resolve`, just before W2's resolver. If either fails
on replay, `replay` raises `SettlementHeld` with the reason code. The record
stays `published`, and the journal row still fences the operator.
`replay_pending` reports such an event as `published` and goes on to the
next one. An event whose checkpoint is
missing, not deferred, already has a recorded outcome, belongs to another
operator or lacks a zone-aware start time is `Unknown` and holds (row 5).

If a crash happens after W2's resolver deleted the journal row, replay
finds no checkpoint and checks the PostgreSQL receipt with
`JournalPort.delivered`. Sold needs a receipt and not sold needs none.
Anything else raises `SettlementMismatch` and leaves the record
`published` for review, for example after a manual dismissal ran outside
settlement.

Crash cases covered with fakes (`test_rekap_settlement_apply.py`):
crash at publish (the journal row still fences, replay finishes once),
crash at acknowledgement, crash after the resolver (completes from the
record even when given contradicting new evidence), a sold decision stored
before a crash that still counts for a second event, and a missing row
without a delivery.
With the real journal and syncer (`test_rekap_settlement_syncer.py`) a
delivery that commits and then loses its acknowledgement leaves journal
state 1; replay retries the same event with the same shop time, delivers
once and clears the deferral.

The PostgreSQL contract does the same on the test cluster. A newer
`skipped_max_kuota` row reached the customer after the attempt. The late
settled sale then loses its acknowledgement after the commit and replays
on a fresh syncer. The result is one receipt and `KUOTA = MAX_KUOTA = 1`.
`STATUS_CODE` and `UPDATED_TIME` keep the newer row's values, and the
last sale time is earlier than `UPDATED_TIME`. A held event writes no row
and no receipt.

## F576 — PARTIAL — Month boundaries and the normalized store are held, not proved

The existing writer (`OperatorDatabaseManager.upsert_report_payload`)
decides whether a delayed sale belongs to an earlier month with the
machine-local `datetime.now()`. It also converts the shop time to naive
machine-local time. On a WIB host the result is correct. On another host a
sale that passes the WIB same-month guard could still be credited to the
wrong month. P1 does not change that writer, because switch-off behavior
must stay byte-identical. Instead, after review RQ1, settlement fails
closed in three ways:

- A sale whose WIB month has ended holds at plan time and stops fenced at
  resolve time (`month_boundary_unsupported`). The review's D2 replay
  across midnight on the first of the month is now a test.
- Unless the host's UTC offset is +07:00 at plan time and again at resolve
  time, a final verdict holds (`host_offset_not_wib`). The coordinator
  decided this. Tests inject the offset, and the default reads
  `datetime.now().astimezone().utcoffset()`.
- `open_settlement_store` refuses the normalized rehearsal store
  (`SettlementUnsupported`), so events on it stay held.

The plan's "credit only the receipt's WIB month" is therefore enforced by
holding. A cross-month, non-WIB-host or normalized-store settlement needs
owner approval and its own proof. Still PARTIAL: nothing proves the writer
itself on a non-WIB host.

### Owner guide: precondition for enabling settlement

Run TaskBot on a host whose system time zone is UTC+07:00 (WIB, for
example `SE Asia Standard Time` on Windows) whenever
`TASKBOT_REKAP_SETTLEMENT=1`. On any other offset every sale or no-sale
settlement stays an Unverified hold with reason `host_offset_not_wib`, and
the operator stays fenced until the host is fixed and the settlement is
replayed.

## F577 — VERIFIED — Switch-off golden master and suite comparison

The switch-off golden master at `fe2832f` passed 7 scenario pairs, 56
business-file comparisons, both operator tables and the diagnostic
signatures, plus the DB failure-then-recovery drain. `src/` was identical
between `fe2832f` and `e52569c`. The RQ1 follow-up changed only the two new
settlement modules, which nothing in a run imports or calls, so the
switch-off path is unchanged. The golden master passed again at `63396e8`
(see RQ1 verification). The default suite has one new
failure. It is a load-sensitive subprocess timeout in an unrelated test,
and that test passed when rerun alone. Details are under Verification.

## Contract

Types live in `rekap_settlement.py` unless noted. The coordinator joins
these at integration.

- **Vocabulary (canonical, coordinator decision on RQ1).** P5 adopts P1's
  names and types. The constants are defined in `rekap_settlement_store.py`
  and re-exported by `rekap_settlement.py`:
  - `VERDICTS = ("sold", "not_sold", "unverified_hold", "audit_hold")`,
    `FINAL_VERDICTS` (sold, not sold), `HOLD_VERDICTS`.
  - `REASON_CODES`, a frozenset of every reason `plan` or `decide` can
    emit (30 codes). A test pins the set to exactly the emitted reasons.
    `SettlementCommand.validate` rejects any other reason.
  - `rule_version` is a non-empty `str`: the policy version, then the stock
    and no-sale rule versions when present, joined by
    `RULE_VERSION_SEPARATOR` (`"/"`).
- **Replacement rule (coordinator decision).** A hold may be replaced by a
  later decision. A sold or not-sold decision is immutable, and a
  different later decision is a conflict (`DecisionConflict`). A later
  hold with the same content is not re-recorded or republished. Only the
  evidence time may differ.
- **Command fields for P5's fence.** `SettlementCommand.item_started_at`
  (ISO time with offset) and `customer_number` come from the journal
  checkpoint. A locally confirmed sale has no checkpoint, so the caller
  passes both to `settle`. `customer_number` is private. It is excluded
  from `repr`, stored only in the private settlement store, and must never
  be logged or projected.
- **P5 effects, precisely.** For each event the applier makes these calls,
  in this order, and repeats any of them after a crash:
  1. `publish(command)` once the decision is durable and before W2's
     resolver runs. P5 must make, in one application transaction keyed
     by `command.event_id`: the report correction for `command.verdict`,
     and the batch hold (any hold) or the batch release or terminal state
     (`sold`, `not_sold`). For a final verdict the effect stays pending
     until `acknowledge`. A later `publish` with the same command is a
     no-op. A `publish` that replaces a hold with a final decision
     replaces that hold. A `publish` that differs from a stored final
     decision must raise. When `publish` returns, the effect must be
     durable. It may raise, and then nothing is resolved.
  2. W2's resolver (final verdicts on an attempted sale only).
  3. `acknowledge(event_id)` after the journal row is resolved. It marks
     the published effect final and releases any pending state. It is
     idempotent, and a hold is never acknowledged. Until `acknowledge`,
     the item must stay ineligible for selection even when the journal
     row is already gone. This is the window after the resolver.

  P5 maps `sold` to `completed`, `not_sold` to report-only `no_sale` /
  `rekap_no_sale`, and both hold verdicts to the Unverified projection.
  P5 may derive audit from the original row, but must accept
  `audit_hold`. `command.effects` is `("report", "batch", "quota")` for a
  final verdict on an attempted sale, `("report", "batch")` for an
  Unverified hold, and `("audit",)` otherwise.
- **P4 day result (P4 is canonical, coordinator decision).** At
  integration, P4's `DayResult` and `DayGate` on `refido/rekap-p2-day`
  replace P1's local types. Use `gate.ready(sale)` for the day input. The
  places that must switch are:
  - `rekap_settlement.DayResult` and `rekap_settlement.day_safe`, to be
    removed in favor of P4's types.
  - `Observation.day_safe: bool`, to be filled from `gate.ready(sale)` by
    the in-run hook or P3. `decide(..., day_safe=...)` stays a bool.
  - `NegativeChecks.fresh_day_complete`, to be filled from P4's new
    function for row 13.
  - `tests/unit/test_rekap_settlement_apply.py::test_day_results_must_cover_every_touched_day`,
    to be retargeted at P4's gate or removed with the local type.
- **W2 journal.** `JournalPort` is implemented by `DatabaseReportSyncer`:
  `deferred_checkpoint`, `resolve_deferred` (W2) and `delivered`.
  `open_settlement_store()` opens the store under the run's lease.
- **P2 receipt.** `ReceiptCapture(event_id, transaction_id, in_scope)` and
  `DetailIdentity(transaction_id, receipt_number)`. `receipt_from_capture`
  links only when the capture belongs to this event and scope and its
  transaction ID equals the detail `transactionId`. The detail
  `transactionId` links the capture; `transactionIdUnique` is kept
  separately as `receipt_number`. The join between the new-sale
  confirmation URL and these IDs is still UNVERIFIED (plan risks).
- **W1 and shadow inputs.** `search_detail_from_shadow`,
  `receipt_from_navigation_count(count, local=...)` (never `Linked`; one
  navigation is `Absent` except after a local no sale, where it is
  `Unlinked` so row 8 flags it), `StockPair` and `stock_from_pair`
  (always `Unknown` without a rule).
- **P3 and the in-run hook.** Build an `Observation`, with its
  `customer_day` from `customer_day_from_attempts`, and a
  `SettlementContext` (operator, destination, run and item references),
  then call `settle`.
  `replay_pending()` resumes every unfinished settlement without new
  evidence. `SettlementMismatch`, `SettlementHeld` and holds leave events
  fenced. `Observation` hides `shop_row` from its repr.

## DEC-062 count rule

Owner decision DEC-062 (2026-12-06, Operator API Q26) rejected the keyed
HMAC claim store as too complex. The claims table, the key, the
fingerprint, claim retention, pruning, the lookup horizon, the account
scope and their owner questions are gone. The durable settlement store
stays for decisions and the exactly-once applier.

For one customer (the identity the matching already uses: masked number,
name and category) on one operator's WIB day:

- **N** is the number of Rekap rows for that customer whose time lies in
  any TaskBot attempt window of that day. `customer_day_from_attempts`
  builds it with `Attempt.candidates`, so the existing window and skew
  rules apply, a row inside two overlapping windows counts once, and a
  staff counter sale outside every window is not counted.
- **M** is the number of TaskBot sales for that customer that day already
  recorded as sold: the locally confirmed sales plus the events whose
  stored decision is sold (`SettlementStore.sold_among`, in any state,
  including `complete`). A sold decision counts as soon as it is durable,
  so a crash before publish or resolve does not free the row.
- Unconfirmed attempts may settle as sold only up to N − M, in attempt
  time order (event ID breaks a tie). Attempts already sold do not wait in
  line. The rest hold with `count_exceeded`, and the row stays free for the
  earlier attempt even when a later one is decided first.
- N less than M is an audit hold (`count_below_recorded`), also for a
  locally confirmed sale.
- Rows that cannot be told apart (two counted rows with the same time)
  hold every unconfirmed attempt (`count_rows_ambiguous`). Evidence that
  cannot be built, or an attempt missing from its own day's list, holds
  with `count_evidence_missing`. A sold verdict without a shop row holds
  with `shop_row_missing`.

The rule runs after the shop-time, month and attempt-bound checks, and
before the host check. It changes only a sold verdict, so holds and not
sold are unaffected.

| Case | N | M | Attempts (oldest first) | Result | Test |
| --- | --- | --- | --- | --- | --- |
| Two unconfirmed attempts, one row | 1 | 0 | A1, A2 | A1 sold, A2 `count_exceeded`, even when A2 is decided first | `test_two_unconfirmed_attempts_with_one_row_settle_one_and_hold_one` |
| Counter sale outside the windows | 2 rows, 1 in a window → 1 | 0 | A1, A2 | A1 sold, A2 held | `test_a_counter_sale_outside_the_windows_is_not_counted` |
| Confirmed sale and one unconfirmed attempt, two rows | 2 | 1 | A1 | A1 sold | `test_a_confirmed_sale_and_an_unconfirmed_attempt_with_two_rows_sell` |
| Confirmed sale and one unconfirmed attempt, one row | 1 | 1 | A1 | A1 `count_exceeded` | `test_a_confirmed_sale_and_an_unconfirmed_attempt_with_one_row_hold` |
| Replay after restart | 2 | 1 (A1 sold, not yet resolved) | A1, A2, A3 | A2 sold, A3 `count_exceeded` on every repeat, no double count | `test_replay_after_restart_does_not_count_a_sold_event_twice` |
| Fewer rows than sales | 0 | 1 | A1 | A1 `audit_hold`, `count_below_recorded` | `test_fewer_rows_than_recorded_sales_is_an_audit_hold` |
| Fewer rows than sales, confirmed | 1 | 2 | none | `audit_hold` | `test_a_confirmed_sale_with_fewer_rows_than_recorded_is_an_audit_hold` |
| Rows with the same time | 1 | 0 | A1 | `count_rows_ambiguous` | `test_rows_that_cannot_be_told_apart_hold` |
| Attempt not in its day's list | 1 | 0 | other | `count_evidence_missing` | `test_an_attempt_missing_from_its_own_day_holds` |
| No customer-day evidence | none | none | none | `count_evidence_missing` | `test_sold_without_customer_day_evidence_holds` |
| Same start time | 1 | 0 | A2, A1 | A1 (lower event ID) sold | `test_same_start_attempts_order_by_event_id` |

`test_rekap_settlement_count.py` pins the evidence builder: window and
identity filtering, one count for overlapping windows, other customers and
days, confirmed attempts, equal times, and unusable windows or event IDs.

Limits and consequences:

- The rule is a count, not a link. It cannot tell which of two attempts a
  shop row belongs to, so the earlier attempt takes the row and the later
  one holds. If the earlier attempt was the one that did not sell, the
  later sale holds until an operator reviews it. That is the cost of
  dropping the receipt identity, and holds are recoverable.
- A hold from `count_exceeded` can be replaced when the evidence changes,
  for example a second row arrives, because holds are replaceable.
- Sold records are kept after `complete` (no `retire`), because they are
  the durable sales the count reads. The store grows by one small row per
  settled event. There is no pruning and no horizon setting. If the owner
  wants one later, it is a separate decision.
- The complete attempt list is now enforced, not only documented. See
  "Review RP1c follow-up".
- The count is per destination folder, like the store. A day's sales
  recorded under another database destination are not seen.

### Contract changes (DEC-062)

For P3 (`refido/rekap-p2-reconcile`), P5 (`refido/rekap-p2-reporting`) and
the in-run hook. `Settlement.plan`, `settle`, `replay`, `replay_pending`,
`decide`, `Policy`, `Evidence`, the verdict vocabulary and the effects
tuples are unchanged.

| Where | Change |
| --- | --- |
| `SettlementContext` | Removed `account_scope`, `claim_key`, `claim_horizon`. |
| `Observation` | Removed `canonical_id`. Added `customer_day: CustomerDay \| None = None`. A sold unconfirmed attempt needs it. |
| New types | `PeerAttempt(event_id, started_at)`, `CustomerDay(rows_in_windows, distinct_rows, confirmed_sales, attempts)`, `count_ruling(day, event_id, *, local, settled_sold)` and `customer_day_from_attempts(attempts, rows, *, day, skew, limit)`. |
| `SettlementCommand` | Removed `account_scope` and `claim`. Stored commands are JSON, so a store written before this change cannot be read. No store was ever deployed. |
| `SettlementStore` | Removed `claim_owner`, `retire`, `prune_claims`, the `claims` table, `ClaimConflict`, `claim_fingerprint` and `MIN_KEY_BYTES`. `complete(event_id)` lost `retain_claim_until`. Added `sold_among(event_ids)`. |
| Reason codes | Removed `claim_unavailable`. Added `shop_row_missing`, `count_exceeded`, `count_below_recorded`, `count_rows_ambiguous`, `count_evidence_missing`. `REASON_CODES` has 30 codes. |
| Verdicts and effects | A count hold on an unconfirmed attempt is `unverified_hold` with `("report", "batch")`, as before. `count_below_recorded` is `audit_hold` with `("audit",)`, like every other audit hold. |
| Receipt conflict | `Receipt.CONFLICT` now comes only from `receipt_from_capture`. The engine no longer derives it from a claim owner, so row 1 cannot arise from two events sharing a shop transaction. The count rule covers that case. |
| P5 | No change to `publish` and `acknowledge`. A held event never reserves anything. |
| P3 | Build `Observation.customer_day` with `customer_day_from_attempts` from the customer's attempts for the WIB day and that day's Rekap rows. Pass every unconfirmed attempt, settled or not. |

### DEC-062 mutations

Each mutation ran in place against the five settlement unit modules with
`-x`, and the source was restored afterwards. All 19 were killed. The
first run of mutation 14 was invalid, because its replacement broke the
syntax and a collection error ended it. It was redone as a behavior
mutation and killed by a test failure.

| Mutation | Killing test |
| --- | --- |
| No budget check (every ranked attempt sells) | `test_two_unconfirmed_attempts_with_one_row_settle_one_and_hold_one` |
| Budget ignores recorded sales (N only) | same |
| M ignores locally confirmed sales | `test_a_confirmed_sale_and_an_unconfirmed_attempt_with_one_row_hold` |
| M ignores events settled as sold in the store | `test_two_unconfirmed_attempts_with_one_row_settle_one_and_hold_one` |
| Attempt order reversed | same |
| Sold attempts stay in the waiting line | `test_replay_after_restart_does_not_count_a_sold_event_twice` |
| Fewer rows than sales is not an audit hold | `test_fewer_rows_than_recorded_sales_is_an_audit_hold` |
| Indistinguishable rows ignored | `test_rows_that_cannot_be_told_apart_hold` |
| Attempt missing from its own day sells | `test_an_attempt_missing_from_its_own_day_holds` |
| Missing customer-day evidence sells | `test_sold_without_customer_day_evidence_holds` |
| Confirmed local sale ranked like an attempt | `test_a_confirmed_sale_and_an_unconfirmed_attempt_with_two_rows_sell` |
| Store counts every verdict as sold | `test_sold_among_reports_only_sold_decisions_in_any_state` |
| Store forgets completed sales | same |
| Count rule never applied in plan | `test_two_unconfirmed_attempts_with_one_row_settle_one_and_hold_one` |
| Counter sale counted (no window filter) | `test_a_counter_sale_outside_the_windows_is_not_counted` |
| Overlapping windows count a row twice | same |
| Confirmed attempts become peers | `test_confirmed_attempts_count_as_sales_not_as_peers` |
| Unusable window gives zero rows instead of no evidence | `test_an_attempt_without_a_usable_window_gives_no_evidence[broken0]` |
| Sold with no shop row accepted | `test_sold_without_a_shop_row_holds` |

### DEC-062 verification

Same environment as under Verification, run at `80a1043`.

- Test first: the new and changed tests were written before the engine
  and store changed. They failed at collection on the missing
  `CustomerDay` and `PeerAttempt`. The evidence builder
  `customer_day_from_attempts` and its test file were written together,
  and its mutations were killed afterwards.
- The five settlement unit files: 129 passed. Ruff format check, Ruff
  lint and `mypy .` (384 files) passed. Markdown lint on the note and the
  findings index had 0 issues.
- Default suite: 2,119 passed, 111 skipped, 0 failed, compared with the
  RQ1 candidate (2,101 passed, 111 skipped, 1 failed). `compare_junit`
  found no new failures and no new skips. The one earlier failure
  (`test_cannot_transact...[chromium-False]`) passed this time. It found
  12 vanished IDs, all of them the removed claim tests, and 29 added IDs.
- PostgreSQL on the granted cluster, started detached with `Start-Process
  pg_ctl` and checked with `pg_isready` (the data directory had been shut
  down cleanly earlier, so no crash recovery): `test_rekap_settlement_postgres`
  2 passed and `test_quota_receipts_postgres` 6 passed, in fresh
  disposable databases that matched the allow-list on cluster
  `taskbot_phase1`, port 55432.
- Golden master (`replay_external.ps1 -Mode golden`, output
  `verification/p1-settlement-golden-dec062`): exit 0, "PASS 7 pairs, 56
  business file comparisons, both operator tables and diagnostic
  signatures", RAW PASS for all 7 cases, and the DB failure-then-recovery
  drain identical on the second pass. Nothing in a run imports the
  settlement modules, so the switch-off path is unchanged.
- The cluster was left running and released to the coordinator.

## Review RP1c follow-up

Agent C approved the count rule at `aa3afa8` with should-fix items. Each
item is listed with what changed and the test that pins it. Reason codes
did not change: `REASON_CODES` still has the same 30 codes (see DEC-062
contract changes). The store schema did not change, so the PostgreSQL
contract was not rerun.

1. **The complete attempt list is enforced.** Before it sold, `plan` now
   asks the store for every sold decision of the same customer and WIB
   day (`SettlementStore.sold_for_customer_day(customer_number, day)`). If
   a stored sold unconfirmed attempt is missing from `CustomerDay.attempts`,
   or the store holds more locally confirmed sales than
   `CustomerDay.confirmed_sales`, the event holds with
   `count_evidence_missing`. An unconfirmed event without a customer number
   or start time also holds. M is then the confirmed sales plus the
   stored sold attempts, so a left-out attempt cannot turn
   `count_exceeded` into a sale. Tests:
   `test_a_stored_sale_missing_from_the_caller_list_holds`,
   `test_a_stored_confirmed_sale_missing_from_the_count_holds`,
   `test_an_unconfirmed_event_without_customer_or_start_cannot_be_counted`,
   `test_a_stored_sale_of_another_customer_or_day_need_not_be_listed` and
   the store tests for `sold_for_customer_day`.
   - **Trade-off.** The store keeps no masked number, name or category. It
     does keep the full customer number and the attempt start inside the
     stored command, as it already did for P5's fence. The lookup reads
     those and adds no column, table or new stored identity
     (`test_sold_for_customer_day_adds_no_stored_identity`). The key is
     therefore the customer number and the WIB day of the attempt start,
     which is narrower than the matching identity (number, name and
     category) only in one way: the same number with another name or
     category on the same day would be required in the list too. That can
     only cause an extra hold, never an extra sale.
   - A sold event that only a caller list shows (not stored under this
     customer and day) still counts through `sold_among(listed)`.
   - It cannot detect a left-out attempt that was never settled. Such an
     attempt is not a recorded sale, so it does not change M. It only
     changes the line, which is covered by the next item.
2. **Not-sold attempts do not use up a row.** An attempt whose stored
   decision is `not_sold` (`SettlementStore.not_sold_among`) leaves the
   line. So does an attempt with no counted row in its own window
   (`PeerAttempt.has_row`, set by `customer_day_from_attempts`), which is
   the usual shape of a failed attempt or a manual no sale. Tests:
   `test_a_not_sold_attempt_does_not_use_up_the_row`,
   `test_a_not_sold_attempt_does_not_use_up_a_row`,
   `test_a_rowless_attempt_does_not_use_up_a_row`,
   `test_an_attempt_without_a_row_in_its_window_is_marked_rowless`. A
   rowless attempt cannot take the row itself and holds with
   `count_evidence_missing`. A manually dismissed attempt that is not in
   the store and whose window still holds the sale's row keeps its place.
   That is the stated limit below, and the owner resolves it.
3. **Nits.**
   - A window that crosses midnight WIB is a deliberate hold:
     `customer_day_from_attempts` returns `None` and the event holds with
     `count_evidence_missing`, because the next day's rows are outside the
     day's snapshot. P4's `LocalSale.days()` could lift this later. Tests:
     `test_a_window_that_crosses_midnight_wib_is_a_deliberate_hold` and
     `test_a_window_inside_the_day_is_not_a_midnight_hold`.
   - `started_at` is sorted as a time. A time that does not parse or has no
     zone holds with `count_evidence_missing`. Tests:
     `test_the_line_orders_attempts_as_times_across_offsets` and
     `test_an_attempt_time_without_a_zone_gives_no_evidence`.
   - Mutation M2 (order by event ID) is killed by
     `test_the_line_orders_attempts_by_time_not_by_event_id`, and M4 (the
     audit check ignores settled sold events) by
     `test_the_audit_check_counts_sold_events_without_confirmed_sales`.
   - **Precondition: one shop account maps to one destination folder.**
     The count and the store are per destination folder. If one shop
     account wrote to two destinations, both would see the same Rekap rows
     and one row could sell twice. P1 cannot detect this cheaply: the
     store holds no shop-account identity (DEC-062 removed the scope), and
     the other destination's records are not visible. So it is a
     precondition for the owner and the in-run hook, not a check. Enable
     settlement for one destination per shop account only.
4. **Owner guide for `count_exceeded`.** When an earlier failed attempt
   takes the row, the later real sale is held as `count_exceeded`, and the
   owner must resolve that hold as no sale for the earlier attempt, not as
   a second sale. Resolving the later hold as sold would count one Rekap
   row twice. The customer's quota is right after one sale, but the sale
   is credited to the earlier item until the owner corrects it.

### Final reason codes and contract

`REASON_CODES` (30): `receipt_conflict`, `search_ambiguous`,
`detail_conflict`, `stock_conflict`, `provenance_unknown`,
`no_sale_search_hit`, `no_sale_detail_match`, `no_sale_receipt_observed`,
`no_sale_stock_decrement`, `local_no_sale`, `exact_detail_match`,
`unchanged_stock_undecided`, `negative_rule_unsatisfied`,
`insufficient_evidence`, `no_sale_rule_met`, `no_sale_switch_off`,
`no_sale_rule_unset`, `no_sale_checks_missing`,
`visibility_horizon_pending`, `fresh_day_incomplete`,
`exact_rechecks_incomplete`, `day_unsafe`, `shop_row_missing`,
`count_exceeded`, `count_below_recorded`, `count_rows_ambiguous`,
`count_evidence_missing`, `month_boundary_unsupported`,
`shop_time_outside_attempt`, `host_offset_not_wib`. P5 should use this
set directly instead of its own list. `claim_unavailable` is gone.

Contract changes on top of "Contract changes (DEC-062)":

| Where | Change |
| --- | --- |
| `PeerAttempt` | New field `has_row: bool = True`. `customer_day_from_attempts` sets it from the attempt's own window. |
| `count_ruling` | New keyword `settled_not_sold: Collection[str] = ()`. Attempts are ordered by parsed time. |
| `customer_day_from_attempts` | Returns `None` for a window that crosses midnight WIB, in addition to the earlier cases. |
| `SettlementStore` | Added `not_sold_among(event_ids)` and `sold_for_customer_day(customer_number, day)`. No schema change. |
| `Settlement.plan` and `settle` | Unchanged signatures. A sold unconfirmed attempt now needs a customer number and start time (the checkpoint or the `customer_number` and `item_started_at` arguments), or it holds. |
| P3 | Pass every unconfirmed attempt of the customer's WIB day in `customer_day`, as before, and the count of locally confirmed sales. The store now holds the event when the list is short. Remove `canonical_id`. |
| P5 | Use `REASON_CODES` from P1. |

### Review RP1c mutations

Each mutation ran in place against the five settlement unit modules with
`-x`, and the source was restored afterwards. All 14 were killed. One
(13) first survived: only the `local=` override can produce an unconfirmed
event with no customer, so a test was added.

| Mutation | Killing test |
| --- | --- |
| Unlisted stored sale does not hold | `test_a_stored_sale_missing_from_the_caller_list_holds` |
| Stored confirmed sales not checked against the caller count | `test_a_stored_confirmed_sale_missing_from_the_count_holds` |
| Store lookup ignores the customer | `test_sold_for_customer_day_filters_by_customer_and_wib_day` |
| Store lookup ignores the WIB day | same |
| Not-sold attempts keep their place | `test_a_not_sold_attempt_does_not_use_up_the_row` |
| Rowless attempts keep their place | `test_a_rowless_attempt_does_not_use_up_a_row` |
| Order by event ID (review M2) | `test_the_line_orders_attempts_by_time_not_by_event_id` |
| Order by ISO text | `test_the_line_orders_attempts_as_times_across_offsets` |
| Zone-less attempt time accepted | `test_an_attempt_time_without_a_zone_gives_no_evidence` |
| Audit check ignores sold events (review M4) | `test_the_audit_check_counts_sold_events_without_confirmed_sales` |
| Midnight-crossing window counted | `test_a_window_that_crosses_midnight_wib_is_a_deliberate_hold` |
| Every attempt marked as having a row | `test_an_attempt_without_a_row_in_its_window_is_marked_rowless` |
| Missing customer number or start does not hold | `test_an_unconfirmed_event_without_customer_or_start_cannot_be_counted` |
| Not-sold lookup ignores the verdict | `test_not_sold_among_reports_only_not_sold_decisions` |

### Review RP1c verification

- Settlement unit files: 148 passed. Ruff format check, Ruff lint and
  `mypy .` (384 files) passed. Markdown lint: 0 issues.
- Default suite: 2,138 passed, 111 skipped, 0 failed. Compared with the
  DEC-062 candidate (2,119 / 111 / 0), `compare_junit` found no new
  failures, no new skips, no vanished IDs and 19 added IDs.
- The store schema did not change (`test_sold_for_customer_day_adds_no_stored_identity`),
  so the PostgreSQL contract and golden master were not rerun. The
  settlement path in the real-journal syncer tests ran the new store
  lookups. The cluster was not used.

The 19 DEC-062 mutations were not rerun as a set. Their guards were
reworked, so the new set above covers the changed code, and the full suite
and the settlement unit tests passed.

## Registration request

- `pyproject.toml` strict list: add
  `src.business_workflow.operator_run.rekap_settlement` and
  `src.database.quota_delivery.rekap_settlement_store`. Both pass
  `mypy --strict` (see Verification).
- `.env.example`: add `TASKBOT_REKAP_SETTLEMENT=0` and
  `TASKBOT_REKAP_NO_SALE=0` with a note that the negative switch also
  needs an owner-approved rule.
- `tests/harness/postgres_contracts.py` `MODULES`: add
  `test_rekap_settlement_postgres`.

## Open questions and limitations

- **Operator API Q22 is unanswered.** P1 does not change the manual
  `dismiss_no_sale` or W2's resolver, and builds nothing that depends on
  whether a manual no sale corrects reports and batches. A manual
  dismissal during a settlement is caught by `SettlementMismatch` only for
  a sold decision; for a stored not-sold decision the outcome is the same.
- Owner decisions still open: the stock rule and the no-sale numbers, cross-month
  delivery, non-WIB hosts and the normalized store.
- The attempt-bound check compares the shop time with the injected clock.
  W2's resolver compares it with the real clock. In a run both are the
  real clock. There is no skew allowance, because W2 rejects any future
  time. A shop clock ahead of the host therefore holds, and the pilot
  should measure that skew.
- The shop time drops nanoseconds below the microsecond, because
  `datetime` has microsecond precision.
- Nothing calls `Settlement` in a run yet. The in-run hook, P3's command
  and P5's effects are integration work.

## Verification

All test commands used `PYTHON_DOTENV_DISABLED=1`, a scratch
`LOCALAPPDATA`, a scratch `--basetemp` and
`PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`.

```powershell
uv sync --locked
uv run --locked python -m pytest -q tests/unit/test_rekap_settlement_table.py tests/unit/test_rekap_settlement_store.py tests/unit/test_rekap_settlement_apply.py tests/unit/test_rekap_settlement_syncer.py tests/contract/test_rekap_settlement_postgres.py tests/unit/test_deferred_quota_journal.py tests/unit/test_deferred_report_syncer.py tests/unit/test_database_report_syncer.py tests/contract/test_quota_crash_recovery.py tests/contract/test_recovery_review.py tests/contract/test_deduplication_journals.py tests/unit/test_import_boundaries.py --basetemp $scratch/focused
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
tests/harness/replay_external.ps1 -Mode golden -Output $env:LOCALAPPDATA/TaskBot/phase1-pg18/verification/p1-settlement-golden-fe2832f
uv run --locked python -m scripts.compare_junit $scratch/base.xml $scratch/cand.xml
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-06-rekap-settlement-engine.md docs/plans/2026-11-23-findings.md
```

- Test-first: the table, applier and syncer test files each failed before
  their implementation existed. The first two failed at collection on the
  missing module or names, and the syncer file had five failures on the
  missing methods.
- Focused: 193 passed, 2 skipped (the opt-in PostgreSQL cases).
- Ruff format check, Ruff lint and `mypy .` (383 files) passed. With both
  new modules temporarily added to the strict list, `mypy .` also passed.
  That `pyproject.toml` edit was reverted.
- PostgreSQL: a local launcher ran `postgres_contracts.run` with only
  `test_rekap_settlement_postgres` and `test_quota_receipts_postgres`, each
  in a fresh disposable database. The names matched
  `taskbot_quota_test_[0-9a-f]{8,12}`, and the harness verified cluster
  `taskbot_phase1`, its data directory and port 55432. Results: 2 passed
  and 6 passed. The cluster was started detached with `Start-Process
  pg_ctl`, checked with `pg_isready`, and left running for P5 at the
  coordinator's request.
- Golden master: exit 0, "PASS 7 pairs, 56 business file comparisons, both
  operator tables and diagnostic signatures", RAW PASS for all 7 cases.
- Default suite: the baseline is `git archive 3adb8fc` run with the same
  environment, with 1,990 passed and 109 skipped. The candidate at
  `85ae194` had 2,066 passed, 111 skipped and 1 failed. `compare_junit`
  found no vanished IDs, 79 added IDs and 2 new skips. The new skips are
  the opt-in settlement PostgreSQL cases. The one new failure is
  `test_synthetic_page_refuses_external_websocket`, a `subprocess`
  `TimeoutExpired` while several workers shared the machine. It passed
  when rerun alone. This branch does not touch that code. The added IDs
  include existing opt-in PostgreSQL tests that the archived baseline
  reported under different IDs.

### Mutations

Each mutation ran in place against the four settlement unit modules with
`-x`, and the source was restored afterwards. All 19 were killed by a
test failure.

| Mutation | Killing test |
| --- | --- |
| Masked snapshot match read as exact search | `test_shadow_result_maps_to_search_and_detail[match-confirmed_matched-expected1]` |
| Negative rule ignores the visibility horizon | `test_row_13_holds_until_every_negative_condition_holds[policy3-negative3-visibility_horizon_pending]` |
| Negative rule ignores every condition | `test_row_13_holds_until_every_negative_condition_holds[policy0-negative0-no_sale_switch_off]` |
| Empty search with unknown stock settles not sold | `test_default_policy_assigns_every_tuple_one_result_and_never_settles_no_sale` |
| Raw stock used before approval | same product test |
| W1 receipt count read as linked | `test_pilot_receipt_count_is_never_linked[1]` |
| Drop the receipt ownership check in the engine | `test_receipt_collision_across_runs_holds_the_second_event` |
| Drop claim exclusivity in the store | `test_claim_is_exclusive_within_an_account_scope_across_events` |
| Use recovery time as receipt time | `test_sold_applies_effects_then_resolves_with_the_shop_time` |
| Resolver before report and batch effects | same |
| Write DB before the decision is stored | same |
| A hold calls the resolver | `test_hold_publishes_effects_and_leaves_the_journal_fenced` |
| Missing journal row accepted without a delivery check | `test_missing_journal_row_without_delivery_is_a_mismatch` |
| Unsafe day ignored for positive rows | `test_unsafe_day_holds_positive_settlement[unconfirmed-unverified_hold]` |
| Cross-month sale delivered | `test_sale_in_an_earlier_wib_month_holds_until_approved` |
| Final decision overwritten | `test_final_decision_is_immutable` |
| Legacy event without a start time treated as unconfirmed | `test_unknown_event_holds_without_effects_on_the_journal` |
| Replay re-decides instead of replaying a final decision | `test_crash_after_resolver_completes_from_the_settlement_record` |
| Normalized store accepted for settlement | `test_normalized_target_is_not_supported_for_settlement` |

The first two mutation runs were invalid. Their `--basetemp` parent
directory was missing, so a fixture error, not an assertion, ended each
run. The table above comes from the third run, after the directory was
created.

## Review RQ1 follow-up

DEC-062 later replaced the claim design. Text below that mentions claims,
the account scope or `canonical_id` describes the superseded design. Its
claim mutations and tests no longer exist, and the DEC-062 section lists
their replacements.

Review RQ1 by Agent C at `e52569c` required changes. The code and tests
are in `c803e15`, and the coordinator decided the contract points (items 4
and 5). Each item is listed with what changed and the test that pins it.

1. **Blocker D1, the no-sale switch was never read.** `_negative_reason`
   now requires `policy.no_sale_enabled` and `no_sale_enabled()`. The
   test `test_approved_policy_holds_row_13_while_the_no_sale_switch_is_off`
   covers the switch unset and set to `0`, empty, `true` or ` 2 `. Each
   gives `no_sale_switch_off`. A product test confirms that with the switch
   off, no attempt under the approved policy becomes not sold. The
   approved-policy tests now set the switch explicitly with an autouse
   fixture.
2. **D2, month rollover on replay.** `_resolve` checks the stored shop
   time's WIB month again and raises `SettlementHeld` before W2's resolver.
   `test_replay_after_the_wib_month_rolls_over_stops_fenced` decides at
   23:58 WIB on 30 November, crashes at publish, and replays at 09:00 WIB
   on 1 December. The replay stops fenced. `replay_pending` keeps
   `published`. Setting `cross_month_approved` lets the replay complete.
3. **D3, shop time outside the attempt.** `plan` holds with
   `shop_time_outside_attempt` unless `started_at <= shop time <= now`.
   With the real journal and syncer,
   `test_shop_time_outside_the_attempt_never_reaches_the_resolver` uses a
   time 30 s before the start and one 30 s in the future. Both hold, the
   journal stays at state 0 and nothing raises `InvalidReceiptTime`. A fake
   test also shows that a later in-window decision replaces the hold.
4. **Host time zone.** A final verdict holds with `host_offset_not_wib` at
   plan time, and `_resolve` raises `SettlementHeld`, unless the injected
   host offset is +07:00. Tests: `test_non_wib_host_holds_at_plan` (UTC,
   +08:00, unknown) and `test_non_wib_host_holds_at_resolve`. See the owner
   guide under F576.
5. **Contract.** Vocabulary constants, the replacement rule, the new
   `item_started_at` and private `customer_number` command fields, and the
   publish and acknowledge description are in "Contract". Tests:
   `test_vocabulary_covers_every_emitted_reason`,
   `test_command_rejects_reasons_outside_the_vocabulary`,
   `test_command_carries_the_item_for_the_fence_without_exposing_it`,
   `test_confirmed_local_sale_takes_its_item_from_the_caller` and
   `test_unchanged_hold_is_not_republished`.
6. **Nits.**
   - `test_recorded_outcome_in_the_journal_holds_as_unknown` kills the
     review's surviving M2.
   - The claim scope per destination folder is stated in F574.
   - One W1 receipt navigation after a local no sale is now `Unlinked`.
     `test_observed_receipt_after_a_local_no_sale_is_an_audit_hold` gives
     row 8.
   - `Observation` hides `shop_row` and `canonical_id` from its repr
     (`test_observation_repr_hides_identities`).

Test first: before the fix, the new table tests failed 6 times (31 run),
and the four settlement unit files failed 57 times out of 112. Most of the
57 failures were the new `host_offset` and `local=` keywords, which did
not exist yet. After the fix all 112 passed.

### RQ1 mutations

Each mutation ran in place against the four settlement unit modules with
`-x`, and the source was restored afterwards. All 32 were killed: the 14
new ones and 18 of the earlier ones, re-pointed at the moved code. The
earlier "write DB before the decision is stored" mutation was not rerun.
Its pattern changed, and it was killed in the first round.

| Mutation | Killing test |
| --- | --- |
| Drop the `TASKBOT_REKAP_NO_SALE` half | `test_approved_policy_holds_row_13_while_the_no_sale_switch_is_off[None]` |
| Drop the policy half | `test_row_13_holds_until_every_negative_condition_holds[policy0-negative0-no_sale_switch_off]` |
| No month recheck at resolve | `test_replay_after_the_wib_month_rolls_over_stops_fenced` |
| No lower attempt bound | `test_shop_time_outside_the_attempt_holds[sale0]` |
| No upper attempt bound | `test_shop_time_outside_the_attempt_holds[sale1]` |
| No host check at plan | `test_non_wib_host_holds_at_plan[offset0]` |
| No host check at resolve | `test_non_wib_host_holds_at_resolve` |
| Republish an unchanged hold | `test_unchanged_hold_is_not_republished` |
| Customer number in `repr` | `test_command_carries_the_item_for_the_fence_without_exposing_it` |
| `replay_pending` stops at a held event | `test_replay_after_the_wib_month_rolls_over_stops_fenced` |
| Drop `checkpoint.state != 0` (review M2) | `test_recorded_outcome_in_the_journal_holds_as_unknown` |
| Receipt count 1 is `Absent` after a local no sale | `test_pilot_receipt_count_is_never_linked[no_sale-1]` |
| Canonical ID in `Observation` repr | `test_observation_repr_hides_identities` |
| Reason outside the vocabulary accepted | `test_command_rejects_reasons_outside_the_vocabulary` |
| Earlier set (18), including the cross-month guard now shared by plan and resolve | same killers as the earlier table |

### RQ1 verification

The same environment and commands as under Verification, run at
`c803e15` with the note changes on top.

- Focused list: 228 passed, 2 skipped (the opt-in PostgreSQL cases).
- Ruff format check, Ruff lint and `mypy .` (383 files) passed. With both
  modules temporarily on the strict list, `mypy .` passed again; that edit
  was reverted. Markdown lint on the note and the findings index had 0
  issues.
- Default suite: 2,101 passed, 111 skipped and 1 failed. The comparison is
  with the earlier candidate run at `85ae194`. `compare_junit` found 39
  added IDs, all new settlement tests, and no new skips. It found 4
  vanished IDs: `test_pilot_receipt_count_is_never_linked[0|1|2|5]`, this
  branch's own test, now parametrized by local outcome as RQ1 nit 8
  required. The one new failure is
  `tests/integration/test_cannot_transact.py::test_cannot_transact_reads_reason_and_closes_only_visible_exact_modal[chromium-False]`.
  Run alone, that module passed 11 of 11. The earlier
  `test_synthetic_page_refuses_external_websocket` failure passed in this
  run. Both look load-sensitive while several workers share the machine,
  and this branch does not touch their code.
- PostgreSQL and golden master at `63396e8`, after the coordinator granted
  the cluster back. The cluster was started detached with `Start-Process
  pg_ctl` and checked with `pg_isready`. The harness created disposable
  databases matching `taskbot_quota_test_[0-9a-f]{8,12}` and verified
  cluster `taskbot_phase1` on 127.0.0.1:55432.
  - `test_rekap_settlement_postgres`: 2 passed. Its sold path now also
    passes the attempt-bound and real host-offset checks, so this host is
    at +07:00.
  - `test_quota_receipts_postgres`: 6 passed.
  - Golden master (`replay_external.ps1 -Mode golden`, output
    `verification/p1-settlement-golden-63396e8`): exit 0, "PASS 7 pairs, 56
    business file comparisons, both operator tables and diagnostic
    signatures", RAW PASS for all 7 cases, and the DB failure-then-recovery
    drain identical on the second pass.
  - After the runs, while this session sat idle for several hours, the
    server process stopped without a shutdown entry in its log. I
    restarted it detached with `Start-Process pg_ctl` at about 07:11 WIB.
    `pg_ctl status` reported it running. It was still in crash-recovery
    startup ("syncing data directory (fsync)", more than 900 s), with
    `pg_isready` answering "rejecting connections", when I released it to
    the coordinator.
