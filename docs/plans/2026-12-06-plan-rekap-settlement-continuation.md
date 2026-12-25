# Rekap settlement and continuation implementation plan

**Status 2026-12-25.** The rules for a detail with more than one page are built and tested with synthetic pages, and
**not connected**: TaskBot still reads only the first page and holds such a sale. The owner's Stop, and a killed worker,
while a run's own settlement reads Rekap are rehearsed on the dummy shop. That found and closed F845
([note](../activities/2026-12-25-rekap-detail-pages.md)). Still open, and gating #26: the first real held sale (W09), a real example of such a detail (Q11) and
the supervised release.

**Status 2026-12-24 (history).** The dummy-shop rehearsal of [owner gate 5](#owner-gates-and-supervised-pilots) is done:
the stop at the second hold in a row, the owner's Stop and a restart, with the real API, worker, browser and
PostgreSQL ([note](../activities/2026-12-24-hold-rehearsal.md)). It found and closed F831. Nothing is left in this
plan that an agent can do without the real shop or an answer. Missing are the first real held sale (W09), which
the supervised pilot waits for, and an example of a detail with more than one page (Q11).

**Status 2026-12-23 (history).** Both items below are closed as far as they can be proved without the real
shop (DEC-096). The [crash table has a test for each row](../activities/2026-12-23-recovery-lane.md#crash-and-restart-cases),
nine of them with a process that is really killed. A detail with more than one page stays held
with its own reason, and the owner decides. A reader for a second page still waits for a real
example (Q11). The first real held sale (W09) still gates the release of #26.

**Status 2026-12-22 (history).** Two items are left from Phase 3 of this plan.

- **Detail with more than one page.** Today the matcher accepts exactly one transaction and no
  next page. Everything else is held as `detail_pagination_unverified`, which is safe. Nobody has
  seen the shape of a second page, so building a reader now would be a guess. It waits for
  [Rekap pilot Q11](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q11--bukti-detail-rekap-lebih-dari-satu-halaman).
- **Stop and restart validation.** Ready now, on the dummy shop. See the
  [note under the crash table](#crash-and-restart-cases-across-packages).

The first real held sale (W09) still gates the release of #26.
[Audit](../activities/2026-12-22-plan-audit.md#7-paket-untuk-poin-5)

**Status 2026-12-21.** The owner reports the recovery activation done. The first
real held sale still has to be compared with Rekap Penjualan before Phase 3 or the
release of #26. [Open-work register](../activities/2026-12-21-plan-handoff-recap.md#2-open-work-register)

**Status 2026-12-19.** DEC-088 approved positive matching under the pilot limits.
[The end-of-run check](../activities/2026-12-19-recovery-actions.md) now includes
the last documented unconfirmed sale even if dashboard recovery stopped the
operator. DEC-077 and DEC-078 still prevent continuation on a broken dashboard
or a lost session. Owner deployment and live verification remain separate.

**Status 2026-12-14 (history).** W1–W3 and P1–P5b are merged (`68ac67d`) and connected to a run (`80fe4e8`). Every switch is off
and no matching limits are approved, so nothing settles. Next, in this order: pilot 6, the owner's approval of the
limits, a backup with migration 007, then a supervised settlement run. Phase 3 has not started. The text below was
written before the merges. [Connection](../activities/2026-12-14-rekap-connect.md)

Design for Phase 2 and Phase 3, based on Forge `f21e6ce`. Read the
[reconciliation design](2026-12-05-plan-rekap-reconciliation.md) and
[handoff](../handoff/2026-12-05-handoff-rekap.md) for the original proposal.
When this was written, Phase 1 was merged and W1, W2 and W3 waited for the
coordinator's merge. The next section lists the interfaces this
plan builds on. Re-check them at integration. This plan proposes
implementation boundaries and release gates.

[DEC-055](2026-11-23-decisions.md) places settlement at the end of the operator
run. DEC-056 permits the guarded same-session reads and defines the
observation-only pilot. DEC-059 covered two specific capture runs. A
fresh-login recovery read and automated writes need owner release approval.
DEC-060 permits continuation after Phase 2 is live and verified in a
supervised pilot. [Operator API Q21](2026-11-26-plan-owner-questions-and-answers.md#operator-api-q21--evidence-for-no-sale-and-continuation)
requires a pilot before setting a stock rule.

## What W1–W3 deliver

Read from the branch tips on 2026-12-05. None of them changes a sale
outcome, quota, customer status or a batch.

| Task | Branch and tip | Switch | Interface this plan uses | Files it touched that Phase 2 also needs |
| --- | --- | --- | --- | --- |
| W1 | `refido/rekap-w1-stock` at `ef19177` | `TASKBOT_REKAP_SHADOW` (no new switch) | `rekap-shadow.json` gains `pilot_evidence`: per-run `attempt_counts`, `observation_complete`, `stock.snapshots`, `stock.fields[<key>]` with `first`, `last`, `delta`, `matches_confirmed` and `matches_confirmed_and_unconfirmed`, `stock.attempts[<position>]` before/after pairs, and `receipts.by_attempt` navigation counts with `matches_confirmed`. `PilotObserver` watches the dashboard products GET and main-frame navigations to the detail route with `receipt=true` and `transactionId`. | `account_runner.py`, `rekap_run.py`, `rekap_reader.py` (`shop_origins`), `tests/harness/rekap_fixture.py`, `tests/harness/worker_shop.py`, `tests/integration/test_rekap_shadow.py` |
| W2 | `refido/rekap-w2-journal` at `89ac3fe` | `TASKBOT_QUOTA_DEFERRED_EVENTS` (default 0) | `QuotaJournal.defer`, `deferred_event_ids`, `deferred_item`, `deliver_deferred`; `DatabaseReportSyncer.defer`, `list_deferred`, `resolve_deferred(event_id, confirmed_at=...)`; `recover_quota.resolve_deferred_event`. One open checkpoint plus deferred events, the operator fence in `run_execution.py`, and a next-customer check that the durable deferral set equals the run-owned set. F542–F546 in `docs/activities/2026-12-06-deferred-quota-journal.md` on the W2 branch. | `quota_journal.py`, `recover_quota.py`, `report_syncer.py`, `run_execution.py`, `.env.example`, `pyproject.toml` |
| W3 | `refido/rekap-w3-surface` at `22b64cf` | Reads `TASKBOT_REKAP_SHADOW` at read time | `src/api/rekap_shadow_summary.py` projects verdict counts, allow-listed reason counts, rereads and the largest lag into an optional `rekap_shadow` block on the run summary, API model, OpenAPI and GUI. It does not project `pilot_evidence`. | `transaction_report_coordinator.py`, `run_summary.py`, `src/api/http/models.py`, `docs/api/openapi.json`, `gui/contract-projection.txt`, `gui/src/*`, `pyproject.toml` |

Consequences for this plan:

- **W1 evidence is observational.** Stock is whatever integer fields the
  products response carries. Which field is the tabung stock, and whether a
  before/after pair belongs to one attempt, is unknown until the pilot.
  The receipt evidence is a navigation count with no identity. It cannot
  produce `Linked` on its own. P2 adds the identity.
- **The W2 fence ends when the journal row ends.** The operator fence in
  `run_execution.py` is `not journal.deferred_event_ids()`. P1 must keep
  the journal row until every report and batch effect is durable. See the
  next section.
- **W3 is shadow-only.** Its projection hides itself when
  `TASKBOT_REKAP_SHADOW` is 0. Settlement results need their own projection
  in P5 with their own gate. Do not reuse the shadow reason allow-list for
  settlement reasons.

## Source facts the design must respect

Checked in Forge `f21e6ce` and the W2 branch.

1. **Shadow results cannot establish no sale.** `Comparison` produces only
   `match`, `no_match_yet`, `ambiguous` and `error`
   (`rekap_shadow.py`, verdict assignment around lines 113–297).
   `no_match_yet` with `search_missing` or `confirmed_missing` means the
   sale was not visible during the read. DEC-056 states that Phase 1 cannot
   conclude no sale. P1 reuses the matching helpers, not the shadow verdict.
   A shadow `no_match_yet` maps only to the `Empty` exact-search input in
   the table below, and `Empty` alone always holds.
2. **Today's recovery can remove an event before report and batch
   corrections are durable.** `QuotaJournal.reconcile(event_id,
   confirmed_at=None)` deletes the open row (`quota_journal.py`, lines
   199–211). The manual `dismiss_no_sale` path calls it
   (`recover_quota.py`, lines 374–389). W2's `resolve_deferred_event` with
   `confirmed_at=None` does the same. For a sale, `_deliver_row` deletes the
   row once PostgreSQL commits. None of these paths corrects the report
   row, the run summary or the batch item. Once the row is gone, the
   operator fence lifts and nothing durable still records that the customer
   was Unverified, apart from the original `sale_unconfirmed` report row.
   P1 therefore applies effects in this order:
   1. Persist the decision, rule version and receipt claim in the
      settlement store, keyed by journal event ID.
   2. Write the report correction and the batch hold or release, keyed by
      the same event ID, marked pending until step 4.
   3. Call W2's resolver. For a sale this delivers the quota and deletes the
      journal row. For no sale it deletes the row.
   4. Mark the settlement complete and keep the claim for the approved
      lookup horizon.

   A crash before step 3 leaves the journal row, so the fence holds and
   replay resumes from the stored decision. A crash after step 3 leaves the
   settlement record, which replay completes without a new evidence
   decision. P3 never calls `dismiss_no_sale` or the W2 resolver directly.
   The existing manual recovery CLI keeps this gap until the owner decides
   whether manual dismissal should also correct reports and batches. That
   change is outside this rollout.

## Evidence and settlement

Use authenticated operator scope, the exact customer-number search, and all
WIB days touched by the attempt window. Use the full number transiently from
the private checkpoint. Require the exact-search candidate to join the
complete day snapshot by report-row identity and agree with expected
normalized name, mapped category, masked number and quantity 1. A candidate
must fit the persisted start, pre-submit and end boundaries. Same-day earlier
sales require independent attribution outside the window or to another
attempt. Overlapping attempts or a possible intervening submission require
review. Count neither masked matches nor aggregate counts as customer
identity.

Use the positive report offset and preserved fractional precision. Interpret
detail `createdAt` ending in `Z` as WIB wall time for the observed wire shape,
and cross-check the receipt's UTC epoch against the report and detail times.
Use the shadow window and skew bounds as pilot starting points. Pin the
accepted bounds and precision with owner evidence before automatic writes.
Treat pre-click and month-boundary ambiguity as a hold. Fail closed on
unknown cursor shapes and incomplete detail. A valid detail candidate is a
unique, non-canceled unit transaction under the selected report row, with
matching identity, category, quantity and time. Use a separate receipt claim
to enforce one event per shop transaction across runs and locally confirmed
sales. [Shadow findings F524–F533](../activities/2026-12-05-rekap-shadow.md)

The observed receipt document is the detail route with `receipt=true` and
`transactionId`. Return home via KEMBALI KE HALAMAN UTAMA. Current-date report
and recap routes were seen without date keys. Past-date routes carried
`startDate` and `endDate`. Preserve the app's observed route state, use the
same read guard and validate the requested day in the captured responses.
The receipt UUID and the detail receipt number `transactionIdUnique` have
distinct roles. Require a verified join before relying on either. [F535 and F536](../activities/2026-12-05-capture-return-home.md)

### Settlement decision table

Classify each input once, then apply the first matching row. “Any” includes
all values in that column. Business outcomes retain the original processing
classification. An audit hold on a previously terminal local outcome flags
the operator/day for review and leaves that outcome and any posted quota
intact. An attempted sale that cannot be proved stays Unverified and fenced.

- **Local outcome.** `Confirmed` means the existing positive sale path.
  `No sale` means a definitive pre-submit outcome or known business
  rejection under the existing rules. The failed-puzzle exception stays on
  its existing path under DEC-054/060 and is excluded from new settlement
  and streak handling. `Unconfirmed` means the submission may have begun.
  `Unknown` includes legacy events without sufficient provenance.
- **Exact search.** `Unique` means one attributable candidate after
  excluding independently explained rows. `Empty` means a complete exact
  lookup yielded zero attributable candidates, including a clean exclusion
  of prior rows. `Ambiguous` means a collision, multiple eligible rows,
  identity/quantity contradiction, overlapping window, uncertain cancellation
  or an unexplained prior row. `Unavailable` includes incomplete results,
  auth failure and expired budgets. `Not needed` is valid for a local
  no-sale outcome with no post-submit uncertainty.
- **Detail.** `Match` validates one eligible detail transaction. `None`
  means no candidate to inspect. `Conflict` covers mismatched identity/time,
  a cancellation without validated finality, or non-unique details.
  `Unavailable` covers missing or incomplete detail for a candidate.
- **Stock.** `Decrement` and `Unchanged` refer to an attempt-scoped pair
  after owner validation of the UI semantics, measurement interval, freshness
  and isolation. Before approval, any raw value including zero, an apparent
  decrement or an unchanged pair is `Unknown`. After approval,
  `Conflict` means a contradictory comparable pair or a violated
  stock rule. Missing, stale, shared, out-of-order, restocked and otherwise
  noncomparable samples are `Unknown`.
- **Receipt.** `Linked` means independently observed confirmation receipt
  evidence is linked to the unique detail and is unclaimed or claimed by this
  event. `Absent` is an unobserved confirmation receipt. The matching detail
  still supplies its own canonical identity for the durable claim.
  `Unlinked` means a well-formed observed receipt has no verified join yet.
  `Conflict` means a mismatch, foreign scope, or claim by another event.
  A local UI return-home button alone falls under `Absent`.

Day completeness, trusted identity, valid attempt boundaries and enabled
switches are prerequisites for new writes. An unsafe or unavailable day
forces an Unverified hold for attempted events and an audit hold for local
confirmations. If a clearly definitive local no-sale case has no
contradictory evidence, it retains its local classification even when
Rekap is unavailable.

The last column says whether the row's verdict waits for Monday's pilot
data. "No" rows still need the owner gates in the last section before any
automatic write.

| # | Local outcome | Exact search | Detail | Stock | Receipt | Verdict and sufficient evidence | Waits for pilot |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Any | Any | Any | Any | Conflict | Unverified hold. Resolve receipt mismatch or ownership before any new write. | No |
| 2 | Any | Ambiguous | Any | Any | Any | Unverified hold. Establish which attempt owns the evidence. | No |
| 3 | Any | Any | Conflict | Any | Any | Unverified hold. Detail contradicts attribution. | No |
| 4 | Any | Any | Any | Conflict | Any | Unverified hold. Review the contradicting evidence under the approved rule. | Yes. `Conflict` exists only once a stock rule exists. |
| 5 | Unknown | Any | Any | Any | Any | Unverified hold. Recover provenance or use approved manual recovery. | No |
| 6 | No sale | Unique | Any | Any | Any | Unverified audit hold. Review the conflict with the terminal local outcome. | No |
| 7 | No sale | Any | Match | Any | Any | Unverified audit hold. A matching detail conflicts with the local outcome. | No |
| 8 | No sale | Any | Any | Any | Linked or Unlinked | Unverified audit hold. Investigate the observed receipt. | No |
| 9 | No sale | Any | Any | Decrement | Any | Unverified audit hold **after** pilot approval of that stock signal. Until then stock is `Unknown` and row 10 applies. | Yes |
| 10 | No sale | Any remaining | Any remaining | Any remaining | Any remaining | Not sold from the definitive local fact. Keep the original business or pre-submit status. | No |
| 11 | Confirmed or Unconfirmed | Unique | Match | Decrement or Unknown | Linked or Absent | Sold. Exact membership, unique detail, validated time and exclusive claim are sufficient once the positive gate is approved. A confirmed local sale only gets an audit/claim. | No. The pilot's lag and skew bounds pin the time check. |
| 12 | Confirmed or Unconfirmed | Unique | Match | Unchanged | Linked or Absent | Unverified hold until the owner decides how an unchanged pair affects otherwise sufficient positive evidence. After approval, classify such a pair as either conflicting or corroboration unavailable under the versioned rule. | Yes |
| 13 | Unconfirmed | Empty | None | Unchanged | Absent | Not sold **only after** the approved visibility horizon, a fresh complete day and exact check, and the approved stock rule. | Yes, plus an owner decision |
| 14 | Unconfirmed | Empty | None | Decrement or Unknown | Absent | Unverified hold. A decrement is unattributed and unknown stock leaves the proposed negative rule unsatisfied. | Yes, to decide whether a narrower rule is warranted |
| 15 | Any remaining | Any remaining | Any remaining | Any remaining | Any remaining | Unverified hold. Includes inconsistent tuples, missing detail, search unavailable, an unlinked receipt and a local confirmation with an empty search. | No |

**Rows waiting for Monday's pilot data: 4, 9, 12, 13 and 14.** Until the
owner sets the stock rule, every stock value is `Unknown`, so rows 4, 9 and
12 never fire, and rows 13 and 14 hold. The positive row 11 and every hold
row can be built and tested now. Only automatic not-sold for an attempted
sale (row 13) depends on the stock rule. Q21 makes stock the owner's
proposed evidence for that row.

**Mapping W1 output to the inputs.** For a pilot attempt at position `n`,
`pilot_evidence.stock.attempts["n"]` gives the before/after values of each
integer field seen on both sides. The pilot must name the field and show
that a pair brackets exactly one attempt with no other sale or restock.
Until then the plan reads every pair as `Unknown`. `receipts.by_attempt`
counts receipt navigations without an identity. A count of 1 is `Absent`
or `Unlinked` for the table, never `Linked`. `Linked` needs P2's captured
identity joined to the detail. A shadow `match` with `search_detail_matched`
corresponds to `Unique` plus `Match`. A shadow `no_match_yet` corresponds to
`Empty` plus `None` only. It is never a not-sold verdict.

Apply the no-sale rule only to a fresh comparable attempt pair. Any missing
recheck, in-flight candidate, uncertain cancellation, unexplained total,
or backfill makes the negative result a hold. A valid positive match
without stock remains possible if the owner approves that rule. Stock
alone, a receipt URL alone and a timed-out exact search are insufficient.
Encode the table as a product test that assigns every tuple one result
under each approved rule version. With the negative rule disabled, all
attempted-sale negative cells stay held. Profile display text and the
absence of another browser are insufficient authentication or exclusivity
proof. Validate DEC-056's single-session assumption in the pilot and
require operator custody over the attempt window.

## Work packages and ownership

Names of new modules, switches and command options below are proposals.
Use existing entry points and compatible import paths. All new switches
default to `0`. W2's `TASKBOT_QUOTA_DEFERRED_EVENTS` is a prerequisite for
P1, P3 and P6. W1 and W3 add no switch beyond `TASKBOT_REKAP_SHADOW`.

| Package | Owns (new files in italics) | Switch, default 0 | Depends on | Can start |
| --- | --- | --- | --- | --- |
| P1 Settlement engine | *`operator_run/rekap_settlement.py`*, *`quota_delivery/rekap_settlement_store.py`*; later `quota_journal.py`, `report_syncer.py`, operator quota writer | `TASKBOT_REKAP_SETTLEMENT`, `TASKBOT_REKAP_NO_SALE` | W2 merged; W1 matching helpers; P4 day result | Pure decision table and store now, journal edits after W2 |
| P2 Receipt recording | *`operator_run/rekap_receipt.py`*; `pages/sales_check_page.py`; one hook in `transaction_processor.py` | `TASKBOT_REKAP_RECEIPT_CAPTURE` | W1 merged (route facts, `shop_origins`); W2 for the event association | Parser and capture tests now, processor hook after W1 |
| P3 Reconcile-only command | *`scripts/rekap_reconcile.py`*; shared validation in `recover_quota.py` after W2 | `TASKBOT_REKAP_RECOVERY` | W2 merged; P1, P4, P5 contracts | Command acceptance against fakes now |
| P4 Day-total check | *`operator_run/rekap_day.py`*; later `rekap_matching.py`, `rekap_reader.py` | None of its own; runs under the settlement and recovery switches | W1 merged (`rekap_reader.py`) | Day and history cases now |
| P5 Reports, status, batches | `transaction_report_coordinator.py`, `api_worker.py`, `run_execution.py`, `batch_store.py`, `run_summary.py`, API models, `openapi.json`, `gui/contract-projection.txt` | Projections under `TASKBOT_REKAP_SETTLEMENT` | W2 merged (`run_execution.py`), W3 merged (coordinator, summary, API, GUI) | Effective-outcome contract tests now, file edits after W2 and W3 |
| P6 Continuation | `transaction_processor.py`, `account_runner.py` | `TASKBOT_REKAP_CONTINUATION` | W1, W2, P2 hook, Phase 2 hook, P5 fence | Switch-off tests in its own files now |

Shared files that two packages need are edited by one owner at a time:
`account_runner.py` (W1, then the integration owner's Phase 2 hook, then
P6), `transaction_processor.py` (P2's hook, then P6), `rekap_reader.py`
(W1, then P4) and `report_syncer.py` (W2, then P1).
Proposed Phase 2 controls are `TASKBOT_REKAP_RECEIPT_CAPTURE` for private
receipt recording, `TASKBOT_REKAP_SETTLEMENT` for in-run writes,
`TASKBOT_REKAP_NO_SALE` for the approved negative rule and
`TASKBOT_REKAP_RECOVERY` for the reconcile-only entry point. Phase 3 uses
`TASKBOT_REKAP_CONTINUATION`. Day completeness and fencing are mandatory
with settlement. They have no bypass switch. Validate prerequisites
before any login or sale. Have the integration owner serialize
`.env.example`, strict-module list and overlapping fixture changes.

### P1 · Settlement engine and durable application

- Own new `src/business_workflow/operator_run/rekap_settlement.py` and
  `src/database/quota_delivery/rekap_settlement_store.py`, plus integration
  changes to W2's `quota_journal.py` and `report_syncer.py` after W2
  lands. Own the event-scoped quota writer extension if required in
  `src/database/operator_quota_store/`. Agree on a typed decision,
  evidence and effects contract with P3–P5 before integration.
- Use W1's normalized observations and existing matching helpers. Consume a
  validated day result from P4. A persisted command identifies the operator
  destination, journal event, original run/item, evidence time, rule
  version, receipt claim, and required effects. Hold incomplete legacy
  events for manual review. Explicitly distinguish a delivery event UUID
  from a shop transaction identity.
- Under the W2 lease, atomically record the decision and receipt claim
  before writes. Scope uniqueness to the authenticated shop account and
  canonical shop transaction identity across dates, runs and restarts.
  Reserve identities for locally confirmed sales too. Store only the
  minimum private linkage approved by the owner, for example a stable keyed
  fingerprint of the canonical ID with approved key and retention handling.
  Inability to persist or compare the claim is a hold.
- Replay the same immutable decision by event UUID. Sold uses the existing
  quota delivery receipt transaction with validated shop event time, through
  W2's `resolve_deferred(event_id, confirmed_at=<shop time>)`. No-sale
  uses `confirmed_at=None` and changes neither quota nor the operator
  customer row. Call the resolver only after the report and batch effects
  are durable, in the order given under source fact 2. Complete the
  settlement record only after DB, effective report and applicable run/batch
  acknowledgements. Keep claims after completion for the approved lookup
  horizon. Preserve legacy drain and expose pending effects to recovery.
- The quota writer must retain newer customer status and dates on historical
  delivery, and credit only the receipt's WIB month. Prove both legacy and
  normalized store paths if supported in the pilot. Hold an unsupported
  target/state rather than silently updating the wrong month or dropping a
  historical increment.

### P2 · Receipt recording at confirmation

- Own `src/web_automation/pages/sales_check_page.py` and its outcome contract
  for the observation seam. Own a private recording adapter. Sequence
  the minimal hook in `transaction_processor.py` after W1 and before P6.
  W1's `PilotObserver` already recognizes the receipt navigation but keeps
  only a count. P2 reads the identity at the confirmed outcome instead of
  widening W1's observer, so the shadow artifact stays identity-free.
  P1 owns journal persistence. Use W1's observed shapes and W2's checkpoint
  association when integrated.
- At confirmed outcome observation, before `_finish_confirmed_sale` navigates
  home, read the current receipt document identity and only already observed
  confirmation data. Exclude the customer-update flow and stale receipts.
  Record available values privately with the current event and attempt
  time. Missing or malformed capture leaves the receipt absent or unlinked
  and preserves the existing local flow. Never open or send a receipt to
  collect evidence. Resolve its relationship to the detail receipt during
  the guarded read. Default off preserves observer timing and output.

### P3 · Reconcile-only recovery command

- Own the new operator-scoped CLI entry under `scripts/` and any shared
  validation extraction in `recover_quota.py`. Preserve the manual
  confirmation and dismissal prompts and their existing timestamp checks.
  Use P1's durable selection and replay, P4's day gate and the P5 export
  of held run/item state. Ship the command off until its separate owner gate.
- Require an explicitly selected operator and stopped run/event scope,
  verify destination and shop identity, take the same writer lease used by
  the operator, and refuse a concurrent run. Fresh login must be approved
  for this command. After login read only with the guarded Rekap path.
  No sales processor is created. Dry-run previews aggregate counts and
  reasons. Applying decisions also requires the settlement switch and
  explicit apply mode. Resume already-journaled effects without another
  evidence decision. Clean up on lost auth, read budget exhaustion or
  interruption and leave unresolved events held.
- Phase 2 in-run settlement runs inside the active session after processing
  and before browser teardown on normal completion and safe
  unconfirmed-sale exits. Keep confirmed and deferred evidence at that
  boundary. On owner Stop, dashboard unusable, lost auth or force-kill,
  preserve the stop cause and hand pending work to P3. The in-run
  `account_runner.py` hook is owned by the integration owner after P1,
  P4 and P5 ready, and before P6.

### P4 · Day-total and history check

- Own a new day-validation module adjacent to `rekap_matching.py`. Reuse
  its `complete` parser and `BrowserReader` from `rekap_reader.py`.
  Add changes to those files only after W1 and in coordination with P1.
  W1 observations enrich attempt evidence. W2 and P5 supply confirmed
  delivery history and trusted local run scope.
- For each operator/WIB day, compare stable summary/report/summary under
  the same date and operator. Check unique report keys, positive unit
  counts, category totals where mapped,
  `sum(row.total) == summaryReport.sold == totalQuantity` and unit-row
  count. Compare the complete snapshot to all attributable confirmed
  TaskBot events for that day, deduplicated across current and earlier runs.
  Explain extras as separately attributable earlier or manual sales.
  Unknown history, a deficit, unexplained surplus or unstable reread
  blocks automatic writes on the affected day. Failure on either side
  of a midnight-spanning attempt blocks that attempt.
- Compare report and summary scope using the independent dummy ledger.
  Reuse the guarded client's bounded deadline, request limits and pacing
  as a starting point. Validate them against the pilot and leave uncertain
  results held on auth failure, throttling, a slow page or a cursor shape
  without a proven pagination contract.

### P5 · Effective reporting, run status and batch fencing

- Own `src/reporting/transaction_report_coordinator.py`, `api_worker.py`,
  `src/controllers/run_execution.py`,
  `src/database/app_store/batch_store.py` and related run/schema changes.
  Own `src/api/run_summary.py`, the API schema, `docs/api/openapi.json`
  and `gui/contract-projection.txt` after W3 integrates. Use P1's outcome
  and effect contract and W2's unresolved-event IDs. Keep D2's wider
  technical error customer-status change separate.
- Preserve the original processing event and write a replayable correction
  keyed by journal event. Readers derive exactly one effective outcome
  per event, with atomic publication or an explicit pending status while
  rebuilding summaries. Sold projects `completed` with normal successful
  quota delivery. Not sold projects report-only `no_sale` /
  `rekap_no_sale`. Unverified keeps `error` / `sale_unconfirmed` on
  legacy reports and projects an explicit Unverified hold on enabled
  surfaces. Keep original stop reason, aggregate reconciliation reasons
  and actual persistence status.
- Replace the enabled path's status-only batch reduction. Use a held batch
  state or equivalent durable fence keyed by original event and item.
  `take_items_for_run`, `release_run_items`, `finish_if_done`, retention,
  interrupted-run recovery and deduplication must honor it. Fence both
  before selection at startup and at the submit boundary, including
  manual/direct input and database queues. Keep duplicate inputs and
  inherited holds ineligible. If a crash precedes publication of an
  item-level hold, the existing operator/destination gate must prevent
  a claim or submission until the hold is reconstructed. Unreached items
  and unrelated technical retries retain their current behavior.
  An originally Unverified customer is never requeued automatically,
  including after a no-sale settlement. The owner can separately authorize
  a new intentional submission policy.
- Advance run and batch effects idempotently under the application DB
  transaction and keep recovery linkage until effects are acknowledged.
  Avoid schema or default response changes visible to switch-off callers.
  Project aggregate counts and approved reason labels only. Exclude full
  customer numbers, receipt identities, raw URLs, credentials and raw
  payloads from the new projections, logs and evidence exports.

### P6 · Continuation after Phase 2

- Own `src/business_workflow/customer_transaction/transaction_processor.py`
  and `src/business_workflow/operator_run/account_runner.py` after P2
  and the Phase 2 hook land. Use W2's durable deferral and P5's fence.
  Require configured durable quota delivery, compatible journal migration,
  live Phase 2 and explicit continuation enablement.
- Preserve local observation timing and failed-puzzle handling initially.
  On an otherwise recoverable post-submit uncertainty, durably defer the
  event and fence the customer before clearing the active checkpoint.
  Use W2's order: the reporter persists the `sale_unconfirmed` row, then
  `DatabaseReportSyncer.defer(event_id)`. W2's next-customer check refuses
  a new checkpoint unless the durable deferral set equals the run-owned set.
  A reopened journal starts with an empty run-owned set, so a restarted run
  cannot inherit deferrals and continue.
  Require actionable dashboard, live session and healthy
  journal/report/stock state before starting a different customer.
  A stop request, loss of session, unusable dashboard, exhausted stock,
  deferral failure or other unsafe condition stops the operator even on
  the first Unverified. Preserve its event and the failure cause.
- Count newly deferred unexpected Unverified customers in processing
  order. Stop after deferring the second consecutive one, before any
  third customer. A completed, definitive intervening customer breaks the
  streak, including a failed puzzle once the existing flow reaches its
  definitive terminal outcome. Preserve its retry behavior within that
  customer. Ignore input duplicates and rows never reached. Include a
  failing test for that failed-puzzle case. Treat restart as
  recovery of the old run before any new sales, with inherited fences
  and no same-run streak reset shortcut. Only the same active run may
  proceed with its sanctioned deferred set. Other operators remain independent.

### Parallel order

1. While W1–W3 run, P1 can write the pure table and independent effect
   contract tests, P2 can design the receipt parser, P3 can add command
   acceptance cases against fakes, P4 can write day/history cases and P5
   can design the effective outcome contract. Use package-specific test
   files. Hold edits to W1/W2/W3 files and shared fixtures.
2. Integrate W1 and W2 before wiring P1/P2. In parallel, P4 owns the guarded
   day adapter, P3 owns the command, and P5 owns reporting/application
   storage. Sequence P5's API and GUI projection after W3. P1 owns the
   shared event and settlement journal, P5 owns app/batch storage, and
   their integration passes acknowledgements through the shared contract.
3. Integrate the in-run hook after P1/P4/P5 and P2's processor hook. Run
   the joint crash and replay suite with P3. Roll out Phase 2 only after
   the pilot gates. P6 can build switch-off tests earlier in its own
   files and change the two runner files once the Phase 2 hook is stable.
   Use a single owner to integrate configuration, strict mypy entries,
   fixture changes and generated contracts.

## Test-first matrix

For each slice, capture the failing case against the parent revision, the
passing case, and the amended behavior under a deliberate mutation. Revert
the mutation and rerun. Use the repo's
[Rekap loopback fixture](../../tests/harness/rekap_fixture.py) and
[worker shop](../../tests/harness/worker_shop.py) as independent ledgers.
Seed truth directly in the shop and assert effective reports, batch state,
delivery receipts and operator state through supported entry points.
Generate no expected counts from the settlement output. Add new fixtures
and test IDs. Obtain owner approval with exact before/after mapping for
any changes to existing tests, following DEC-053, DEC-057 and DEC-058.

| Package | First red cases and acceptance cases | Mutations that must fail |
| --- | --- | --- |
| P1 | Enumerate the decision product, including disabled negative policy, incomplete legacy event, exact hit with missing detail, receipt collision across runs, conflict and approved positive/negative cases. In the dummy shop, lose the response after commit, then replay one shop sale once. Exercise late receipts across WIB midnight/month reset and behind newer customer status on each supported target. | Replace exact search with masked lookup. Treat a negative snapshot as no sale without the approved horizon or stock. Map a shadow `no_match_yet` to not sold. Read a W1 receipt count as `Linked`. Drop receipt ownership, write DB before decision, use recovery time as receipt time, or call W2's resolver (which deletes the journal row) before the report and batch effects are durable. |
| P2 | Real-shaped synthetic confirmation URL and detail identity join. Exercise capture-before-return-home, customer-update result, stale/wrong-origin route, missing IDs, malformed duplicate query keys, crash before/after capture and both date-route shapes. Assert no extra sale/network write and no identity in new public output. | Accept the update page, capture after navigation, reuse a previous attempt's receipt, conflate the two IDs, or log a raw URL. |
| P3 | Run the command against a stopped/crashed run, open legacy event and partially applied decision. Reject a live lease and wrong operator/run, preserve held events on lost session and throttling, and prove dry-run makes no settlement changes. Record independent shop traffic for fresh login plus guarded reads only. | Bypass lease, accept foreign scope or redirects, apply on dry-run, enter transaction processing, or clear on auth loss. |
| P4 | Stable and mismatched summary/report/summary, same-count substitutions, category mismatch, 100-row truncation and above-limit fixture, unexplained earlier/manual sale, missing local history, offset and fractional boundaries, unfamiliar cursor, late visibility and cross-day hold. | Accept matching row count alone, omit the second summary, skip exact history attribution, interpret detail `Z` as UTC, or use local machine date. |
| P5 | Read one effective outcome through reports, API summary/detail and GUI. Verify sold completes, no sale is terminal with zero increment, and Unverified is held through batch retry, Stop recovery, retention, direct input and database queue. Run switch-off contract drift and exercise unrelated technical retries. | Treat a hold as error eligible for retry, requeue it during interrupted recovery, finish/delete a held batch, publish duplicate report rows, lose the stop cause, or expose a private identity. |
| P6 | One Unverified followed by a confirmed sale and another Unverified breaks the streak. Two consecutively Unverified stop before a third submit. Duplicate input, failure before submit, failed puzzle, dashboard overlay, lost session, out-of-stock, graceful Stop, force-kill/restart and deferral failure retain the specified protections. Assert no second submit for any fenced customer and that other operators can finish. | Stop after one, allow three, reset on skipped input or restart, continue before durable deferral, continue on failed dashboard/auth, or enable with Phase 2 off. |

### Crash and restart cases across packages

Use process kill for force-kill cases, and a separate owner Stop signal for
graceful cases. Check independent shop submit count and all persistence
boundaries after each restart, including repeating recovery. Hold conditions
for lost sessions and failed reads must preserve the original stop code and
never resubmit. Use mixed outcomes in one run and test another operator
sharing the worker process.

| Kill or failure point | Required restart invariant |
| --- | --- |
| After durable pre-submit checkpoint, before/during click or before recording Unverified | Missing report or receipt cannot prove no sale. Resolve conservatively from the private checkpoint, and fence selection before any new login or submit for that destination. |
| After shop commit, before local confirmation receipt or row | A unique attribution counts once. Missing evidence holds. Observe at most one shop submit. |
| After durable deferral, before publication of a hold or active pointer transition | On restart recover the persisted event, rebuild the fence, and keep the operator blocked for new sales until reconciliation and pending effects finish. |
| After settlement decision and claim, before DB delivery | Replay the original decision. The claim remains reserved across attempts and restarts. |
| After quota delivery commits, before journal acknowledgement | Replay with the same event UUID. Assert one quota increment with the correct WIB month and no replacement of newer status. |
| After effective report commit, before its acknowledgement or before run/batch update | Replays expose one effective row. Fenced items remain held until app effects finish. |
| After report and batch effects, before W2's resolver | The journal row still exists, so `run_execution.py` keeps the operator fenced. Replay calls the resolver once with the stored decision. |
| After W2's resolver deletes the journal row, before the settlement record completes | The operator is no longer fenced by the journal. Replay completes from the settlement record without a new evidence read, and the customer stays out of every queue through P5's batch hold. |
| Settlement or recovery started across WIB midnight or the first of the month | Each touched day is read and checked separately. A sale credits the receipt's WIB month, and newer customer status stays. A failed check on either day holds the attempt. |
| After run/batch commit, before ack; after all acks, before retirement | Replays preserve final state/counts with no repeated increment or retry. Retirement leaves the retained claim available for future conflict checks. |

**Status 2026-12-23.** Done, see the [row-to-test map](../activities/2026-12-23-recovery-lane.md#crash-and-restart-cases).

**Status 2026-12-22 (history).** Many rows already have unit or PostgreSQL tests, for example
`test_crash_replays_the_stored_decision_once`,
`test_crash_after_resolver_completes_from_the_settlement_record`,
`test_the_command_settles_a_stopped_run_once` and
`test_attempt_across_wib_midnight_and_month_reads_both_days`. This was read from test names, and
no row-to-test map exists. The harness kills a real process only right after a confirmed sale
(`api_crash`) and in the older recovery cases, not between the settlement writes. Next step:

1. Map each row to a test by ID, and mark the rows without one.
2. Add a harness case that ends the process between the decision, the database delivery, the
   report commit and the resolver, then restarts twice. Count shop submits and quota
   independently.
3. Add the separate owner Stop at the same points. The original stop code must stay.

Run new focused tests, `uv run --locked ruff format --check .`,
`uv run --locked ruff check .`, `uv run --locked mypy .`, Markdown and
contract drift checks, and compare complete default suites by ID with
`uv run --locked python -m scripts.compare_junit <base.xml> <candidate.xml>`.
Keep the switch-off external golden master blocking
(`tests/harness/replay_external.ps1 -Mode golden`). Reuse
[F527/F528](../activities/2026-12-05-rekap-shadow.md) as the command precedent.
Use scratch `LOCALAPPDATA` and `--basetemp`, disabled dotenv, the
locked environment, loopback and synthetic records on nonreserved ports.
Use PostgreSQL only by explicit cluster allocation and verified test
allow-list. For each phase log tested revisions, case IDs, killed
mutations and comparison outputs in its activity note.

## Owner gates and supervised pilots

1. **Monday shadow pilot.** Owner runs one operator/small queue with
   W1 and Phase 1 shadow explicitly enabled. Capture sanitized counts of
   stock pairs, unchanged/decrement/zero and unavailable observations,
   receipt join shapes, verdicts, lag bounds and manual adjudication per
   evidence class. Measure confirmed, ambiguous and genuine no-sale
   examples, first visibility versus first tested reread, stock update
   timing and whether unrelated stock changes can occur. Check the normal
   sale flow under the guarded browser setup. A quiet pilot with no
   negative samples leaves the no-sale rows blocked. Obtain a separately
   supervised lag/month-end example if needed. The owner reads the
   private `rekap-shadow.json` for `pilot_evidence`, because W3's API
   block carries only verdict and reason counts. W1's observer stays off
   when `DEBUG`, `PWDEBUG` or interaction diagnostics are set, so keep them
   off. Report back, without customer data: which `stock.fields` key moves
   with sales, `matches_confirmed` and `matches_confirmed_and_unconfirmed`
   per field, the per-attempt pairs for each unconfirmed attempt,
   `dropped_snapshots`, `observation_complete` and
   `receipts.matches_confirmed`.
2. **Receipt and W2 prerequisites.** Owner reviews the private
   receipt linkage, retention and redaction, approves the receipt
   observation switch after the shadow witness, and reviews migration,
   lease contention, rollback/restart and fence rehearsal before enabling
   the W2 switch. Keep W3 additive and require its contract/surface
   evidence before enabling its own gated projection. Neither a
   presentation flag nor a journal migration authorizes settlement.
3. **Positive Phase 2.** Owner approves exact-search semantics,
   transaction linkage, skew/clock and lag scope, timeout/limits,
   operator exclusivity, allowable shop reads, and operator/day
   history completeness. Approve customer status and batch handling and
   supported DB targets/month-boundary behavior. Require the integrated
   synthetic checks, independent golden master and read-only pilot
   comparison. Owner explicitly enables settlement for a small
   supervised operator run. Compare shop evidence, quota receipt,
   customer state, effective report and batch result per outcome before
   wider rollout. Leave the negative switch off.
4. **Negative Phase 2 and recovery.** Owner sets the stock rule,
   lag horizon and day/exact recheck limits from pilot evidence. Approve
   negative verdicts only after independent positive and negative
   adjudication shows the rule distinguishes a late sale from no sale.
   Approve fresh-login scope for reconcile-only and supervise a dry-run
   of a stopped run followed by explicit apply on a small held set.
   Demonstrate idempotent restart and that the original owner Stop remains
   recorded. Approve retention and rollback steps for unresolved state.
   A missing acknowledgement leaves the event recoverable and fenced.
5. **Phase 3.** DEC-060 fixes option B and the cap. Start the supervised
   pilot only after automatic settlement is live and verified. Confirm
   the designated operator, small queue, eligibility rules and hold
   handling; rehearse the second-Unverified stop, owner Stop and restart
   on the dummy shop first (done on 2026-12-24,
   [note](../activities/2026-12-24-hold-rehearsal.md)). Keep the continuation switch off if Phase 2
   fails, any fence can be bypassed or the owner has not cleared rollout.
   Disable continuation first on rollback and freeze new automatic
   decisions if the evidence rule is suspect. Replay already-approved
   effects under the compatible journal reader. Drain or explicitly review
   outstanding decisions while fences are still honored before turning
   off supporting switches or rolling back the journal reader.

## Risks and UNVERIFIED items

- **UNVERIFIED:** W1 stock comparability, stock behavior across restocks or
  other sales, genuine no-sale examples, visibility tails at month end,
  and acceptable time and stock thresholds. Monday supplies evidence for
  the decision, including whether a later pilot is necessary.
- **UNVERIFIED:** the new-sale confirmation URL's exact relation to
  `transactionIdUnique`; the capture observed a historical receipt.
  Exact-search specificity, cross-day/cancellation semantics and
  detail pagination beyond the observed cursor shape still need owner
  evidence. Preserve holds for unknown wire shapes.
- **PARTIAL:** 100 shop rows agreed with summary in the observed captures.
  Complete results above that size and F536's DOM quantity check are
  unverified. Use API totals and the day gate. Limit automatic attribution
  to days with complete independently explained history.
- **UNVERIFIED:** W2 verified migration, lease contention, legacy replay
  and single-event resolution on the dummy shop (F542–F546). Its rollback
  with open deferrals in production, persistence after mixed effect
  failures, API/GUI and batch corrections, and both
  operator-store paths under late and cross-month delivery. The tests
  in this plan are acceptance work.
- **UNVERIFIED:** W1's stock evidence. The products response's integer
  fields have unknown meaning, snapshots are capped at 256 with 32
  pending, and dropped snapshots make a pair noncomparable. Stock may be
  refreshed by the dashboard on its own schedule, so a before/after pair
  may not bracket one attempt.
- **RISK:** the existing manual recovery (`dismiss_no_sale`) and W2's
  resolver delete the journal row without report or batch corrections.
  Phase 2 orders its effects around this. The manual path keeps the gap
  until the owner decides otherwise.
- **RISK:** two shadow integration cases in
  `tests/integration/test_rekap_shadow.py` failed once in the Forge default
  suite (`duplicate_mask-completed-match` and
  `pagination-needs_review-ambiguous`) in this task's baseline and passed
  in the candidate run on identical code. W2 saw the first one fail and
  pass on a focused rerun. P4
  extends the same fixture, so fix the flake before using these cases as
  acceptance evidence.
- **UNVERIFIED:** live browser sale behavior with the read guard, safe
  fresh-login recovery scope and settlement at production request volumes.
  The owner runs supervised real-shop pilots. Keep D2 and historical
  customer-status repair outside this rollout.
