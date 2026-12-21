# Rekap effective reporting, run status and batch fencing (P5)

Branch `refido/rekap-p2-reporting`, based on local `forge` at `3adb8fc`.
This note covers package P5 of the
[settlement and continuation plan](../plans/2026-12-06-plan-rekap-settlement-continuation.md#p5--effective-reporting-run-status-and-batch-fencing).
Everything is behind `TASKBOT_REKAP_SETTLEMENT` (default 0).

## Progress

- Done: effective-outcome projection and correction artifact (`65e2b01`).
- Done: batch fence, worker wiring and migration 007 (`cb561d4`, `08db4ef`).
- Done: shared-file commit with the API models, routes, OpenAPI export, GUI
  contract projection and GUI wire (`d8ac2e5`).
- Done: ten mutations, all killed.
- Done: the opt-in PostgreSQL tests ran under the coordinator's grant, with
  five PostgreSQL mutations, all killed. The cluster was stopped afterwards.
- The full-suite comparison is under [Verification](#verification).

## F593 — VERIFIED — One effective outcome per journal event

`src/shared/rekap_settlement_projection.py` defines the P1→P5 contract
`SettlementEffect` with these fields:

- `event_id`: the journal delivery event UUID, never a shop identity.
- `item_started_at`: the journal payload's `started_at`, which equals the
  original report row's `started_at`.
- `outcome`: `sold`, `not_sold` or `unverified`.
- `reason`: a code from the settlement vocabulary, separate from the shadow
  vocabulary.
- `rule_version`.

`effective_outcome` derives exactly one result per event:

| Original row | Decision | Effective |
| --- | --- | --- |
| `error`/`sale_unconfirmed` | none or `unverified` | Unchanged, held |
| `error`/`sale_unconfirmed` | `sold` | `completed` |
| `error`/`sale_unconfirmed` | `not_sold` | `no_sale`/`rekap_no_sale` |
| `completed` | `sold` | `completed` (audit/claim only) |
| `completed` or a local no-sale | `unverified` | Unchanged, audit hold |
| Local no-sale (for example `skipped_quota`) | `not_sold` | Unchanged |

Contradictory pairs raise `ValueError`: sold on a local no-sale, not sold on a
confirmed sale, or either verdict on a technical error or failed puzzle.
`batch_outcome` maps a held sale to `unverified`, never to the retryable
`error`. Unrelated technical errors keep their retry behavior.

`record_effect` stores the correction in the operator's private
`rekap-settlement.json` with an atomic replace. The record holds fixed codes,
the start time and counts only. It has no customer number, name, receipt or
URL. A replayed decision is a no-op. A different decision for the event, or a
second event for the same row, raises `SettlementConflictError` and leaves the
file unchanged. A reader rejects a record that does not equal its own
derivation. 24 unit tests in `tests/unit/test_rekap_effective_outcome.py`.

## F594 — VERIFIED — Reports and the API project the effective outcome

`TransactionReporter.apply_settlement(effect)` refuses with the switch off and
needs exactly one row with the event's start time. It records the correction
and rewrites `summary.json`. With the switch on, `summary.json` gains a
`rekap_settlement` block:

- `revision`
- `publication`
- `outcomes`
- `held`
- `audit_holds`
- `effective_counts`
- `reason_counts`

The block appears when there is a correction or an unsettled unconfirmed sale.
The legacy fields and rows keep the original processing classification and
stop reason. `GET /v1/runs/{run_id}/summary` recomputes the block from the
artifact and the summary counts. `publication` is `pending` until
`summary.json` carries the artifact's revision. That covers a decision recorded
outside the run, for example by P3, before the summary is rebuilt. An
unreadable artifact omits the block.

With the switch off, `summary.json` and the HTTP response keep their exact
bytes and ETag, even when an artifact exists. The tests are in
`tests/contract/test_rekap_settlement_surfaces.py`. All four failed on the
parent revision (`3adb8fc` files restored, 4 failed) and pass now.

## F595 — VERIFIED — Batch and run fence for Unverified sales

Migration `db_query/migrations/007-rekap-settlement.sql` (with undo) adds:

- the batch item state `held` and the skip reason `rekap_hold`;
- `taskbot_app.rekap_hold`, keyed by run and customer, with the journal event
  once known and the outcome `unverified`, `sold` or `not_sold`. It has no
  foreign key to the batch, so it outlives a finished batch.

The undo refuses while any hold or held item exists. With the switch on:

- `prepare_runs` checks for the migration before any claim or sale and fails
  closed. The run then goes to review.
  `take_items_for_run(settlement=True)` skips a held customer as `rekap_hold`
  before selection.
- `finish_run(..., holds=...)` stores outcomes with `unverified` as `held`
  (attempt counted, never retried). It publishes every originally Unverified
  sale to `rekap_hold` in the same transaction. Database-queue runs publish
  holds too.
- `recover_interrupted_runs` holds an in-run item whose customer has a
  published hold. An item without a published hold returns to `pending`, while
  W2's deferred journal event keeps the operator from being claimed.
  `apply_settlement` then rebuilds the hold from `pending`, `in_run` or `held`.
- `apply_settlement` (and `run_execution.apply_settlement_effect`) is
  idempotent per event. Sold finishes the item as `completed` and not sold as
  `no_sale`. The hold row stays, so the customer is never queued again
  automatically.

These rules apply in every mode, and with the switch off they never trigger
because nothing writes a held item:

- `finish_if_done` keeps a batch with held items open.
- Retention never expires it.
- Intake counts a held item as `already_queued`.
- `counts.held` appears only when it is non-zero.

`api_worker._customer_results` passes the reporter's effective outcomes and
holds only with the switch on.

Status: the wiring is **VERIFIED** with mocks. The four tests in
`tests/unit/test_rekap_settlement_worker.py` include switch-off call shapes
and a refusal without the migration. Three failed on the parent revision; the
switch-off test passes on both by design.

The SQL behavior is **VERIFIED** on the test cluster (`127.0.0.1:55432`,
cluster `taskbot_phase1`). The tests used the disposable database
`taskbot_quota_test_p5fence01`, created for this run and dropped afterwards,
connecting as the cluster admin with the DPAPI-protected password that
`tests/harness/run.ps1` uses. All six tests in
`tests/contract/test_rekap_batch_fence_postgres.py` failed against the parent
`batch_store.py` (6 failed). With this branch they pass, together with the
existing `tests/contract/test_api_app_store_postgres.py`: 31 passed. The tests
cover:

- retry, finishing and retention with a held item;
- settlement to sold and not sold, with a replay and a conflicting decision;
- inherited holds in a later batch and in a database-queue run;
- rebuilding a hold after a crash;
- recovery of an item with a published hold;
- the switch-off counts;
- the migration undo refusal and reapply.

## F596 — VERIFIED — Additive API, OpenAPI and GUI contract

The API gains:

- `RekapSettlementOut` and an optional `RunSummaryOut.rekap_settlement`,
  omitted when absent;
- `BatchCounts.held`, omitted when zero;
- `held` in `BatchItemOut.state`;
- the `held` state and `rekap_hold` skip-reason query filters.

`docs/api/openapi.json` was regenerated with `scripts/export_openapi.py`. The
GUI projection was regenerated with
`cargo test --locked regenerate_api_contract_projection -- --ignored`.
`drift.rs` is unchanged.

The GUI's hand-written wire enum would fail to decode a held item, so
`gui/src/wire.rs` gains `BatchItemState::Held`. `read_transport.rs` labels it
"Held", the item-state filter lists it, and a new GUI test decodes a held item
and counts. `rekap_hold` was not added to the GUI skip-reason list. The fixture
derives its sample rows from that list, so adding a reason would change the
existing `phase_two_batch_status_state_reason_and_offset_filters` expectations.
The GUI shows such a reason as "Unknown".

## F597 — RISK — What P5 does not close

- **Submit boundary for database queues and direct input.** Batch selection
  applies the fence. The database-queue selection and the processor's submit
  boundary are not P5 files. `run_execution.held_customer_numbers` is the
  contract for the integration owner (see Contract). Since RQ5, the worker
  refuses database-queue runs while the switch is on (fail closed). API
  "input" runs are batch runs and are fenced. The CLI (`main.py`, `NIK_n`)
  has no settlement hook and does not consult holds.
- **Deduplication.** Closed in RQ5: see the follow-up below.
- **Run status.** It is unchanged. A run with an Unverified sale stays
  `needs_review`/`sale_unconfirmed`. Settlement effects appear in the summary
  block, the batch and `rekap_hold`, not in `run.status`.
- **GUI view.** There is no settlement view in the GUI yet (see Registration
  request). Run detail and run items carry the effective outcome since RQ5.
- **Operator API Q22** (manual no-sale) is unanswered. The manual
  `dismiss_no_sale` path does not call any P5 function, and P5 builds nothing
  that depends on Q22.
- **Hold retention.** `rekap_hold` keeps the full customer number with no
  expiry, and a held item keeps its batch, with its numbers, open beyond
  `batch_retention_days`. The owner should decide both (RQ5 N4).
- **OpenAPI export.** The task asked for a byte-identical export with the
  switch off. The export cannot depend on a runtime switch, so it changes
  additively, as W3's did. Switch-off API responses are byte-identical.

## Contract

| Party | Function or type | Semantics |
| --- | --- | --- |
| P1 → reporter (in-run) | `TransactionReporter.apply_settlement(SettlementEffect) -> bool` | Step 2 of source fact 2. Call before W2's resolver. False means a replay. `LookupError` and `SettlementConflictError` mean keep the event held. |
| P1 → P5 (`EffectsPort`) | `rekap_settlement_effects.RekapSettlementEffects(database, run_id=, report=)` with `publish(command)` and `acknowledge(event_id)` | The adapter over the two rows below. A final decision stays pending, its item `held`, until `acknowledge`. |
| P1/P3 → app DB | `run_execution.apply_settlement_effect(database, run_id=, customer_number=, event_id=, outcome=) -> bool` | One transaction, idempotent per event. Use it for out-of-run settlement and to rebuild an unpublished hold. A final decision stays pending until `run_execution.acknowledge_settlement_effect(database, event_id=)`. `run_id` is the application run UUID (`run.report_run_id` maps the report run). A different decision for the same hold, also from a concurrent transaction, raises `ValueError`. |
| P3 → report files | `rekap_settlement_projection.record_effect(folder, effect, original_status, original_label)` | Out-of-run correction. The API shows `publication: pending` until a rebuilt `summary.json` carries the revision. P5 has no summary rebuilder for a stopped run yet. |
| Integration owner → submit boundary | `run_execution.held_customer_numbers(database, numbers) -> set[str]` | Settlement on only. A fenced customer is never submitted, from any source. |
| Worker | `finish_run(..., holds=)` | Only with the switch on (`api_worker._customer_results`). |

## Registration request

- Add `src.shared.rekap_settlement_projection` to the mypy strict-module list.
  It passes `mypy --strict`.
- Add `TASKBOT_REKAP_SETTLEMENT=0` to `.env.example` if P1 has not already.
  The API process and the worker both read it.
- Migration number `007-rekap-settlement` is provisional. The integrator fixes
  the final number at merge. The operator guide needs an install step: run it
  as the schema owner, then
  `SELECT taskbot_app.grant_rekap_settlement_access('<DB_API_USER>', '<DB_USER>');`.
  The API role reads `rekap_hold` for intake and deduplication.
- GUI, deferred from RQ5: a settlement view (run summary block, run detail and
  effective item fields), `BatchCounts.held` in the wire type and batch totals,
  and the `rekap_hold` skip-reason label. Adding that label to
  `gui/src/read.rs` `SKIP_REASONS` changes the fixture's sample rows, so the
  existing test `phase_two_batch_status_state_reason_and_offset_filters`
  needs an owner-approved before/after mapping.
- New modules `src.api.run_settlement_items` and
  `src.controllers.rekap_settlement_effects` pass `mypy --strict` and can go
  on the strict list too.
- P1 acknowledge side: written against P1's published contract
  (`63396e8`), see "P1 acknowledge side". Integration constructs one
  `RekapSettlementEffects` per run as P1's `EffectsPort`, with the run's
  `TransactionReporter` in-run or P3's report writer out of run, and sets
  `SettlementContext.run_id` to `str(run.run_id)`.

## Mutation results

Each mutation was applied, the named test files were run, and the file was
restored (script in the session scratchpad). All exited 1.

| Mutation | Killed by |
| --- | --- |
| A held sale's batch outcome becomes `error` (retryable) | effective-outcome unit and surfaces tests (2 failed) |
| Recovery releases without the fence | worker test |
| Results recorded without the fence | worker test |
| Two corrections for one report row allowed (duplicate effective rows) | unit test |
| Reporter ignores the switch | switch-off byte test |
| API reader ignores the switch | HTTP byte/ETag test |
| Event IDs exposed in `reason_counts` | unit and privacy tests (3 failed) |
| Publication never `pending` | HTTP test |
| Not sold projects `completed` | unit tests (3 failed) |
| Worker ignores settlement results | worker test |

PostgreSQL mutations, run against `tests/contract/test_rekap_batch_fence_postgres.py`:

| Mutation | Result |
| --- | --- |
| Parent `batch_store.py` | 6 failed |
| Recovery releases a held item to `pending` | 1 failed, 3 errors |
| `finish_if_done` ignores held items (finishes and deletes the batch) | 2 failed, 1 error |
| Retention expires a batch with held items | 1 failed |
| An inherited hold is taken by a later batch | 2 failed |
| `unverified` handled as a retryable technical outcome | 2 failed |

The errors are teardown failures caused by the mutated state; every run exited 1.

## Verification

Python tests used `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`, a
scratch `--basetemp`, `PLAYWRIGHT_BROWSERS_PATH` and no
`TASKBOT_QUOTA_TEST_DB`.

| Command | Result |
| --- | --- |
| `uv run --locked python -m pytest tests/contract/test_api_openapi.py tests/contract/test_api_http.py tests/contract/test_rekap_settlement_surfaces.py tests/contract/test_rekap_summary.py tests/contract/test_api_run_summary.py tests/unit` | 1424 passed, 15 skipped |
| `uv run --locked python -m pytest tests/contract/test_rekap_batch_fence_postgres.py` without the cluster | 6 skipped |
| The same with `tests/contract/test_api_app_store_postgres.py`, `TASKBOT_QUOTA_TEST_DB=taskbot_quota_test_p5fence01` | 31 passed |
| `uv run --locked ruff format --check .`, `ruff check .`, `mypy .` | See the final report |
| `uv run --locked mypy --strict src/shared/rekap_settlement_projection.py` | Passed |
| `cargo fmt --check`, `cargo clippy --all-targets --locked -- -D warnings` | Passed |
| `cargo test --locked` (in `gui/`) | 119 passed, 5 ignored |

## Full suite compared with forge

The baseline ran in a detached worktree at `forge` `3adb8fc`, and the
candidate ran in this worktree at `4065b81`. The later commits change only
documentation. Both runs used the settings above, with no
`TASKBOT_QUOTA_TEST_DB` and no `TASKBOT_REKAP_SETTLEMENT`, and
`uv run --locked python -m pytest -q --junitxml <file>`.

| Run | Result |
| --- | --- |
| `forge` `3adb8fc` | 1990 passed, 109 skipped |
| This branch | 2022 passed, 115 skipped |
| `uv run --locked python -m scripts.compare_junit forge.xml branch.xml` | 0 failing before or after, 0 new failures, 0 vanished, 0 status or message changes; 38 added (32 pass, 6 are the opt-in PostgreSQL fence tests, skipped without the cluster) |

The comparison exits 1 by design because tests were added.

## Review RQ5 follow-up

Review RQ5 asked for narrow changes. Code and tests are in `224a2cd`. The
shared-file commit is `da7d3ab`: models, routes, OpenAPI export and GUI
contract projection.

| Item | Change | Test |
| --- | --- | --- |
| S1 delete | `batch_store.has_held_items` and `ConflictError(code="batch_held")` in `controllers/batches.delete_batch`. Always for a `held` item. With the switch on, also for an open item whose last run is `needs_review`: the crash window before a hold is published. | `test_delete_refuses_a_batch_that_holds_a_fence` (PG) |
| S2 dedupe | `dedupe_store.has_affected_batch_items` counts `held` items and, when migration 007 is installed, Unverified `rekap_hold` rows. Migration 007's grant function now gives the API role `SELECT` on `rekap_hold`. | `test_deduplication_refuses_customers_with_an_open_hold` (PG). The existing deduplication PG suite passes (71 passed). |
| S3 non-batch runs | With the switch on, `prepare_runs` raises `SettlementSourceUnsupportedError` for database-queue runs before any login or sale, and the runs go to review. With the switch off nothing changes. | `test_enabled_worker_refuses_database_queue_runs` |
| S4 detail and items | `GET /v1/runs/{id}` adds `rekap_settlement` (the summary block). `GET /v1/runs/{id}/items` adds `effective_status`, `effective_error_label`, `rekap_held` and `rekap_audit` per row (`src/api/run_settlement_items.py`). All are omitted with the switch off. | `test_run_detail_and_items_project_the_effective_outcome` (switch-off bytes checked) |
| N2 recovery | An in-run item is held only for this run's Unverified hold. A customer fenced by another run's hold is skipped as `rekap_hold`, so the batch can finish. | `test_recovery_skips_a_customer_fenced_by_another_run` (PG) |
| N3 race | `apply_settlement`'s upsert updates only an Unverified or identical hold with the same or no event, and otherwise raises `ValueError`. | `test_concurrent_different_decisions_conflict` (PG, two connections) |
| N5 intake | With the switch on, intake skips a held or `rekap_hold` customer as `rekap_hold`. | `test_intake_reports_rekap_hold_when_enabled` (PG) |

The two new non-PG tests failed on `381651f` (2 failed). Five of the eleven PG
fence tests failed against the `381651f` store, deduplication and batch
controller.

PostgreSQL ran under the coordinator's grant on `127.0.0.1:55432` (cluster
`taskbot_phase1`). The cluster was started detached, and
`taskbot_quota_test_p5fence01` was created for each run and dropped
afterwards. The cluster was stopped with `pg_ctl -m fast -w stop`. The fence
and app-store PG tests gave 36 passed.

PG mutations against `tests/contract/test_rekap_batch_fence_postgres.py`.
Each one exited 1:

| Mutation | Result |
| --- | --- |
| Reviewer M1: `take_items_for_run` takes an inherited hold | 2 failed |
| Reviewer M6: `unverified` handled as a retryable error | 4 failed |
| Reviewer M8: `finish_if_done` ignores held items | 3 failed |
| Delete ignores held items | 1 failed |
| Delete ignores the crash window | 1 failed |
| Dedupe ignores held items | 1 failed |
| Dedupe ignores Unverified holds | 1 failed |
| Recovery holds a customer fenced by another run | 1 failed |
| Upsert overwrites a concurrent different decision | 1 failed |
| Intake ignores holds | 1 failed |

Hold expiry (N4) stays an owner decision.

The full suite was rerun at `da7d3ab` with the settings above and compared
with the earlier candidate run: 2024 passed and 120 skipped, against 2022 and
115. `compare_junit` reports 0 new failures, 0 vanished and 0 status or
message changes. It lists 7 added tests: the 2 new non-PG tests pass, and the
5 new PG fence tests are skipped without the cluster.

## Contract alignment with P1

The coordinator asked P5 to follow P1's contract (review RQ1 finding 4). The
shared models and OpenAPI descriptions are in `7376bb3`; code and tests are in
`134d9dc`. P1's branch was only read.

| Item | Change | Test |
| --- | --- | --- |
| 1 vocabulary | The verdicts are `sold`, `not_sold`, `unverified_hold` and `audit_hold`. `rekap_settlement_projection` keeps a local copy of P1's 24 reason codes and names P1's module in `SOURCE_MODULE`. `rule_version` is a string. Migration 007's `rekap_hold` outcome check and the deduplication check use `unverified_hold`. | `test_vocabulary_is_a_copy_of_p1s_settlement_engine` compares the copy with P1's module when that module is importable |
| 2 replacement | A later decision replaces a hold. `sold` and `not_sold` are immutable, and a different later decision raises `SettlementConflictError`. An identical record is a no-op. The revision goes up by one on every write. | `test_hold_is_replaced_by_a_later_decision`, `test_final_decision_is_immutable` |
| 3 acknowledge side | Written after P1 published its contract; see "P1 acknowledge side". | `tests/unit/test_rekap_settlement_effects.py` |
| 4 P4 codes | Skipped, as the coordinator's correction asked. P5 projects no per-day codes. | None |

Alignment mutations, each exiting 1: a final decision made replaceable (3
failed), a hold made not replaceable (1 failed), a revision that counts
records (1 failed), an integer `rule_version` (1 failed).

After the alignment, the focused tests gave 43 passed and 11 skipped (PG
skipped). With the cluster, the fence and app-store PG tests gave 36 passed,
and the deduplication PG suite gave 71 passed. All ten PG mutations above were
rerun with the `unverified_hold` vocabulary. Each one exited 1, with the same
failure counts as before. The parent store, deduplication and batch controller
gave 10 failed. ruff format, ruff check, `mypy src api_worker.py` and
`mypy --strict` on both new modules pass. The cluster was stopped with
`pg_ctl -m fast -w stop`, and `pg_ctl status` reports no server running.

## P1 acknowledge side

P1 published its contract on `refido/rekap-p2-settlement` at `63396e8`
(read-only here). P5's side is `src/controllers/rekap_settlement_effects.py`.

| Item | Change | Test |
| --- | --- | --- |
| Vocabulary | `VERDICTS`, `FINAL_VERDICTS`, `HOLD_VERDICTS`, `RULE_VERSION_SEPARATOR` and the 26 `REASON_CODES` are exact copies of P1's exports. The two new codes are `shop_time_outside_attempt` and `host_offset_not_wib`. | `test_vocabulary_is_a_copy_of_p1s_settlement_engine` |
| `publish(command)` | Checks the effect names, then writes the batch effect through `run_execution.apply_settlement_effect`, then the report correction through the run's `ReportCorrector`. `report` and `audit` correct the report; `batch` fences the batch; `quota` is W2's. Any failure raises, so P1 resolves nothing. A replay is a no-op in both stores. | `test_publish_fences_the_batch_then_corrects_the_report`, `test_publish_refuses_a_command_it_cannot_apply_exactly`, `test_publish_raises_when_an_effect_cannot_be_made_durable` |
| Pending final decision | `batch_store.apply_settlement` keeps the item `held`, with its final outcome, until acknowledged. The batch stays open, and the item is never taken. | `test_settlement_releases_the_item_but_never_requeues_the_customer` (PG) |
| `acknowledge(event_id)` | `batch_store.acknowledge_settlement` sets `rekap_hold.acknowledged_at`, makes the item `done` and may finish the batch. It is idempotent. An event without a batch effect is a no-op. A hold raises `ValueError`, and migration 007's check refuses an acknowledged hold. The customer stays fenced. | `test_acknowledge_releases_only_a_published_final_decision` (PG), `test_acknowledge_marks_the_batch_effect_final` |
| Run ID | P1's note leaves `SettlementContext.run_id` to its caller (the in-run hook or P3). P5 settles it as the application run UUID string (`RunRecord.run_id`), the key of `rekap_hold` and `batch_item.last_run_id`. The adapter refuses any other value, including a report run ID. | `test_publish_refuses_a_command_it_cannot_apply_exactly` |

`publish` writes two stores, a database row and the report file, so it is not
one transaction. Both writes are keyed by `event_id` and idempotent, so P1's
replay after a crash converges. The report correction is final at publish,
because P1's decision is already immutable.

With P1's two modules copied in temporarily from `63396e8`, the two test files
gave 53 passed with no skips. That run includes the vocabulary comparison and
a real P1 `SettlementCommand` passed through the adapter as an `EffectsPort`.
The copied files were removed afterwards.

Mutations, each exiting 1:

| Mutation | Result |
| --- | --- |
| Report corrected before the batch fence | 9 failed |
| A command for another run accepted | 2 failed |
| `audit_hold` allowed a batch effect | 1 failed |
| Unknown effect names accepted | 1 failed |
| Missing report writer skipped silently | 1 failed |
| `acknowledge` ignores the switch | 1 failed |
| `acknowledge` accepts a non-UUID | 1 failed |
| Vocabulary drops `host_offset_not_wib` | 1 failed |
| Rule-version separator changed | 2 failed |

The coordinator later granted the cluster. It was polled with `pg_isready`
until it had finished recovering, then used without restarting it. On
`127.0.0.1:55432` (cluster `taskbot_phase1`, database
`taskbot_quota_test_p5fence01`, created and dropped for each run), the fence
and app-store PG tests gave 37 passed. PG mutations, each exiting 1:

| Mutation | Result |
| --- | --- |
| A final decision finishes its item at publish | 2 failed |
| A hold can be acknowledged (store check removed) | 1 failed |
| Migration 007 lets a hold be acknowledged (check removed) | 1 failed |

The cluster was then stopped with `pg_ctl -m fast -w stop`, and
`pg_ctl status` reports no server running.

Verification:

- The focused tests gave 1454 passed and 28 skipped. They cover the unit tests,
  the settlement surfaces, the HTTP, OpenAPI and summary contracts, and the PG
  fence tests, which skip without the cluster.
- `ruff format --check .`, `ruff check .`, `mypy src api_worker.py` and
  `mypy --strict --follow-imports=silent` on the three P5 modules all pass.
- The full suite was not rerun. Only P5's own modules, migration and tests
  changed.
