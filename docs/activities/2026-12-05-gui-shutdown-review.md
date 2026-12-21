# GUI shutdown and run queue review follow-up

Follow-up to the review of `2888484` on `refido/gui-runs-backend`.
The comparison base is Forge `051414e`.

## F521 — VERIFIED — Stopping active work requests confirmation

The monitor reads queued work before running work to observe either side
of a claim during the check. Stop requests a second confirmation if the
monitor sees queued or running work or cannot establish activity. Close
rechecks activity before stopping and leaves a backend with active work
running.

The Rust tests exercise the monitor against the fixture backend and drive
the actual Stop button through the confirmation. They check the stop file
before and after confirmation. The tests failed with each of the
review's R5, R6, R7 and R14 mutations in isolation.

## F522 — VERIFIED — The worker stops between customers

The supervisor passes its stop file to the executor. Each operator checks
it before the next customer, after the previous customer's outcome and
reporting path finished. An unconfirmed sale still takes precedence and
requires review. A run cut short at the boundary uses the existing
`completed_with_errors` status with `stopped_by_owner`. Unprocessed
batch items return to pending with their attempts unchanged.

The launcher displays the three-minute countdown from the stop request.
The executor test creates the stop file during submission and verifies
one confirmed sale, one recorded outcome and delivery, and an untouched
second customer. The API stop watcher and the supervisor's claim guards
have direct tests. These tests use mocked database I/O and synthetic
customers. Each of the review's P1, P2 and P3 mutations failed its
corresponding test.

### Isolated launcher rehearsal

Both cases passed on a clean `1aac2e2` using the production launcher,
the loopback dummy shop and disposable databases on
`127.0.0.1:55432`. Each case used a different isolated API port.

- **Normal database-queue run.** The GUI queued two operators. Both
  reached **Completed**, with one dummy-shop receipt each. The launcher
  stopped the backend gracefully. Reproduce with
  `.\gui\rehearsal\run-api-rehearsal.ps1 -ClusterSlotConfirmed -RunQueue`
  in an approved test-cluster turn.
- **Stop during two active sales.** The GUI queued three batch customers
  per operator. The fixture held both first sale submissions open until
  the monitor requested a second confirmation and wrote the stop file
  after confirmation. Both sales then completed. Before the following
  run, the independent shop ledger and PostgreSQL receipt table showed
  exactly one sale per operator. The ledger contained exactly two customer
  lookups and two submissions at that boundary.
- **Restart and continue.** The launcher restarted the backend and both
  stopped runs still reported `completed_with_errors` with
  `stopped_by_owner`. Each batch had one completed item and two pending
  items with zero attempts. The recovery inventory was complete and empty
  of quota events and interrupted runs. The GUI queued both operators
  again. The remaining four customers completed, leaving six distinct,
  matching shop and database receipts across the two runs. The final
  recovery inventory was clear, and the launcher stopped gracefully.

Each harness removed its disposable database, roles and passfile.
PostgreSQL stopped cleanly and its test port was unreachable after both
cases. The fixture solver only substituted the puzzle result, so the
worker still read the sale confirmation and persisted the receipt. For
the stop case, test-only Rust overlays and the barrier driver were saved
in scratch. The production source was archived from `1aac2e2`.

Evidence files and the temporary stop-case harness are under
`%TEMP%\taskbot-gui-stop-boundary-normal-1aac2e2` and
`%TEMP%\taskbot-gui-stop-boundary-mid-1aac2e2`. The JSON files include
the tested commit, executable hash, phase checks and cluster cleanup.

## F523 — VERIFIED — Queue review replay and cancel regressions

The fixture tests prove that changing the shop after review prevents
submission until confirmation is repeated. They also prove that a 5xx
retains the exact request, including when a replay is interrupted by Lock
and the owner unlocks at the same origin. The in-memory request clears on
origin change. The pending marker on disk contains neither body nor key.
The UI exposes cancellation only while queued. The tests failed with the
review's R12, R3b and R9 mutations in isolation.

## Verification

- Tested source revision `b6c38d1`.
- Rust checks run from `gui/`. `cargo fmt --check`,
  `cargo clippy --locked --all-targets -- -D warnings` in the default,
  `bench` and `fixture` configurations, and `cargo test --locked` passed.
  The Rust suite reported 116 passed and 5 ignored.
- Python checks use dotenv disabled and scratch local app data. The
  Ruff format and lint checks and mypy passed. The focused run reported
  91 passed and 19 skipped across `test_backend_launcher.py`,
  `test_dedupe_supervisor.py`, `test_transaction_processor.py` and
  `test_api_app_store_postgres.py`.
- The default Python suite reported 1,793 passed and 108 skipped at
  Forge `051414e`, and 1,800 passed and 108 skipped at `b6c38d1`.
  `scripts/compare_junit.py` reported seven added passing IDs and zero
  vanished IDs, new failures, new skips or shared status changes. Its
  exit code was 1 for the additions. JUnit, comparison and mutation logs
  are under `%TEMP%\taskbot-gui-stop-review`.
- The owner workflow is documented in the
  [GUI guide](../guides/gui-user-guide.md#start-and-stop-the-backend).
