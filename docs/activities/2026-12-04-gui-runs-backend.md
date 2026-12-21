# GUI run queue and backend launcher

## F519 — VERIFIED — GUI run writes cover the three remaining API routes

The GUI reviews the selected operators, shop preview, mode, area, cap, batch
context and recovery inventory before the owner confirms a live request.
The Axum fixture exercises validation, dismissal, creation, lost response,
exact replay, skipped operators, single-operator batch queueing and the
cancellation race. The API's explicit operator list is atomic. The
server-wide scope can queue eligible operators and report skips. The
OpenAPI drift test compares the complete set of route/method pairs.

The pending marker is local to the API origin. It records that an outcome
needs review across app restarts. The replay body and key are retained in
memory for the current session. [User guide](../guides/gui-user-guide.md)

## F520 — VERIFIED — Windows starts and stops the backend from its checkout

The shutdown behavior below describes the December 4 rehearsal revision.
The worker now stops at a customer boundary.
[Review follow-up](2026-12-05-gui-shutdown-review.md)

The launcher runs the locked uv environment in the selected backend
checkout. Its local stop request works without a visible Windows console.
The worker stops claiming new work and lets an in-flight group settle for
up to 35 seconds before the GUI force-stops the process tree. An interrupted
run becomes Needs review on restart. The Windows fixture covers health,
external-listener detection, graceful and forced stops and backend output.
The Python fixture covers log rotation and graceful stop of both children.

At `a8f9bc5`, the launcher started the API and the worker against an
allow-listed disposable PostgreSQL database at `127.0.0.1:55432`. It
reached healthy on its isolated API port and refused a second launch on
that port. The GUI controller sent the reviewed two-operator
`POST /v1/runs` and received `202`. Both runs reached **Completed**,
and the dummy shop ledger had one receipt per operator. The harness
limited Firefox to the dummy shop and substituted the puzzle result only
after the fixture's local submission marker appeared. The app's real
sale-confirmation read and worker persistence still ran.

The launcher exited with code 0 through the stop-file path. The harness
removed its passfile, database and roles, then stopped PostgreSQL and
confirmed the port was unreachable. The evidence JSON records the clean
source revision, executable SHA-256 and all seven check results.

## Verification

- Base revision `051414e`. Implementation and rehearsal source
  `a8f9bc5`. Rust checks run from `gui/`.
- `cargo fmt --check`, `cargo clippy --locked --all-targets -- -D warnings`
  in the default, `bench` and `fixture` configurations, and
  `cargo build --locked --release` passed. `cargo test --locked` reported
  110 passed and 5 ignored. The release build produces
  `gui/target/release/taskbot-gui.exe` from the repository root.
- Python checks use dotenv disabled and a scratch local application-data
  directory. Ruff formatting, Ruff lint and mypy passed. The focused
  launcher and supervisor tests reported 10 passed.
- The default Python suite at `051414e` reported 1,793 passed and 108
  skipped. At `a8f9bc5` it reported 1,794 passed and 108 skipped.
  `scripts/compare_junit.py` reported one added passing launcher test,
  zero new failures or skips, zero vanished IDs and zero shared status
  changes. Its exit code was 1 for the added ID. The JUnit files and
  comparison are under `%TEMP%\taskbot-gui-runs-verification`.
- Isolated end-to-end command after the coordinator grants the cluster
  slot is `.\gui\rehearsal\run-api-rehearsal.ps1 -ClusterSlotConfirmed -RunQueue`.
  The rehearsal uses a dedicated port and never contacts port 8765. It runs
  the same uv command and launcher lifecycle against the synthetic shop and
  a disposable test database.
- Successful evidence is under `%TEMP%\taskbot-gui-runs-verification\rehearsal-a8f9bc5`.
  Earlier attempts exposed missing staged DB2 SQL and the missing synthetic
  puzzle result. The first attempt's two disposable roles were removed
  after verifying that attempt's database had been dropped.

## Owner question

Should a future release freeze the backend? That requires choosing how to
bundle Playwright browsers and the vision dependencies, where to read
configuration, how backend and browser updates are installed, and how
much additional download and disk size are acceptable.
