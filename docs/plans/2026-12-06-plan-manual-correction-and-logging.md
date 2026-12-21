# Manual no-sale correction and read-only logging levels

**Status 2026-12-21, W16.** MC1–MC6 are built on `feature/manual-correction` behind
`TASKBOT_REKAP_MANUAL_CORRECTION=0`, following RB1–RB13 below, with migration 009 and the
[owner guide](../guides/how-to-correct-an-unverified-sale.md). The switch stays off. The
owner's gate remains: a supervised dummy-shop rehearsal, then migration 009, its grants and
the switch. Evidence and findings F787–F794 are in the
[activity note](../activities/2026-12-21-manual-correction.md).

**Status 2026-12-19 (history).** The [Recovery page](../guides/gui-user-guide.md#recovery-review)
and optional worker jobs now expose the existing quota decisions, including
no sale. The wider report correction in this plan remains open.

**Status 2026-12-21.** Before MC1–MC6 are built, re-baseline them on the recovery
actions of `63602c2`, which already record the quota decision and update the hold,
so that only the report and batch correction is added. The owner reports the
recovery actions activated.
[Open-work register, W16](../activities/2026-12-21-plan-handoff-recap.md#agent-implementation)

**Re-baseline 2026-12-21 (W16, task `task_dda30cb5712b`).** Checked against `forge`
`58ed15e`, the recovery actions of `63602c2`, DEC-064 and the later DEC-082/083. The
sections below stay as the original design. Where they differ, this list wins:

- **RB1 · Batch and hold.** DEC-082/083 supersede Manual correction Q1 and Q2: a
  customer settled as not sold returns to their own batch unless their status blocks
  it. `dismiss_review_batch` (`63602c2`) already applies that, so the correction keeps
  it and adds no batch rule of its own.
- **RB2 · Job seam and audit.** The job is a `taskbot_app.recovery_job` row (migration
  008) run by `process_next_recovery`, not parity I1's `maintenance_job`. The audit is a
  new `taskbot_app.recovery_correction` row per job (migration 009), kept indefinitely
  (Q8). Migration 009 also adds `cancelled` and a cancel function for queued jobs.
- **RB3 · P1's store stays read-only.** The owner's decision is not written to P1's
  store. Its record is read as evidence and, as in `63602c2`, an unfinished or final
  automatic record refuses the job. The deferred journal format is therefore not
  required (Q5 allowed it, it does not demand it).
- **RB4 · Crash.** `63602c2` keeps its rule: a job found `running` at worker start
  becomes `check_required` and is never repeated. The report correction is written
  before the journal row is removed and is idempotent, so the owner's new request
  converges. The automatic resume of section 3.7 is dropped.
- **RB5 · Report correction.** The run's `rekap-settlement.json` gets the decision
  (`not_sold`/`owner_no_sale` or `sold`/`owner_sale`, rule `owner/1`) through the
  existing `record_effect`, and its `summary.json` block is rebuilt, when exactly one
  report row has the attempt's start time and that row is an unconfirmed sale. The
  owner reasons are their own set beside P1's 30 codes. Reports show the corrections
  when either `TASKBOT_REKAP_SETTLEMENT` or `TASKBOT_REKAP_MANUAL_CORRECTION` is on
  (F623).
- **RB6 · Confirmed sale (Q3).** The existing `confirmed` route and CLI command get the
  report correction under the switch. The corrections route takes `no_sale` only.
- **RB7 · One no-sale path.** With the switch on, the old `POST .../no-sale` route
  answers 409 `correction_required`, and the CLI `no-sale` applies the 60-minute rule
  and the report correction (Q4, Q7). With it off, both stay exactly as they are.
- **RB8 · Waiting.** A job that waits for a busy operator is refused after 10 minutes,
  as in migration 008, not 30.
- **RB9 · Rehearsal.** Under DEC-083 the corrected customer is sold to again in the
  batch's next run. The joint test expects that second submit, not "exactly one".
- **RB10 · Prerequisites.** The switch needs `TASKBOT_API_RECOVERY_ACTIONS=1` on the
  API and worker. Without migration 009 the routes and worker refuse with
  `prerequisites_missing`. Default 0, no change to an installation.
- **RB11 · Fingerprint (review of `427507b`).** Section 3.5 left out the run's shadow.
  A shadow match adds the `rekap_found_match` warning and the `matching_row_explained`
  check, so the fingerprint now also covers the shadow's verdict and reason and the
  derived warnings and required checks. Evidence times stay out. The worker also
  compares the ticked checks of the audit row with the checks the evidence requires
  and refuses with `checks_incomplete`.
- **RB12 · Rollback.** This replaces the rollback paragraph of section 8. Switch off:
  the correction routes are gone, the worker refuses a queued correction with
  `switch_off`, and its job stays readable through `GET /v1/recovery/jobs/{job_id}`
  while recovery actions are on. A job found running becomes `check_required` (RB4);
  nothing resumes it. The undo of 009, after the API and worker are stopped and the
  audit is archived, locks the job table and, in the same transaction, refuses queued
  corrections and marks running ones `check_required` before the audit is dropped.
  Without that a correction job would look like a legacy no-sale and run without the
  switch, the fingerprint or the 60-minute rule.
- **RB13 · Mixed switches.** Each process follows its own switch. API on and worker
  off: corrections are refused with `switch_off`. API off and worker on: a legacy
  no-sale job gets the 60-minute rule and the report correction (RB7). Neither order
  applies a no-sale without its checks.

Evidence and results: [W16 activity note](../activities/2026-12-21-manual-correction.md).

**Status 2026-12-14 (history).** The read-only logging view (LG1) is merged. The manual
correction packages MC1–MC6 are approved (DEC-064) and not built. Until then,
settle an unconfirmed sale with `recover_quota`.

**Status 2026-12-06 (history).** Advisory design (task D3), before anything was built.
Base: local `forge` at `b650e48`. The Phase 2 branches were read with
`git show` only: P1 `refido/rekap-p2-settlement` at `80a1043` (count rule of
DEC-062), P5 `refido/rekap-p2-reporting` at `2d3361a`, P3
`refido/rekap-p2-reconcile` at `d5cfbb7` and P4 `refido/rekap-p2-day` at
`081a0f6`. `refido/rekap-p5b-holds` had no commits of its own yet. Evidence
and findings F620–F625 are in the
[activity note](../activities/2026-12-06-design-manual-correction.md).

The owner's decisions this plan applies:

- **Operator API Q22 and DEC-062/063.** A manual no-sale is the fallback when
  automatic Rekap settlement cannot settle an event, and it also covers
  events from runs without settlement. It goes through the same ordered
  path as Phase 2: record the decision, correct report and batch, then
  remove the journal event. It must work from the API and the desktop GUI,
  with a step-by-step guide, so the owner only reviews, corrects and
  decides.
- **Operator API Q25 and DEC-063.** Open Rekap holds older than one day
  (H+1) are listed as needing action. Task P5b builds that list in parallel.
- **Parity Q9.** Recovery actions run in the worker under the journal lease.
- **Parity Q10a.** Logging levels are shown read-only in the API and GUI.
  Debug and pause, log storage, bind, port and secrets stay local.

Sections: [1. What the owner gets](#1-what-the-owner-gets) ·
[2. Facts the design must respect](#2-facts-the-design-must-respect) ·
[3. Manual correction design](#3-manual-correction-design) ·
[4. GUI screens and confirmation flow](#4-gui-screens-and-confirmation-flow) ·
[5. Owner guide draft](#5-owner-guide-draft) ·
[6. Tests first and mutations](#6-tests-first-and-mutations) ·
[7. Read-only logging levels](#7-read-only-logging-levels) ·
[8. Packages, ownership and order](#8-packages-ownership-and-order) ·
[9. Owner questions](#9-owner-questions) ·
[10. Risks and UNVERIFIED items](#10-risks-and-unverified-items)

## 1. What the owner gets

- On the GUI's **Recovery** page, a **Needs your decision** list. It shows
  every sale TaskBot could not confirm and that no one has settled yet, with
  the evidence needed to check it in Rekap Penjualan. Items older than one
  day are marked.
- For one item, **Record no sale** shows exactly what will change (journal,
  report row, batch item, batch, Rekap hold, operator block) and what will
  not change (quota, customer status). The owner ticks what they checked in
  Rekap Penjualan, confirms twice, and the worker applies the change.
- The change is the Phase 2 settlement path with an owner decision instead
  of an automatic one. Reports and batches show the corrected outcome, and
  the operator is free to run again once its last open event is settled.
- The same actions exist in the API. The CLI `recover_quota no-sale` can use
  the same path once its switch is on (Manual correction Q7).
- In **Settings**, a read-only **Diagnostics** card shows the effective
  logging levels. It shows level names only.

## 2. Facts the design must respect

1. **Today's manual no-sale deletes the journal row and nothing else.**
   `dismiss_no_sale` calls `QuotaJournal.reconcile(event_id,
   confirmed_at=None)` (`src/database/quota_delivery/recover_quota.py`), and
   `reconcile` deletes the `ready=0` row for both an active checkpoint and a
   W2 deferral (`quota_journal.py`, `reconcile`). The report row keeps
   `error`/`sale_unconfirmed`, and the batch item is not touched.
2. **Without settlement, an Unverified customer is retried after a manual
   no-sale (F620).** The reporter writes status `error` with label
   `sale_unconfirmed`. `error` is in `TECHNICAL_OUTCOMES`, so
   `record_run_results` returns the item to `pending` while
   `attempts < max_attempts` (default 3). Once the journal row is gone, the
   next run submits that customer again.
3. **P1 applies a decision in a fixed order and replays it.**
   `Settlement.replay` runs `EffectsPort.publish` → W2's resolver (only when
   `quota` is in the effects) → `EffectsPort.acknowledge` → `store.complete`.
   A final decision (`sold`, `not_sold`) is immutable. A hold can be replaced
   by a later decision. The store is SQLite in the journal folder and opens
   only from a journal opened with deferrals, under the writer lease.
   `Settlement` takes an injected `journal`, `effects` and `enabled` gate.
4. **P1 checks the WIB host offset for a not-sold verdict too (F621).**
   `_resolve` raises `SettlementHeld("host_offset_not_wib")` for any final
   verdict on a non-WIB host, although a not-sold verdict writes no quota.
5. **P5's gates read `TASKBOT_REKAP_SETTLEMENT` directly (F623).**
   `RekapSettlementEffects.publish`/`acknowledge`,
   `TransactionReporter.apply_settlement` and the summary projection all
   refuse or hide when it is 0. A manual correction could not run or be seen
   unless automatic settlement is also on.
6. **P5's batch effect needs an application run; its report effect needs a
   unique report row (F625).** The adapter refuses a `batch` effect whose
   `run_id` is not its run. The reporter raises `LookupError` unless exactly
   one row has the event's start time. An event whose row was never written
   (force-kill before the outcome) can never be published with `report` in
   its effects.
7. **A `rekap_hold` row blocks the customer forever (F622).**
   `held_customer_numbers` matches any `rekap_hold` row regardless of its
   outcome, and the hold stays after a not-sold settlement. Nothing releases
   it.
8. **The API can read most evidence but not all (F624).** The recovery
   reader reads `ready` but not W2's `deferred` column. P1's store has no
   read-only open (P3 asked for one). The run's `rekap-shadow.json` holds a
   per-attempt `event_id`, `verdict` and `reason`, which the API can read.
   The API database role has `SELECT` on `rekap_hold` (migration 007) and on
   batch items, and no write on either.
9. **Existing patterns to reuse.** Deduplication: preview, plan with
   `Idempotency-Key`, confirm, worker job between runs, job read and the
   GUI's "Check what happened" replay with the same key. Settings: `ETag`
   and `If-Match`, 412 on a stale version. Recovery routes: bearer auth,
   `Cache-Control: no-store`, the access-log filter for `/v1/recovery`, and
   the rate-limited number reveal.

## 3. Manual correction design

### 3.1 Which items need a decision

An item is one quota journal event in state 0 ("needs receipt check") for a
configured operator. It is either a W2 deferral (an Unverified sale from a
run with deferrals on) or the active checkpoint left by a stopped run. Each
item carries the newest Rekap evidence available, in this order:

| Source | When it exists | What is shown |
| --- | --- | --- |
| P1 settlement record (read-only) | Automatic settlement or P3 held the event | Verdict (`unverified_hold`), reason code, table row, rule version, evidence time |
| Run's `rekap-shadow.json` | Shadow was on for that run | Shadow verdict and reason, from W3's allow-list only |
| None | Neither ran | "No Rekap check ran for this event" |

Two kinds of entries appear in the list without a correction action:

- **Pending delivery** (state 1). The outcome is known, so it needs
  **Deliver recorded outcomes** (parity G09), not a decision.
- **Audit holds**: a confirmed local sale or a definitive local no-sale that
  Rekap contradicted. The quota is already delivered, and reversing it stays
  out of scope (Manual correction Q9). They are shown for information.

### 3.2 The ordered path

The correction reuses P1's `Settlement` with an owner decision in place of
`decide`. A new module, `rekap_manual.py`, builds the command and an
adapter for each port. It does not change P1's table.

1. **Validate under the lease.** The worker opens the operator's journal
   with deferrals (as a run with `TASKBOT_QUOTA_DEFERRED_EVENTS=1` would) and
   holds the writer lease for the whole job. It refuses when the lease is
   held, when the operator has a queued or running run, or when the
   evidence fingerprint differs from the one the owner confirmed (3.5).
2. **Record the decision.** It writes a `SettlementCommand` to P1's store:
   - `verdict="not_sold"`, `reason="owner_no_sale"`, `row=0`;
   - `rule_version="owner/1"` and `local` from the checkpoint;
   - `evidence_time` = the time of confirmation, `shop_time=None`;
   - `run_id` = the application run UUID, or `None` for a CLI run;
   - `item_started_at` and the private `customer_number` from the checkpoint;
   - `effects` from what exists (step 3).

   A stored hold is replaced, as P1's replacement rule allows. A stored
   final decision refuses the job (`already_settled`).
3. **Correct report and batch (`publish`).** The effects are computed once
   and shown in the preview:
   - `report` only when exactly one report row matches; none or several
     leave it out (F625), and the preview says so;
   - `batch` only when the event maps to an application run;
   - `quota` always, which runs the journal step.

   The report correction for a stopped run uses P5's out-of-run writer
   `record_effect(folder, effect, original_status, original_label)`. The
   batch effect uses `run_execution.apply_settlement_effect`, which also
   creates or updates the `rekap_hold` row.
4. **Remove the journal event (resolve).** The journal adapter calls W2's
   `resolve_deferred(event_id, confirmed_at=None)` for a deferral, and
   `QuotaJournal.reconcile(event_id, confirmed_at=None)` for an active
   checkpoint. Neither changes quota or the customer row.
5. **Acknowledge and complete.** P5's `acknowledge_settlement_effect` makes
   the batch item `done` with outcome `no_sale`, and sets
   `rekap_hold.acknowledged_at`. Then `store.complete`.

Each step is the one P1's `Settlement.replay` already runs, so a crash
resumes from the last durable step (3.7).

**Needed from other packages** (Contract in the activity note):

- P1: add `owner_no_sale` to `REASON_CODES`; apply the host-offset check to
  `sold` only (F621); add a read-only store open.
- P5: take an injected gate instead of reading the switch (F623); let
  `RekapSettlementEffects` be built without an application run (its
  `run_id` is required today, though `publish` already skips a missing
  `batch` effect); label `owner_no_sale` as its own report reason (status
  `no_sale`, label `owner_no_sale`); add a summary rebuild for a stopped
  run, so `publication` leaves `pending`.

### 3.3 Switches and prerequisites

| Switch | Default | Read by | Effect when 0 |
| --- | --- | --- | --- |
| `TASKBOT_REKAP_MANUAL_CORRECTION` (new) | 0 | API, worker, CLI | Routes return 404, the worker never claims a correction job, the GUI hides the actions, the CLI keeps today's behavior |
| `TASKBOT_QUOTA_DEFERRED_EVENTS` (W2) | 0 | Worker | The worker refuses the job with `deferred_journal_required` (Manual correction Q5) |
| `TASKBOT_REKAP_SETTLEMENT` (P1) | 0 | Not required | The manual path passes its own gate to P1 and P5. Automatic settlement stays off (Manual correction Q6) |

The worker also checks that migration 007 and the correction migration are
installed, that P1's and P5's modules import, and that the event has a valid
`started_at` with an offset. A missing start time is never cleared as no
sale (existing rule `MISSING_START_GUIDANCE`).

With every switch off, nothing new is imported in a run path, no route is
reachable and the golden master stays byte-identical. The OpenAPI export
changes additively, as it did for W3 and P5.

### 3.4 API routes

All routes are under `/v1/recovery`, so they inherit bearer auth, the
access-log filter and `Cache-Control: no-store`. They exist only with the
switch on (404 otherwise). Responses carry codes and masked values only.

| Method and path | Purpose | Success | Errors |
| --- | --- | --- | --- |
| `GET /v1/recovery/corrections` | List items needing a decision. Filters `operator_id`, `overdue_only`, `limit` (1–100), `offset`. | 200 | 401, 404 |
| `GET /v1/recovery/events/{event_id}/correction-preview?decision=no_sale` | Show exactly what a correction will change. | 200 with `ETag` | 404, 409 (ambiguous ID) |
| `POST /v1/recovery/events/{event_id}/corrections` | Request the correction. Needs `Idempotency-Key` and `If-Match`. | 202 queued; 200 same key and body | 404, 409, 412, 422, 428 |
| `GET /v1/recovery/corrections/jobs/{job_id}` | Read the job. | 200 | 404 |
| `GET /v1/recovery/corrections/jobs?event_id=` | Recent jobs for one event, newest first, from the audit table. | 200 | 404 |
| `POST /v1/recovery/corrections/jobs/{job_id}/cancel` | Cancel while queued. | 200 | 404, 409 (already running or done) |

**List item** (`CorrectionCandidateOut`):

- `event_id`, `operator_id`, `state` (`needs_receipt_check`,
  `pending_delivery`, `audit_hold`), `journal_kind` (`deferred`,
  `checkpoint`);
- `attempt_started_at`, `attempt_finished_at`, `overdue` (H+1, from P5b's
  predicate), `last_four_digits`;
- `run`: `application_run_id` or null, `report_run_reference`, `status`,
  `stop_reason`;
- `rekap`: `source` (`settlement`, `shadow`, `none`), `verdict`, `reason`,
  `row`, `rule_version`, `checked_at`;
- `batch`: `batch_id`, `position`, `state`, `attempts`, or null;
- `hold`: `outcome`, `created_at`, or null;
- `report_row` (`found`, `missing`, `ambiguous`);
- `pending_job` (`job_id`, `state`) or null;
- `actions.no_sale`: `allowed` and a refusal code when not allowed.

Refusal codes: `start_time_missing`, `operator_busy`, `already_settled`,
`pending_delivery`, `too_recent`, `report_row_ambiguous`,
`run_ambiguous`, `correction_in_progress`, `journal_unavailable`.

**Preview** (`CorrectionPreviewOut`): the same evidence, plus:

- `changes`: one entry per target, with `before` and `after` codes:
  - `journal`: `needs_receipt_check` → `removed`;
  - `report`: `error`/`sale_unconfirmed` → `no_sale`/`owner_no_sale`, or
    `not_corrected` with the reason;
  - `batch_item`: for example `held` or `pending` (1 of 3 attempts) →
    `done`/`no_sale`;
  - `batch`: `open` → `finished` when this is its last open item;
  - `rekap_hold`: `unverified_hold` or `none` → `not_sold`, acknowledged;
  - `operator_block`: `blocked` → `free`, or `still_blocked` with the count
    of other open events;
- `unchanged`: `quota`, `customer_status`, `other_events`;
- `warnings`: for example `rekap_found_match` when P1 or the shadow found a
  matching row, `report_row_missing`, `no_rekap_check`;
- `required_checks`: `rekap_day_checked`, `full_number_searched`,
  `no_row_in_window`, plus `matching_row_explained` when
  `rekap_found_match` is set;
- `fingerprint`, which equals the `ETag`.

**Request body** (`CorrectionCreate`, strict, extra fields refused):
`decision` (`no_sale` only; `sale` is reserved for Manual correction Q3),
`checks` (each required check `true`), `source` (`gui`, `api` or `cli`).
There is no free-text field, so no customer data can enter the audit.

**Status rules:**

- 412 when `If-Match` differs from the current fingerprint. The body carries
  the fresh preview.
- 428 when `If-Match` is missing.
- 409 with a code when the action is not allowed, when another job is
  active for the event (`correction_in_progress`), or when the same key
  comes with a different body (`idempotency_key_reused`).
- 422 when a required check is missing or false.

**Lost reply.** Resending the same key and body is always safe: it returns
200 with the existing job. The GUI never makes a new key while the first
outcome is unknown. After a GUI restart, the list item's `pending_job`
shows the job, so no saved key is needed. A job that finished meanwhile is
no longer in the list; `GET /v1/recovery/corrections/jobs?event_id=` shows
its result.

### 3.5 Fingerprint and concurrency

`rekap_correction_fingerprint.fingerprint(snapshot)` is a SHA-256 over the
canonical JSON of the "before" state:

- journal state and kind;
- the P1 record's verdict, reason and state (not its evidence time, which
  P1 does not rewrite for an unchanged hold);
- the report row's status and label;
- the batch item's state and attempts;
- the hold's outcome and acknowledgement;
- the run's status, and whether another job is active.

It holds the event ID, not the customer number. The API computes it for the
preview and checks it at confirmation. The worker computes it again under
the lease before step 2 and refuses with `evidence_changed` when it
differs. One active job per event is enforced by a unique partial index.

### 3.6 Worker job seam and audit

**Job seam.** The correction is a `kind='rekap_correction'` job in the
parity plan's integrator step I1 (`taskbot_app.maintenance_job`: kind,
operator, scoped idempotency key, request hash, state, allow-listed result
code and counts, timestamps). The supervisor runs it between runs, the way
it runs deduplication jobs, and catches every exception so a correction can
never stop sales supervision. A held lease or a queued run leaves the job
queued with a `waiting_for_operator` note. After 30 minutes of waiting it is
refused with `operator_busy`, with nothing applied.

The change must not run in the API process. The API role cannot write
`rekap_hold` or batch items, and the journal lease belongs to the worker's
side.

Job states are `queued`, `running`, `succeeded`, `refused`, `failed` and
`cancelled`.

- Refusal codes: the list refusals plus `evidence_changed`, `switch_off`,
  `deferred_journal_required` and `prerequisites_missing`.
- Failure code: `apply_failed`. The event stays fenced, and the job shows
  how far P1's record got (`decided`, `published`, `resolved`).

At worker start, a `running` correction job goes back to `queued` and
resumes from its P1 record.

**Audit record.** Migration `00N-rekap-correction.sql` (the integrator
assigns the number) adds `taskbot_app.rekap_correction`, one row per job:

- `job_id`, `event_id`, `operator_id`, `application_run_id`,
  `report_run_reference`;
- `decision`, `reason_code`, `rule_version`;
- `preview_fingerprint`, `applied_fingerprint`;
- `checks` and acknowledged `warnings` (fixed codes);
- `source`;
- `requested_at`, `started_at`, `finished_at`;
- `result_code`, `settlement_state`, the applied `changes` as codes.

It holds no customer number, name or receipt. The API role may insert and
read; the writer role may update. P1's private store keeps the decision
itself. P5's `rekap-settlement.json` carries `owner_no_sale` in the run's
reports, and one log line records the event ID and result code.

### 3.7 Crash and replay cases

| Point of failure | Result after restart |
| --- | --- |
| Reply to the POST lost | Same key and body return the job. The list shows `pending_job`. |
| Worker stops before the P1 record | The job is queued again, revalidated from the start; nothing was written. |
| After the P1 record (`decided`), before `publish` | The journal row still fences the operator. The job resumes with `Settlement.replay`. No new decision. |
| After `publish`, before the resolver | Same: fenced, replay publishes again as a no-op and resolves. |
| After the resolver deleted the row, before `acknowledge` | The journal no longer fences, but the batch item stays `held` until acknowledged (P5), so the customer cannot be submitted. Replay checks `delivered()` is false and acknowledges. |
| After `acknowledge`, before `complete` | Replay acknowledges again (idempotent) and completes. |
| After `complete`, before the job row is updated | Recovery sees the complete record and marks the job `succeeded`. |
| Automatic settlement or P3 decides the event while the job waits | The lease serializes them. The worker sees a final record and refuses with `already_settled`, or sees a new hold and refuses with `evidence_changed`. |
| CLI `recover_quota no-sale` cleared the row after the decision | P1's `_resolve` finds no checkpoint and no delivery, which matches not-sold, and completes. |
| The in-run hook or P3 finds the manual record pending | They must replay only records of their own run (P3 already does, F586). The manual handler replays records with `rule_version` `owner/…`, with the stopped run's report writer. |
| Two GUI windows confirm the same event | The second gets 409 `correction_in_progress`, or 412 once the first succeeded. |

### 3.8 How it fits with the other work

- **`rekap_hold` acknowledge.** The correction uses P5's acknowledge, so a
  corrected hold becomes `not_sold` with `acknowledged_at`. Whether that
  customer may be added to a new batch is Manual correction Q1 (F622).
- **H+1 overdue list (P5b).** The overdue list in the run status counts open
  holds older than one day. The correction list uses the same predicate for
  its `overdue` flag and `overdue_only` filter. Contract for P5b: each
  overdue entry carries `event_id` (or `run_id` and the last four digits when
  the event is not yet named), so the GUI can open the correction review
  from the run status. A corrected hold leaves the overdue list because its
  outcome is no longer `unverified_hold`.
- **Parity P5 (G09–G11).** G09 (drain) is unchanged. G11 (no-sale) must use
  this design instead of `dismiss_no_sale`: its planned route
  `POST /v1/recovery/events/{event_id}/no-sale` is replaced by the
  corrections route. G10 (confirmed sale) has the same report and batch gap
  (Manual correction Q3).
- **P3 reconcile command.** It decides from fresh Rekap evidence and leaves
  holds when evidence is missing. The manual correction is the owner's
  decision on what P3 or the in-run hook left held.
- **CLI.** With the switch on, `recover_quota no-sale` calls the same engine
  directly under the same lease (Manual correction Q7). With it off, the CLI
  is byte-identical.

## 4. GUI screens and confirmation flow

Follows `PRODUCT.md`: the API decides and the GUI shows its answer; every
write has a review and a second confirmation; private data stays masked;
data clears on Lock. Labels are English today. The Indonesian column is a
suggestion for the owner to correct when the language setting is built.

1. **Recovery → Needs your decision.** A section above the existing
   inventory. Each row shows the operator, attempt date and time in WIB,
   the last four digits, the Rekap result in plain words, and an
   **Older than 1 day** badge when `overdue`. Filters: operator, overdue
   only. Each row has **Review**. A row with a `pending_job` shows its state
   instead.
2. **Review.** The existing evidence card plus three panels:
   - **What TaskBot knows**: run and its status, report row, batch item,
     hold;
   - **What Rekap showed**: source, result and reason in words, checked at;
   - **Check in Rekap Penjualan**: the checklist from the guide, with the
     operator, the WIB date or dates and the attempt window to the second.

   **Show number** is the existing rate-limited reveal. Actions:
   **Record no sale** (enabled only when `actions.no_sale.allowed`) and
   **Leave open**. A refusal code is shown as a sentence. For example,
   `too_recent` reads "Wait until 60 minutes after the attempt, then check
   Rekap again."
3. **Review changes.** The preview's `changes` as a "Will change" list and
   `unchanged` as a "Will not change" list. Warnings are shown first, in
   bold. One checkbox per required check. **Continue** is disabled until all
   are ticked. **Cancel** sends nothing.
4. **Second confirmation.** A modal: "Record no sale for customer ****1234
   (operator X, attempt at HH:MM:SS WIB)? TaskBot will correct the report
   and batch and remove the open event. This cannot be undone from
   TaskBot." Buttons **Record no sale** and **Go back**. Focus starts on
   **Go back**.
5. **Progress.** The GUI sends the request with a new key held in memory.
   It then polls the job: "Waiting for the worker", "Applying", "Done",
   "Refused", with the reason in words. On a timeout or dropped connection it shows "Not
   sure the request arrived" and offers **Check what happened**, which
   resends the same key and body. A 412 shows "The evidence changed since
   your review" and returns to step 3 with the new preview.
6. **Result.** "No sale recorded. Report and batch corrected." With links to
   the run and the batch, and "Operator X can run again" or "Operator X
   still has N open events."

| Key | English | Indonesian (suggestion) |
| --- | --- | --- |
| section | Needs your decision | Perlu keputusan Anda |
| badge | Older than 1 day | Lebih dari 1 hari |
| action | Record no sale | Catat tidak ada penjualan |
| action | Leave open | Biarkan terbuka |
| step | Review changes | Tinjau perubahan |
| retry | Check what happened | Periksa apa yang terjadi |

Accessibility: every control has an AccessKit name, the modal traps focus,
and the badge has a text equivalent.

**GUI tests (fixture).** List with mixed states and filters. Hidden actions
when the switch is off (404). Review dismissal sends nothing. **Continue**
is disabled until every check is ticked. Warnings appear before the checks.
The second confirmation defaults to **Go back**. A 412 returns to the
review with the new preview. A timeout resends with the same key, never a
new one. Lock clears the preview, the key and any revealed number.

## 5. Owner guide draft

To be published as `docs/guides/how-to-correct-an-unverified-sale.md` and
linked from the GUI and API guides. Plain text for the owner:

> ### How to review and correct an unverified sale
>
> An **unverified sale** is a customer where TaskBot pressed the sale button
> but could not see the result. TaskBot never guesses. It keeps the
> customer's quota unchanged and blocks that operator until someone
> decides. Use this page when TaskBot's automatic Rekap check could not
> decide, or when the run had no Rekap check at all.
>
> You need: the TaskBot GUI, and the shop's web app logged in as the
> **same operator** the item shows.
>
> 1. **Open the list.** In TaskBot, open **Recovery**. The **Needs your
>    decision** section lists every unverified sale. Items marked **Older
>    than 1 day** come first: their customers' quota is unknown and the next
>    day's runs depend on it.
> 2. **Open one item.** Choose **Review**. Note the **operator**, the
>    **date** and the **attempt window** (start and finish, to the second,
>    in WIB). Read **What Rekap showed**. "Found a matching sale" means
>    TaskBot already saw a likely sale: do not record no sale unless you
>    know that row belongs to a different attempt.
> 3. **Wait if it is recent.** If the attempt finished less than 60 minutes
>    ago, TaskBot will not let you record no sale yet. The shop's report can
>    show a sale late. Come back later.
> 4. **Get the full number.** Choose **Show number**. It hides itself
>    after ten seconds. Do not copy it into messages or notes.
> 5. **Check Rekap Penjualan.** In the shop's web app, logged in as that
>    operator:
>    1. Open **Rekap Penjualan** and set the date to the attempt date. If
>       the attempt was close to midnight, also check the next day.
>    2. Search the **full customer number**.
>    3. Look for a sale whose time is **between the attempt start and a few
>       minutes after the attempt finish**, for this customer, with
>       **quantity 1**.
>    4. If you find one, the sale happened. **Do not record no sale.** Leave
>       the item open and ask for help, or record the sale with the receipt
>       time if that action is available.
>    5. If you find a sale for this customer at another time, check that it
>       is not this attempt: compare the time with the window. A sale
>       outside the window is not proof either way for this attempt.
>    6. If there is **no sale** for this customer on that day, or only sales
>       clearly outside the window, continue.
> 6. **Decide.** Back in TaskBot choose **Record no sale**, or **Leave open**
>    if anything is unclear. Leaving it open is always safe. The operator
>    stays blocked, but no customer is sold twice.
> 7. **Review the changes.** TaskBot lists what will change: the open event
>    is removed, the run's report shows **no sale (owner decision)**, the
>    batch item is closed as **no sale**, and the operator may run again.
>    It lists what will not change: the customer's quota and status. Tick
>    each box only if you really did that check.
> 8. **Confirm twice.** Choose **Continue**, read the summary, then choose
>    **Record no sale**.
> 9. **Wait for the result.** The worker applies the change between runs,
>    usually within a minute. If a run is still going for that operator, it
>    waits. If TaskBot shows **Not sure the request arrived**, choose **Check
>    what happened**. Never start the same correction again from the start.
> 10. **If it is refused.** "The evidence changed" means something happened
>     to this item since you reviewed it, for example an automatic check
>     settled it. Review again. "Operator busy" means a run used that
>     operator for too long. Try again after the run.
> 11. **Afterwards.** The item leaves the list. The customer is not retried
>     automatically. To try that customer again, follow the answer to
>     Manual correction Q1.

## 6. Tests first and mutations

All tests use synthetic records, the loopback dummy shop where a shop is
involved, `PYTHON_DOTENV_DISABLED=1`, scratch `LOCALAPPDATA` and
`--basetemp`. PostgreSQL contracts run only in a granted cluster slot.

| Package | First failing cases | Mutations that must fail |
| --- | --- | --- |
| MC1 engine | Owner no-sale on a deferral: P1 record, report corrected, item `done`/`no_sale`, hold acknowledged, journal row gone, quota and customer row unchanged (PostgreSQL contract). Same on an active checkpoint of a stopped run. CLI run: no `batch` effect. Missing report row: no `report` effect. Stored hold replaced; stored final refused. Missing `started_at` refused. Non-WIB host: no-sale completes (after the P1 change). Each crash row of 3.7 with a fake that raises at that step, then replay. Fingerprint mismatch refused before any write. Switch off: nothing imported or claimed. | Call the resolver before `publish`. Skip the fingerprint check. Accept a missing start time. Write the customer number into the job or audit. Use `dismiss_no_sale`. Add `batch` for a CLI run. Mark the job succeeded before `complete`. |
| MC2 review | List from journals with both kinds, P1 records, shadow files and holds. Evidence source order. `overdue` from P5b's predicate. Each refusal code. Fingerprint changes for each listed field and not for the evidence time alone. Read-only: no file created (store missing, journal missing). | Read P1's store read-write. Drop a field from the fingerprint. Show a shadow reason outside W3's allow-list. Return a full number. |
| MC3 API | 404 with the switch off and an unchanged response for every existing route. 428 without `If-Match`, 412 on a stale one with the fresh preview, 422 on a missing check, 409 for each conflict code, 202 then 200 on the same key and body, 409 on the same key and a new body, 409 for a second key while one job is active. Cancel only while queued. `no-store` on every response. No customer number or path in any response or log. API role denied write on holds and batch items. | Accept a replay with a different body. Skip `If-Match`. Allow two active jobs for one event. Return 200 on a stale fingerprint. |
| MC4 GUI | Listed in section 4. | Enable **Continue** before all checks. Make a new key on timeout. Default focus on the confirm button. |
| MC5 CLI | With the switch on, `no-sale` corrects report and batch and keeps exit codes 3–7. With it off, stdout, stderr and exit codes are byte-identical to today (existing recovery contract tests unchanged). | Use the new path with the switch off. Skip the lease. |
| Joint | After integration with P1, P3, P5 and W2: dummy-shop run with one Unverified sale, settlement held, owner no-sale through the API, then a new run for the same operator. Exactly one shop submit for that customer, and the batch is finished. All-off golden master. | Release the item before acknowledge. Let the in-run hook replay a manual record. |

## 7. Read-only logging levels

**What is shown.** Level names only:

- run logs, console: `LOG_LEVEL`, default `INFO`;
- run logs, files: `LOG_FILE_LEVEL`, default `DEBUG` (the application log,
  its JSON copy and the database event log);
- API server: fixed `INFO` (`api_server.py` passes `log_level="info"`);
- launcher output: fixed `INFO` (`taskbot_serve.py`).

Rotation, retention, compression, file names and paths are storage settings
and stay local (Parity Q10c).

**Route.** `GET /v1/diagnostics/logging`, bearer auth, `Cache-Control:
no-store`, behind `TASKBOT_API_DIAGNOSTICS` (default 0, 404 when off). It is
not on the unauthenticated `/v1/health`.

```json
{
  "source": "api_process_configuration",
  "run_logs": {
    "console": {"level": "INFO", "origin": "default"},
    "files": {"level": "DEBUG", "origin": "configured"}
  },
  "api_server": {"level": "INFO", "origin": "fixed"},
  "launcher_output": {"level": "INFO", "origin": "fixed"}
}
```

`level` is one of `TRACE`, `DEBUG`, `INFO`, `SUCCESS`, `WARNING`, `ERROR`
and `CRITICAL`, or null. `origin` is `default`, `configured`, `fixed` or
`unrecognized`. An unrecognized value is never echoed: `level` is null and
the GUI says "Not a valid level. The next run will fail to start its logs.
Fix it in the configuration on this PC." Loguru refuses such a value when a
run configures its logs (activity note, logging check).

**Resolver.** New `src/shared/logging_levels.py`,
`effective_run_levels(environ)`. It mirrors `configure_logging` (value
upper-cased, defaults `INFO` and `DEBUG`) applied to the environment that
`bootstrap_environment` passes to the run child. The API passes the mapping
it loaded at start (`load_environment` in `api_server.py`). When the backend
is started by `taskbot_serve.py`, the API and worker read the same
configuration, which `source` names. A worker started separately with
another environment is not reflected (Logging Q1).

**GUI.** In **Settings**, a read-only **Diagnostics** card: "Run log level
(console): INFO, default", "Run log level (files): DEBUG, set in the
configuration", "API server: INFO, fixed". Below it: "To change a level, edit
the configuration on this PC and restart the backend." No path is shown.
The card is hidden when the route returns 404.

**Tests first.**

- A table of environments (unset, blank, lower case, each valid name,
  `VERBOSE`, `10`) gives the same levels as `configure_logging`. It runs
  `configure_logging` in a scratch folder and reads the `logging.configured`
  record for valid names, and expects `ValueError` for invalid ones.
- The route returns 404 with the switch off and 401 without a token.
- The response holds no value outside the allow-list, even when the
  environment has a secret or a path in `LOG_LEVEL`.
- The route reads the mapping passed at start, not `os.environ`.
- GUI fixture: default, configured, unrecognized and hidden.

**Mutations.** Echo the raw value. Read `LOG_ROTATION`. Skip the switch
check. Read `os.environ` instead of the passed mapping. Put the route on
`/v1/health`.

This replaces the G07 part of parity P4 (the optional `diagnostics` object).

## 8. Packages, ownership and order

| Package | Owns (all new unless noted) | Shared files, done by | Can start | Waits for |
| --- | --- | --- | --- | --- |
| MC1 Correction engine and job handler | `src/business_workflow/operator_run/rekap_manual.py`, `src/controllers/rekap_correction_jobs.py`, `tests/unit/test_rekap_manual.py`, `tests/unit/test_rekap_correction_jobs.py`, `tests/contract/test_rekap_correction_postgres.py` | `api_worker.py` dispatch (I1 integrator) | Now, against fakes of P1, P5 and W2 contracts | P1, P5 merged; I1; P1 and P5 follow-ups in 3.2 |
| MC2 Review read model | `src/controllers/rekap_correction_review.py`, `src/shared/rekap_correction_fingerprint.py`, `src/database/quota_delivery/settlement_reader.py`, `tests/unit/test_rekap_correction_review.py` | `recovery_reader.py` gains the `deferred` flag (integrator, after W2/P3 settle) | Now | P1 store schema at merge; P5b predicate |
| MC3 API contract and migration | `src/api/http/recovery_correction_routes.py`, `src/api/http/correction_models.py`, `db_query/migrations/00N-rekap-correction.sql` and undo, `tests/contract/test_api_rekap_correction.py` | Router registration in `app.py`, `openapi.json`, `gui/contract-projection.txt`, `.env.example`, strict list (integrator) | Now, route tests against fakes | I1 job table; MC2; P5's wave ends (it owns `models.py` and `routes.py` now) |
| MC4 GUI | `gui/src/correction.rs`, `correction_view.rs`, `correction_transport.rs`, `correction_tests.rs`, `gui/src/controller/correction.rs`, `gui/src/fixture/correction.rs` | One hook in `gui/src/recovery_view.rs` (shared with parity P5), `wire.rs`, `lib.rs`, navigation (integrator) | Now, fixture-driven | MC3 contract for the live wire |
| MC5 CLI path | Edit `src/database/quota_delivery/recover_quota.py` (`no-sale` only) and new `tests/unit/test_recover_quota_correction.py` | None | After P3 merges | MC1, P3 merged, Manual correction Q7 |
| MC6 Owner guide | `docs/guides/how-to-correct-an-unverified-sale.md` | Links from `gui-user-guide.md` and `operator-api-guide.md` (integrator) | Now, from section 5 | MC4 final labels |
| LG1 Logging levels | `src/shared/logging_levels.py`, `src/api/http/diagnostics_routes.py`, `tests/unit/test_logging_levels.py`, `tests/contract/test_api_diagnostics.py`, `gui/src/diagnostics.rs`, `diagnostics_view.rs`, `diagnostics_tests.rs`, `gui/src/fixture/diagnostics.rs` | `app.py` (router and the start mapping), `openapi.json`, projection, `.env.example` (`TASKBOT_API_DIAGNOSTICS=0`), GUI navigation (integrator) | Now | Nothing from Phase 2 |

**Follow-ups in other packages** (contract requests, after their merges):

- P1: the `owner_no_sale` reason, the host check only for `sold`, a
  read-only store open.
- P5: an injected gate, an adapter without an application run, the
  `owner_no_sale` label, a summary rebuild for a stopped run, and the
  intake rule from Manual correction Q1.
- P5b: an `event_id` on each overdue entry and an exported predicate.
- Parity P5: G11 replaced by MC3's route; G10 per Manual correction Q3.
- In-run hook owner: replay only records of the current run.

**Order.**

1. **Now, in parallel:** MC1, MC2 and MC3 against fakes, MC4 on the fixture,
   MC6 drafting, and LG1 complete.
2. **After the Monday 2026-12-08 pilot and the Phase 2 merges** (P1, P3, P4,
   P5, and I1): the P1 and P5 follow-ups, then MC1 and MC2 bound to the
   real modules, MC3's migration and wiring, MC5, and the joint test.
   These wait because the P1 store schema, P5's adapter and the job table
   are not on `forge` yet.
3. **Owner gate:** a supervised dummy-shop rehearsal, then the owner turns
   on `TASKBOT_REKAP_MANUAL_CORRECTION`.

Rollback (history, replaced by RB12): turn the switch off. Queued jobs stay
readable and can be cancelled. A job stopped mid-way stays fenced, and the CLI or a
later worker with the switch on finishes it from the P1 record.

## 9. Owner questions

Proposed IDs for the coordinator to register.

**Manual correction Q1 · May a customer with a no-sale decision be added to
a new batch?** After a no-sale (manual or automatic) the Rekap hold stays
and blocks that customer from every later batch, with no way to release it
(F622).
**S:** Yes, but only when the owner adds the customer to a new batch. A
hold whose decision is final `not_sold` and acknowledged no longer blocks
intake. An open hold or a sold hold still blocks. The old batch item is
never retried automatically.

**Manual correction Q2 · For a run without settlement, close the batch
item or retry it?** Today an Unverified customer's batch item goes back to
`pending` and is retried after the event is cleared (F620).
**S:** Close it as `no_sale`, the same as with settlement. The owner adds
the customer to a new batch on purpose (Q1).

**Manual correction Q3 · Should a manual confirmed sale also correct
reports and batches?** `recover_quota confirmed` and parity G10 have the
same gap: the report keeps `sale_unconfirmed` and a held item is never
released.
**S:** Yes, through the same path with `decision: "sale"` and a receipt
time inside the attempt window. Build it after the no-sale.

**Manual correction Q4 · How long after an attempt may a no-sale be
recorded?** The shop's report can show a sale late, and the lag is not yet
measured.
**S:** Refuse until 60 minutes after the attempt finished (or started, if
the finish is unknown). Revisit with the pilot's lag numbers.

**Manual correction Q5 · May the correction require the deferred journal
format?** P1's decision store exists only for a journal opened with
deferrals, which upgrades an older journal one way, the same as starting a
run with `TASKBOT_QUOTA_DEFERRED_EVENTS=1`.
**S:** Yes. With that switch off, the correction refuses and the old CLI
`no-sale` remains available, with its known gap.

**Manual correction Q6 · Its own switch?**
**S:** Yes, `TASKBOT_REKAP_MANUAL_CORRECTION`, so the owner can use the
manual fallback without turning on automatic settlement.

**Manual correction Q7 · Should the CLI `no-sale` use the corrected path?**
**S:** Yes, when the manual-correction switch is on. With it off, the CLI
stays exactly as it is.

**Manual correction Q8 · How long is the correction audit kept?** It holds
event IDs, run IDs and fixed codes, no customer data.
**S:** Keep it indefinitely. It is a few rows per day.

**Manual correction Q9 · Audit holds: show only?** These are confirmed or
definitive local outcomes that Rekap contradicted. The quota may already
be delivered.
**S:** Show them in the list for information, without an action. Reversing
a delivered quota stays out of scope until the owner asks for it.

**Logging Q1 · Which configuration does the logging view show?**
**S:** The configuration the API process read at start, which is the same
as the worker's when both are started by `taskbot_serve.py` or the GUI's
Backend panel. Label it as such. Per-run applied levels can follow later.

## 10. Risks and UNVERIFIED items

- **UNVERIFIED:** the joined behavior of P1, P5 and W2 on `forge`. Every
  claim about them is from branch reading. Recheck the cited symbols after
  the merges, especially P1's store schema and P5's adapter signature.
- **UNVERIFIED:** how the shop shows a late sale. The 60-minute minimum and
  the guide's "a few minutes after the attempt finish" wait for the pilot's
  lag measurements.
- **RISK:** the owner can still record a wrong no-sale. The guide, the
  required checks and the `rekap_found_match` warning reduce this, but the
  decision is the owner's by design. A wrong no-sale leaves the quota
  unchanged for a customer who bought, so it under-counts and never sells
  twice.
- **RISK:** until Manual correction Q1 is answered, every corrected
  customer stays blocked from new batches when settlement is on.
- **RISK:** the GUI's `recovery_view.rs` is shared with parity P5. The hook
  must be serialized through the integrator.
- **PARTIAL:** the Indonesian labels are suggestions, not reviewed.
