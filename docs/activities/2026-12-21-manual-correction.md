# Manual correction of an unverified sale (W16), 2026-12-21

Task `task_dda30cb5712b` on branch `feature/manual-correction` from local `forge`
`58ed15e`. Plan: [manual correction MC1–MC6](../plans/2026-12-06-plan-manual-correction-and-logging.md),
approved by DEC-064. Open-work register: [W16](2026-12-21-plan-handoff-recap.md#agent-implementation),
issue #24. Owner guide: [how to correct an unverified sale](../guides/how-to-correct-an-unverified-sale.md).

## Revision 2 after review

Agent A's review of `427507b` returned REVISE with two safety blockers. Both are fixed
in the commit after it, with tests that failed on `427507b` first:

- **Evidence missing from the fingerprint (F793).** A shadow match that appeared after
  the owner's review left the fingerprint unchanged, although it adds a warning and a
  required check. The worker would then apply a no-sale the owner never re-checked.
- **Undo turned corrections into plain no-sales (F794).** The undo of 009 dropped the
  audit but left a queued correction job, which the worker then ran as a legacy no-sale,
  even with the switch off.

The plan gained RB11 (fingerprint), RB12 (rollback, replacing section 8's paragraph,
which contradicted RB4) and RB13 (mixed switches). The coordinator also asked on
2026-12-21 that W16 changes and evidence carry no target application name, no real
site address and no new sensitive value. [Gates](#gates) records the scan.

## Scope

- **Re-baseline first.** MC1–MC6 were designed on 2026-12-06 against branches that
  later changed. The plan now has a re-baseline list, RB1–RB10, checked against
  `58ed15e`, the recovery actions of `63602c2`, DEC-064 and DEC-082/083. Where the
  original sections differ, RB1–RB10 win. The correction adds only the report and batch
  part. The quota decision, the hold update and the batch return of `63602c2` are
  reused unchanged.
- **One switch.** `TASKBOT_REKAP_MANUAL_CORRECTION` is `0` by default and accepts only
  `1` or `0`. It needs `TASKBOT_API_RECOVERY_ACTIONS=1`, otherwise the API refuses to
  start and names that switch. With it off, every existing route, the OpenAPI document,
  the GUI and the `recover_quota` CLI behave as on `58ed15e`.
- **Not changed.** The owner's installation, `.env` files, activation and the real shop.
  No dependency, lockfile or quality-policy change. No push or GitHub write.

## What was built

| Package | Entry point | Main files |
| --- | --- | --- |
| MC1 engine | Worker `process_next_recovery`, under the journal lease | `src/database/quota_delivery/manual_correction.py`, `src/shared/rekap_report_correction.py`, `src/controllers/recovery_actions.py` |
| MC2 review | Read model and fingerprint | `src/controllers/rekap_correction.py` |
| MC3 API and migration | Six routes under `/v1/recovery/corrections` and `/v1/recovery/events/{id}/correction-preview` | `src/api/http/recovery_correction_routes.py`, `db_query/migrations/009-recovery-correction.sql` and its undo |
| MC4 GUI | **Recovery** page, **Needs your decision** | `gui/src/features/recovery/correction_view.rs`, `mod.rs`, `transport.rs`, `gui/src/fixture/correction.rs` |
| MC5 CLI | `recover_quota no-sale` and `confirmed` with the switch on | `src/database/quota_delivery/recover_quota.py` |
| MC6 guide | Owner steps, API and CLI | `docs/guides/how-to-correct-an-unverified-sale.md`, links from the GUI and operator API guides |

- **Order of a correction.** The worker re-reads the evidence under the lease and
  compares it with the fingerprint the owner confirmed. It then records the quota
  decision through `63602c2`, writes the report correction through `record_effect`
  (`owner_no_sale`, rule `owner/1`), rebuilds the run summary, and removes the journal
  event last. Each step is idempotent, so a replay converges.
- **Guards.** `If-Match` with the preview fingerprint (428 when missing, 412 with the
  fresh preview when stale), every required check (422), one active job per event
  (409 `correction_in_progress`), an idempotency key bound to its body, and the
  60-minute rule after the attempt's latest known finish (Manual correction Q4).
  A missing start time, a settled event, an ambiguous report row and an audit hold
  are refused before any write.
- **Audit.** One `taskbot_app.recovery_correction` row per job holds IDs, fixed codes,
  both fingerprints and the list of changes. It never holds a customer number, a name
  or a receipt. A queued job can be cancelled through a `SECURITY DEFINER` function.
- **Legacy path.** With the switch on, `POST .../no-sale` answers 409
  `correction_required`, so the 60-minute rule and the report correction cannot be
  bypassed. The CLI `no-sale` applies both.

## Verification

All runs used synthetic records, `PYTHON_DOTENV_DISABLED=1`, a private `--basetemp`
and the allow-listed database `taskbot_quota_test_16c0a001` on the Phase 1 test
cluster (`taskbot_phase1`, port 55432, PostgreSQL 18). No `.env` file exists in the
worktree or its parents.

- **Tests with each package.** The tests of section 6 of the plan were written with
  each package, and failing runs were fixed in the code, never by relaxing a test. The
  PostgreSQL contracts caught two faults: a second request for the same event got 412
  instead of 409, because the fingerprint was compared before the active-job check,
  and the test's evidence change, an acknowledged unverified hold, violated
  `rekap_hold_check`. The route now checks for an active job first, and the test
  changes the evidence through the batch item.
- **Regression caught by the full suite.** The reader's new review flag ran
  `json_extract` on every row, so one malformed journal row failed the whole query
  and hid the other events. The unchanged
  `test_recovery_inventory_marks_a_journal_with_a_malformed_row_incomplete` failed.
  The flag is now computed only for valid JSON, and the 189 reader, review and
  correction tests pass.
- **Unit.** Engine and CLI 28 passed, review 60 passed, projection and settlement 104
  passed, CLI and crash recovery 44 passed.
- **Switches and OpenAPI.** `test_api_switches.py` and `test_api_openapi.py` 54 passed
  after both documents were regenerated with `scripts/export_openapi.py`. The default
  document gains only the two `correction_enabled` fields.
- **PostgreSQL contracts.** `test_api_rekap_correction.py` 5 passed. They cover the
  whole path over HTTP and the worker, each refusal code, idempotent replay, cancel,
  a job found running at restart, grants checked with `has_*_privilege` on temporary
  roles, and the undo script. The joint case of the plan is included: after the owner's
  no-sale, the batch item is pending again and the next run prepares that customer
  (RB9, DEC-083). The regression set of `test_api_recovery_actions.py`,
  `test_recovery_activation.py`, `test_rekap_settlement_run_postgres.py`,
  `test_api_app_store_postgres.py` and `test_rekap_batch_fence_postgres.py` passed 74.
- **GUI.** `cargo fmt --check`, and `cargo clippy --all-targets -D warnings` for the
  default, `bench` and `fixture` features, are clean. `cargo test --locked` passed
  357 with 5 ignored. The contract projection was regenerated and changed only by
  addition.
- **Static.** `ruff check`, `ruff format --check` and `mypy .` (406 files) are clean.
  The four new modules are on the strict list.
- **Review follow-up tests.** Five PostgreSQL contracts were added and run on
  `427507b` first: a shadow match before confirmation now answers 412 with a fresh
  preview that requires `matching_row_explained` (it answered 422 without the new
  evidence); a match after confirmation makes the worker refuse with
  `evidence_changed` and write nothing (it applied the no-sale); a tampered check list
  makes it refuse with `checks_incomplete` (it applied); the undo refuses a queued
  correction and marks a running one `check_required`, and the worker then applies
  nothing with the switch off or on (the job stayed queued); a legacy no-sale from an
  API with the switch off waits 60 minutes and corrects the report when the worker's
  switch is on (passed on both). The unit tests now require the fingerprint to differ
  whenever the warnings or required checks differ (18 cases failed on `427507b`).
  One earlier assertion listed a shadow match as a change that must not alter the
  fingerprint; that assertion encoded F793 and was replaced by the opposite case. The
  time-only stability assertions are kept.
- **Mutations.** Twenty mutations were applied one at a time and each failed a test.
  The four from the review: fingerprint without the shadow and the derived checks,
  worker skips the ticked-checks comparison, undo without the fail-closed update, and
  undo that refuses a running job instead of marking it. The sixteen from revision 1:
  worker skips the fingerprint, missing start time accepted, customer number written
  to the audit, CLI correction with the switch off, `If-Match` not compared, missing
  `If-Match` accepted, two active jobs, worker ignores the switch, no 60-minute wait,
  a required check skipped, an audit hold made actionable, legacy no-sale open with
  the switch on; in the GUI, **Continue** enabled early, a new key after a timeout,
  focus on **Record no sale**, and the flow kept after locking. All files were
  restored afterwards.

The full suite, the golden master and the harness cases are recorded in
[Gates](#gates) below.

## Gates

Revision 2, all on the code of `5a6b7b5`. The commit after it adds only this section.

- **Full suite.** `uv run --locked python -m pytest tests` without a test database:
  4157 passed, 262 skipped, 0 failed, in 25 minutes.
- **PostgreSQL contracts.** Each of the 20 PostgreSQL files, plus
  `test_recovery_review.py`, ran in its own session on a freshly recreated
  `taskbot_quota_test_16c0a001`, after the cluster identity check (`taskbot_phase1`,
  PostgreSQL 18, port 55432): 491 passed, 0 failed, in 12 minutes, including the
  10 correction contracts.
- **Golden master.** `tests/harness/replay_external.ps1 -Mode golden` passed seven
  pairs and 56 business file comparisons, with the raw checks and the database
  recovery drain, in `golden-w16r2-21-173022` on the test host.
- **Harness.** `tests/harness/run.ps1` cases `api_db_settlement` and
  `api_input_settlement` passed (`w16r2-21-api_db_settlement-173604`,
  `w16r2-21-api_input_settlement-173703`). They exercise the automatic path with the
  correction switch off.
- **GUI.** `cargo fmt --check`, clippy with `-D warnings` for the default, `fixture`
  and `bench` features, and `cargo test --locked`: 357 passed, 5 ignored, including the
  9 correction tests. Revision 2 changes no GUI file.
- **Static and documents.** `ruff format --check`, `ruff check`, `mypy .` (406 files),
  `git diff --check` and Markdown lint over 210 files are clean. Every relative link
  and anchor in the changed documents resolves.
- **Publication limits.** The added lines of `58ed15e..5a6b7b5` and the commit
  messages hold no target application name, no host other than this repository's
  issue link, no credential, and no customer number other than synthetic `9999…` and
  zero-padded test values.
- **Revision 1.** The same gates passed on `6123e50`: 4053 passed and 257 skipped in
  the full suite, 486 passed in the PostgreSQL files, golden master
  `golden-w16-21-162138`, both harness cases and the GUI.

## Effectiveness and efficiency

- **Effective.** Reusing `63602c2` kept one decision path for the quota, the hold and
  the batch, so the correction cannot record a second, different decision. The
  re-baseline removed three parts of the 12-06 design that would have duplicated or
  contradicted later decisions: the P1 store write, the automatic crash resume and the
  "exactly one submit" rehearsal.
- **Efficient.** The correction needs one migration, one switch and no new worker
  queue. The preview and the worker guard share one `gather` and one fingerprint.
  The worker, the `confirmed` path and the CLI share one report step
  (`ManualStep`), so the entry points cannot drift apart.
- **Less efficient.** The PostgreSQL contracts take about 30 seconds because each
  seeds a full run folder and journal. They run only with the test slot.

## Findings

### F787 · VERIFIED · The joint rehearsal could not use a fresh dummy-shop run

The 60-minute rule starts at the attempt's latest known finish and has no override,
by design (Manual correction Q4). A dummy-shop run that ends with an unverified sale
can therefore be corrected only an hour later. The worker also reads reports only from
the project's `reports` folder (the `process_next_recovery` default), not from a
harness scratch folder. The joint case
ran as a PostgreSQL contract with synthetic records aged past the rule, over HTTP and
the worker handler, and the next run's preparation. A supervised dummy-shop rehearsal
with live processes remains the owner's gate before the switch is turned on (plan
section 8, step 3).

**Rehearsal design (not run).** The owner's supervised rehearsal can use only existing
harness parts, plus one harness case still to be written (proposed
`api_manual_correction` beside the settlement cases in `tests/harness/api_runner.py`):

1. **Isolation.** A new worktree of the candidate, so the worker's `reports` folder is
   its own, with `uv sync --locked` and no dotenv file (`check_dotenv`). The Phase 1
   test cluster (`taskbot_phase1`, port 55432) with a disposable
   `taskbot_quota_test_<hex>` database (`disposable_database`). Scratch `APPDATA` and
   `LOCALAPPDATA` from `child_environment`, so the journal lives in the scratch
   `TaskBot/quota-recovery`. The API through `api_http.py` on a loopback port that is
   not 8765, the worker through `entry.py`, the dummy shop from `shop.py`.
2. **Schema.** `api_roles.install_schema`, then migrations 007, 008 and 009, and
   `grant_correction_access` for the API and worker roles.
3. **Aged synthetic state.** One synthetic customer in a batch, a deferred journal
   event begun two hours earlier (`QuotaJournal.begin` takes the start time), the run
   folder with its `sale_unconfirmed` row started and finished two hours earlier
   (`settlement_run.write_run` with an earlier start), and `finish_run` with an
   `unverified_hold`. All inside one WIB day. The 60-minute rule is unchanged; the
   records are simply older than it.
4. **Live processes.** Start the API and the worker with
   `TASKBOT_API_RECOVERY_ACTIONS=1` and `TASKBOT_REKAP_MANUAL_CORRECTION=1`.
5. **Correction.** List, preview, confirm with the `ETag` and the three checks, then
   wait for the job: `succeeded` with `batch_settled`, `hold_settled`,
   `journal_removed` and `report_corrected`, the report showing `owner_no_sale` and the
   quota unchanged. The owner may follow the same steps in the GUI against that API.
6. **Next run.** Queue a batch run for the same operator. The shop ledger
   (`read_ledger`) shows one more submit for that customer (RB9).
7. **Refusals with live processes.** A second seeded event: a shadow match written
   after the confirmation gives `evidence_changed`; the worker restarted with the
   switch at `0` gives `switch_off`. Neither writes anything.
8. **Cleanup.** The harness drops the database and roles and removes the scratch
   folders; the run folders are removed from the worktree's `reports`.

### F788 · VERIFIED · The GUI keeps the review step in memory only

Leaving the Recovery page, locking or closing the GUI drops the ticked checks and the
idempotency key. A submitted job is kept by the server, and the list shows it as a
pending correction, so nothing is lost or repeated. The owner ticks the checks again
for a correction not yet submitted.

### F789 · VERIFIED · The GUI cannot cancel a queued correction

The API route `POST /v1/recovery/corrections/jobs/{job_id}/cancel` cancels a queued
job, but the GUI has no button for it. A job waiting for a busy operator is refused
after 10 minutes in any case (RB8). A cancel button is a small follow-up if the owner
wants it.

### F790 · VERIFIED · A CLI correction writes no PostgreSQL audit row

`recover_quota no-sale` with the switch on applies the 60-minute rule and the report
correction, and its record is the journal's local audit, as before. It does not run as
a job, so `taskbot_app.recovery_correction` has no row for it. The audit `source`
therefore allows only `gui` and `api`, not the `cli` the 12-06 design listed.

### F791 · VERIFIED · PostgreSQL contract files depend on a fresh database

Run in one pytest session against one test database, the suite had 43 failures and
10 errors, all in PostgreSQL contracts plus F792. `test_quota_receipts_postgres.py`
leaves an unlogged `public."OPERATOR_99"` table with only an `id` column. A later file
that lists operator tables, such as `test_rekap_batch_fence_postgres.py`, then fails
with `UndefinedColumn` for `NIK`. Both files are unchanged since `58ed15e`. Running the
receipts file and then one batch-fence test on the same database reproduces it. Each of the 20 PostgreSQL files passes on a
freshly recreated database. Until the tests clean up after themselves, run each file on
a new database, as earlier notes did.

### F792 · VERIFIED · The redaction test fails after a PostgreSQL contract

`register_private_values` keeps a process-wide set. `test_api_app_store_postgres.py`
stores the dummy PIN `123456`, and the dummy receipt ID in
`test_receipt_id_redaction.py` contains those digits. Run after it in the same
session, two "unchanged" cases come back with `<redacted>` in the ID. All three files
are unchanged since `58ed15e`. The test passes alone and in a suite without the
database.

### F793 · VERIFIED · The fingerprint left out the shadow's verdict

Found by agent A's review of `427507b`. With
`_facts(settlement=None, shadow=None)` and `shadow=("match", None)` the fingerprint
was equal while the required checks went from 3 to 4. `gather` reads the shadow, but
the worker guard compared only the fingerprint and the refusal, so a match written
after the confirmation skipped `matching_row_explained`. Section 3.5 of the plan never
listed the shadow. Fixed by RB11 and the tests above.

### F794 · VERIFIED · Undoing 009 turned open corrections into plain no-sales

Found by the same review. The undo dropped `recovery_correction` but left a queued
correction in `recovery_job` with action `no-sale`. The worker identifies a correction
only by its audit row, so it ran the job as a legacy no-sale without the switch, the
fingerprint or the 60-minute rule. The undo now locks the job table and, in the same
transaction, refuses queued corrections and marks running ones `check_required`
(RB12).

## Owner activation, when chosen

Nothing here is done by this task. In this order, after a supervised dummy-shop
rehearsal:

1. Back up the database, then run `009-recovery-correction.sql` as schema owner and
   `SELECT taskbot_app.grant_correction_access('<api role>', '<worker role>');`.
2. Keep `TASKBOT_API_RECOVERY_ACTIONS=1` and set `TASKBOT_REKAP_MANUAL_CORRECTION=1`
   for the API and the worker, then restart both.
3. Follow the [owner guide](../guides/how-to-correct-an-unverified-sale.md).

Rollback (RB12): set the switch to `0` for both processes and restart. A queued
correction is refused by the worker with `switch_off` and stays readable through
`GET /v1/recovery/jobs/{job_id}`. The undo script needs separate approval: stop the API
and worker, archive the audit, then run it. It refuses queued corrections, marks
running ones `check_required` and turns cancelled jobs into refused ones before it
drops the audit.
