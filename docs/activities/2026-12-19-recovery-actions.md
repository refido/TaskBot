# Recovery after a stopped sale, 2026-12-19

Code revision `63602c2` on base `38c3469` from local forge. See [the previous handoff](../handoff/2026-12-17-handoff.md),
[Rekap settlement](../plans/2026-12-06-plan-rekap-settlement-continuation.md)
and [parity P5](../plans/2026-12-06-plan-cli-api-gui-parity.md).

## F778

Two operator outcomes on December 19 recorded a confirmation timeout with one
review event. The first recorded `dashboard_unusable`, `nothing_held` and
ambiguous search attribution. The second recorded `shop_signed_out` and
`session_lost`. Neither establishes whether the shop made the sale.

The run settlement read only deferred IDs. The final documented event could
remain active when dashboard recovery stopped the loop. The live settlement
now defers that documented event through the existing journal before listing
holds. An undocumented checkpoint stays untouched. A positive decision with
an empty review journal retains the dashboard stop as completed with errors.
An uncertain sale stays under review. Session loss still prevents a read.
There is no extra login, sale retry or automatic no-sale decision.

## Manual decisions

The previous GUI deliberately disabled every action and the API exposed
only reads. Migration 008 adds an optional worker queue. The worker checks
the event under the exclusive journal lease between runs. A local decision
and its audit share the journal transaction. The job, PostgreSQL hold and
journal use separate commits. A lost reply triggers job lookup. An interrupted
job requires inspection. Delivery can be retried for a recorded outcome.
Historical run status and the wider report corrections in
[MC1 to MC6](../plans/2026-12-06-plan-manual-correction-and-logging.md)
are outside this change.

## Verification

- The new syncer regression initially failed on the missing preparation step.
  The dashboard test then caught a missing stop reason after a successful
  settlement. The corrected browser tests use a loopback shop with mocked
  quota and application writers. The focused run including
  `test_rekap_in_run_settlement.py` passed 50 tests.
- `uv run --locked pytest -q` initially had 3923 passes, 244 skips and two
  failures in `test_api_switches.py`. Both assertions still listed only three
  optional features. After expanding the expected set, the rerun of
  `test_api_switches.py`, `test_api_openapi.py`, `test_recovery_review.py`,
  `test_rekap_settlement_syncer.py` and `test_account_runner.py` passed 142
  tests. The subsequent full suite passed 3931 tests with 249 skips.
  The PostgreSQL contracts below were run separately.
- `tests/harness/replay_external.ps1 -Mode golden` passed seven pairs and
  56 business file comparisons in `golden-recovery-19-154059` on the test host.
  Both `tests/harness/run.ps1` cases `api_db_settlement` and
  `api_input_settlement` passed. They exercise the automatic path.
- A separate run against an allow-listed disposable PostgreSQL database
  passed all 22 tests from `test_api_recovery_actions.py`,
  `test_settlement_normal_runs_postgres.py` and
  `test_rekap_settlement_run_postgres.py`. The new tests send HTTP requests
  over loopback and invoke the worker handler directly. They exercise
  verified sale, no sale, duplicate requests, invalid receipts, locked
  journals, interrupted delivery, drain and legacy no-sale without migration.
  The first guard against conflicting local settlements needed a fix to open
  existing deferred journals correctly. Both the corrected path and the
  legacy path passed. The test cluster was stopped after verification.
- `cargo test --locked` passed 348 tests with five ignored after updating the
  OpenAPI projection. Rustfmt, Clippy with warnings denied, the locked release
  build, Ruff checks and mypy passed. GUI tests use synthetic fixtures.
  The no-sale UI test checked one POST and the subsequent job GET against
  a loopback HTTP fixture. The ZIP manifest matched the clean GUI commit
  and the SHA-256 of the executable inside the archive.
- No live sale, live recovery, operational configuration change or production
  migration. See [activation](../guides/operator-api-guide.md#enable-recovery-actions)
  and [operator steps](../guides/gui-user-guide.md#recovery-review).
