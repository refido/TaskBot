# Design D3 · Manual no-sale correction and read-only logging levels

Task D3 (Agent D, advisor). Branch `refido/design-d3-correction`, based on
local `forge` at `b650e48`. Design only: no production code and no tests
were written. The plan is
[`2026-12-06-plan-manual-correction-and-logging.md`](../plans/2026-12-06-plan-manual-correction-and-logging.md).
This note holds the evidence behind it and findings F620–F625.

## Progress

- Done: read `AGENTS.md`, Operator API Q16–Q26, Parity Q9–Q10, DEC-061 to
  DEC-063, the settlement plan, the parity plan (P4, P5, step I1),
  `PRODUCT.md`, the recovery CLI, routes, controller, reader, GUI recovery
  view and guides.
- Done: read the Phase 2 branches with `git show` only (revisions below).
- Done: plan written, findings F620–F625 recorded and indexed.
- If you continue: the plan's section 8 lists the packages. The owner
  questions are in its section 9 and still need registering by the
  coordinator.

## Sources read

| Branch | Tip | What was used |
| --- | --- | --- |
| `forge` | `b650e48` | `recover_quota.py`, `quota_journal.py`, `recovery_reader.py`, `recovery_review.py`, `recovery_routes.py`, `routes.py` (deduplication, settings `If-Match`), `batch_store.py`, `transaction_report_coordinator.py`, `api_worker.py`, `api_server.py`, `taskbot_serve.py`, `logging_utils.py`, `environment.py`, `gui/src/recovery_view.rs`, guides |
| `refido/rekap-p2-settlement` (P1) | `80a1043` | `rekap_settlement.py`, `rekap_settlement_store.py`, the activity note's Contract section |
| `refido/rekap-p2-reporting` (P5) | `2d3361a` | `rekap_settlement_effects.py`, migration 007, `batch_store.py`, `transaction_report_coordinator.py`, the activity note |
| `refido/rekap-p2-reconcile` (P3) | `d5cfbb7` | the `recover_quota.py` diff and the activity note (command, contract, registration request) |
| `refido/rekap-p2-day` (P4) | `081a0f6` | file list and contract names only; the correction does not use P4 |
| `refido/rekap-p5b-holds` | `2d3361a` | same commit as P5: no P5b work yet, so the overdue contract is proposed, not read |

Commands used (read-only):

```sh
git diff --stat b650e48...refido/rekap-p2-settlement
git show refido/rekap-p2-settlement:src/business_workflow/operator_run/rekap_settlement.py
git show refido/rekap-p2-reporting:src/controllers/rekap_settlement_effects.py
git show refido/rekap-p2-reporting:db_query/migrations/007-rekap-settlement.sql
git diff b650e48...refido/rekap-p2-reconcile -- src/database/quota_delivery/recover_quota.py
```

## F620 — VERIFIED — Without settlement, a manual no-sale lets the customer be retried

Code path on `forge` `b650e48`, read, not run:

1. An unconfirmed sale gets report status `error` with label
   `sale_unconfirmed` (`src/reporting/transaction_report_coordinator.py`,
   lines 312–315).
2. `api_worker.py` passes `{nik: row.status}` to `finish_run`, and
   `record_run_results` returns an item to `pending` when its outcome is in
   `TECHNICAL_OUTCOMES` and `attempts < max_attempts`
   (`src/database/app_store/batch_store.py`, lines 31 and 401).
   `max_attempts` defaults to 3 (`db_query/migrations/004-taskbot-app.sql`,
   line 29).
3. The open journal event blocks the operator. `dismiss_no_sale` deletes it
   (`recover_quota.py`, line 429) and changes nothing else.

So after a manual no-sale, the next run for that operator submits the same
customer again. The settlement plan's rule ("an originally Unverified
customer is never requeued automatically") holds only on P5's enabled path.
Not reproduced on the dummy shop. Plan: Manual correction Q2.

## F621 — VERIFIED — P1 holds a not-sold verdict on a non-WIB host

On P1 `80a1043`, `Settlement._resolve` raises
`SettlementHeld("host_offset_not_wib")` for every final verdict
(`rekap_settlement.py`, line 886). `plan` skips the host check only for a
local no-sale (line 749). A not-sold verdict calls W2's resolver with
`confirmed_at=None`, which writes no quota, so the month the quota writer
computes (F576) does not matter for it. An owner no-sale on a host outside
UTC+07:00 would stop fenced for no reason. Plan: P1 follow-up in section
3.2, checking the host only for `sold`.

## F622 — VERIFIED — A Rekap hold blocks the customer from every later batch, with no release

On P5 `2d3361a`, `held_customer_numbers` returns every number with any
`rekap_hold` row, whatever its outcome (`batch_store.py`, line 564). The
module docstring says the hold "keeps the customer out of every later
batch … also after a no-sale settlement". Migration 007 has no release or
delete path for a hold. A customer whose Unverified sale is later settled
or corrected as not sold can never be sold again through a batch while
settlement is on. Plan: Manual correction Q1.

## F623 — VERIFIED — The settlement gates are tied to automatic settlement

On P5 `2d3361a`, `RekapSettlementEffects.publish` and `acknowledge` call
`settlement_enabled()` (`rekap_settlement_effects.py`, lines 93 and 130),
which reads `TASKBOT_REKAP_SETTLEMENT`. So do
`TransactionReporter.apply_settlement` and the summary projection
(`rekap_settlement_projection.py`, `SWITCH`). P1's `Settlement` takes an
injected `enabled` callable, P5's adapter does not. A manual correction
would need automatic settlement switched on to run or to be visible. Plan:
P5 follow-up (an injected gate) and the new switch
`TASKBOT_REKAP_MANUAL_CORRECTION` (Manual correction Q6).

## F624 — VERIFIED — The API cannot yet read all the evidence the owner needs

- `recovery_reader._read` selects `id, ready, source, payload` and not W2's
  `deferred` column (`recovery_reader.py`, line 185). A deferred Unverified
  sale and an active checkpoint look the same to the API.
- P1's `SettlementStore` opens only from a journal opened with deferrals
  and creates `settlement.sqlite3`. P3's registration request already asks
  for a read-only open.
- What the API can read: the run's `rekap-shadow.json` keeps a per-attempt
  `event_id`, `verdict` and `reason` (`rekap_shadow.py`, line 96), and
  migration 007 grants the API role `SELECT` on `rekap_hold`.

Plan: MC2 owns a read-only settlement reader and the reader's `deferred`
flag is an integrator change.

## F625 — VERIFIED — An event without a report row cannot be settled with a report effect

On P5 `2d3361a`, `TransactionReporter.apply_settlement` raises
`LookupError("The settled event has no unique report row")` unless exactly
one row has the event's start time (`transaction_report_coordinator.py`,
line 1067). P1's `plan` always includes `report` in the effects of an
attempted sale. An event whose row was never written, for example after a
force-kill between the journal checkpoint and the outcome, would fail
`publish` on every replay and stay `decided`. P5's adapter also requires an
application `run_id` in its constructor (`rekap_settlement_effects.py`,
line 85), so an event from a CLI run has no adapter. Plan: the manual path
computes its effects from what exists and shows them in the preview.

## Logging check

Loguru refuses an unknown level name when a sink is added, which is what
`configure_logging` does with `LOG_LEVEL` and `LOG_FILE_LEVEL`
(`logging_utils.py`, lines 162–163). Command, run in this worktree:

```sh
PYTHON_DOTENV_DISABLED=1 uv run --locked python -c "<add a stderr sink at each level, print ok or the exception name>"
```

Observed:

```text
INFO ok
DEBUG ok
10 ValueError
VERBOSE ValueError
WARNING ok
SUCCESS ok
TRACE ok
```

So the logging view must say "unrecognized" for such a value and must not
echo it. The API server's level is fixed at `info` (`api_server.py`, lines
72 and 76) and the launcher's output log at `INFO` (`taskbot_serve.py`, line
68). The worker forwards `LOG_*` to the run child only when non-empty
(`api_worker.py`, `bootstrap_environment`).

## Operator API Q22 resolution

Q22 was open when P1, P3 and P5 were built, and each of them built nothing
that depends on it. The owner answered on 2026-12-06 (DEC-062, DEC-063). The
plan applies the answer without changing their behavior for automatic
settlement: the manual path is a new caller of P1's `Settlement` and P5's
effects. The follow-ups in the Contract section are small and keep their
tests.

## Contract

What the correction packages need from others. Each package tests against a
fake of these until the coordinator joins them.

- **P1** (`rekap_settlement.py`, `rekap_settlement_store.py`):
  - `REASON_CODES` gains `owner_no_sale`, and P5's copy follows.
  - `Settlement._resolve` checks the host offset only when the verdict is
    `sold` (F621).
  - A read-only store open, for example
    `SettlementStore.read_only(folder) -> SettlementReader | None`, that
    returns `None` when the file is missing and never creates it.
  - `SettlementStore.record(command)` and `Settlement.replay(event_id)` are
    used as they are. A command with `row=0` and
    `rule_version="owner/1"` must pass `validate`.
- **P5**:
  - `RekapSettlementEffects(..., enabled=..., run_id=None)`: an injected
    gate and an optional application run. `publish` already skips a missing
    `batch` effect.
  - `effective_outcome` maps `not_sold` with reason `owner_no_sale` to
    status `no_sale`, label `owner_no_sale`.
  - A summary rebuild for a stopped run after `record_effect`.
  - The intake rule from Manual correction Q1.
- **P5b**: `overdue(created_at: datetime, now: datetime) -> bool`, exported,
  and an `event_id` on each overdue entry.
- **W2/P3 `recover_quota.py`**: unchanged except MC5's `no-sale` branch,
  after P3 merges.
- **Integrator step I1**: `taskbot_app.maintenance_job` with kind
  `rekap_correction`, the claim-and-run hook and a handler registry.
- **In-run hook owner**: `replay_pending` replays only records whose
  `run_id` is the current run.

## Registration request

For the build packages, not for this design branch:

- `.env.example`: `TASKBOT_REKAP_MANUAL_CORRECTION=0` and
  `TASKBOT_API_DIAGNOSTICS=0`.
- Strict mypy list: each new module in the plan's section 8 once it passes.
- The migration number for `rekap-correction`, after 007.
- `app.py`: the two new routers and the start mapping for the diagnostics
  route.

## Verification

- `npm exec --offline -- markdownlint-cli2
  docs/plans/2026-12-06-plan-manual-correction-and-logging.md
  docs/activities/2026-12-06-design-manual-correction.md
  docs/plans/2026-11-23-findings.md` gave "Summary: 0 issues in 0 files"
  (one MD033 issue, a `<reason>` placeholder, was fixed first).
- No tests, Ruff, mypy or full suite: this task changed documentation only,
  and no Python, Rust or SQL file. The default-suite comparison with a
  `forge` baseline was therefore not run.

## Limitations

- Every Phase 2 claim is from branch reading at the revisions above and is
  UNVERIFIED on `forge` until the merges.
- The 60-minute minimum in Manual correction Q4 is a proposal, not a
  measured lag.
- The Indonesian labels in the plan are unreviewed suggestions.
