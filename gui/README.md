# TaskBot GUI

TaskBot GUI is a Windows-first desktop client for the TaskBot loopback API.
Phase 3 adds settings and operator editing, credential replacement, and batch
intake and deletion. Run details and reports remain read-only.

## Build and test

Run these commands from this directory with the Windows MSVC Rust toolchain.

```powershell
cargo fmt --check
cargo clippy --all-targets --locked -- -D warnings
cargo clippy --all-targets --locked --features bench -- -D warnings
cargo clippy --all-targets --locked --features fixture -- -D warnings
cargo test --locked
cargo build --release --locked
```

Lint the GUI Markdown from the repository root.

```powershell
npm exec --offline -- markdownlint-cli2 'gui/**/*.md'
```

## Run with the standalone fixture

Start the fixture and use the origin it prints.

```powershell
cargo run --locked --release --features fixture --bin taskbot-fixture -- read_only 0
```

The fixture binds to `127.0.0.1`. Port `0` selects an ephemeral port. The
fixture excludes port `8765`. Use `populated`, `empty`, `db_down`,
`dependency_down`, `api_slow`, `large` or `read_only` to try different
scenarios. The default desktop build excludes the fixture and its bearer token.
Use `lost_batch_reply`, `batch_validation`, `batch_body_limit` and
`batch_in_use` to exercise write recovery.
Use `customer_empty`, `customer_raw` and `preview_unavailable` to exercise the
customer screens. The populated fixture has 125 customers. To exercise an
unsupported table, select `operator_03`.

For deduplication, use `dedupe_succeeded`, `dedupe_queued` (then cancel),
`dedupe_not_installed`, `dedupe_expired`, `dedupe_stale`, `dedupe_reveal`,
`dedupe_raw_despite_mask`, or `dedupe_lost_confirmation`. Use
`dedupe_refused_journal_events_outstanding` for the outstanding-folder count.
The fixture accepts the other supported job refusal codes after the same
`dedupe_refused_` prefix.
Use `dedupe_plain_not_found`, `dedupe_plan_allocation_mismatch`,
`dedupe_plan_too_long`, and `dedupe_confirmation_refused` to exercise
compatibility and request guards.

In another window, set the printed origin and launch the GUI.

```powershell
$env:TASKBOT_GUI_API_ORIGIN = 'http://127.0.0.1:49152' # Replace with the printed origin.
cargo run --locked --release --bin taskbot-gui
```

Unlock with the fixed synthetic token `taskbot-synthetic-fixture-bearer-v1`.
Use synthetic input only. The origin override selects a session-only mode with
desktop preferences and credential storage disabled.

## Connection and security

Set the API origin on the unlock screen or in Settings. The initial default
is `http://127.0.0.1:8765`. Accepted origins use HTTP or HTTPS and the literal
hosts `127.0.0.1`, `[::1]` or `localhost`, optionally with a port. Enter the
origin without a trailing slash. The client pins `localhost` to loopback and
disables proxies and redirects.

**Remember on this PC** saves a token after a protected API read succeeds.
**Use saved token** loads it into the current session. **Forget token** removes
the entry for the current origin. Lock, token rejection and origin changes
clear in-memory credentials and data from the previous session. The ordinary
preferences file at `%APPDATA%\TaskBot GUI\preferences.json` stores the origin,
theme and nav state.

The credential adapter uses the pinned `windows-sys` bindings already used by
the benchmark. Calling Credential Manager directly lets it select Generic
type, Local persistence and a canonical origin target in the current Windows
user's credential set. It also lets the adapter wipe the read and write
buffers it owns. Routine tests use an in-memory vault. The single ignored
Windows round-trip uses a unique synthetic target and deletes it.

TaskBot zeroizes owned token and paste buffers. Copies in the Windows
clipboard, egui paste event, the clipboard line-ending comparison and the
reqwest bearer header are outside that zeroization guarantee. Report customer
numbers start masked, and the paste preview is masked while privacy mode is on.
The preview preserves separators and lengths. The report table displays numbers,
status and duration. The transport excludes report names and raw error text.

The client distinguishes request timeouts, unreachable API, database outages
and other service dependencies. Writes use a 60-second request deadline to
give a 1 MiB, 50,000-entry intake time for classification and database work.
The transport performs no automatic resend. Credential drafts and the owned
credential command fields are cleared on exit. HTTP serialization and platform
input can briefly hold extra copies. The credential email is visible to
assistive technology and can be held in egui's text layout cache. The PIN
field is obscured.

## Confirming edits and batch intake

Open **Edit settings**, preview the changed fields, and use **Save settings**. The four
[wait times](../docs/guides/operator-api-guide.md#wait-times) show their default, suggestion and
maximum; an invalid one is saved as the default, with a warning before and after saving.
On a version conflict, compare the server and draft side by side, use
**Reapply changed fields**, then preview and save explicitly. Database-queue
enablement remains read-only. **Settings history rows** chooses how many
changes to load (server default 50, up to 1000) for the unlocked session. On
Operators, create or edit a record, open
**Set credentials** for a separate credential change, or confirm removal.
The API reports removal or deactivation.

The paste surface requires an active operator and an explicit review of that
operator's open batches before submission. The review applies to the current
session. Lock or restart clears the draft, the review and any pending key.
When a reply is lost during the same session, **Check / resubmit same request**
resends the original operator, key and bytes after a fresh read. After Lock
or restart, inspect the existing open batches before making a new submission.
Use a separate confirmation to delete a batch.

## Read-only coverage

The dashboard reads up to 100 open batches and adds a plus sign at the limit.
It displays the latest submitted run for each operator. The day card scans
one page of up to 100 runs and uses their WIB end dates and per-run report
totals. Failed and cancelled runs are included. A run cancelled before it
started contributes known zero items. The card shows **Partial** when the
history fills, IDs repeat or report totals are unavailable. Finished totals
are cached in memory for the session with a bounded cache.

The app polls active runs every three seconds and historical views every
ten seconds. Routine polls pause when minimized or hidden. Outages retain
the current snapshot, display the last check and back off from two to
64 seconds. An in-flight request also leaves the snapshot stale after two
poll intervals have elapsed since the last success.

The Batches page supports status filters, item state and skip-reason filters,
and pagination. Finished batches retain summary counts after item removal.
The paste surface checks comma-separated positions, Unicode character count
and the exact serialized JSON byte count. It uses the current API batch size
when known and labels the fallback of 50,000 entries as the default. The
other limits are 900,000 characters and 1 MiB of JSON.

Run details keep only the selected report in memory. Load report rows
explicitly. The Help page opens local Markdown files from a checkout.
**API documentation** and **API schema** open the running backend's
`/v1/docs` and `/v1/openapi.json` in the browser when `TASKBOT_API_DOCS` is
on.

**Started outside the API** is a read-only tab on Runs for runs started with
`main.py` (counts and statuses only). It appears only after the backend has
answered that it has the route (`TASKBOT_API_STANDALONE_RUNS=1`). A failed
check (backend not reachable yet, a 401, a crashed check) keeps the tab hidden
until the next lock and unlock; a 404 while the tab is open closes it.

The **Diagnostics** card on Settings shows the logging levels the backend
read at start (`GET /v1/diagnostics/logging`, read-only). It is hidden while
the backend answers 404 (`TASKBOT_API_DIAGNOSTICS` off); a failed read stays
on the card until the next lock and unlock. In the fixture, use
`diagnostics_default`, `diagnostics_configured`, `diagnostics_unrecognized`,
`diagnostics_hidden` or `diagnostics_broken`; every other scenario answers
404, like a backend with the switch off.

**Administration** on Settings and **Re-sync report** on an ended run ask the worker
for database maintenance. The GUI asks once per unlock whether the backend has it.
With `TASKBOT_API_DB_MAINTENANCE` off, Settings says so and a run shows nothing new.
In the fixture, `populated` finishes each request. Use `maintenance_off`,
`maintenance_not_installed`, `maintenance_queued`, `maintenance_lost_reply`,
`maintenance_masked` or `maintenance_refused` for the other answers.

**Shop tools** exports an operator's shop session after the owner's confirmation
([guide](../docs/guides/gui-user-guide.md#shop-tools)). The page asks once per unlock whether the
backend has it. The API sends no path: **Open folder** makes it from the export's name, refuses links, and
appears only beside a local launcher. In the fixture the passphrase is `synthetic owner phrase`, and
`populated` finishes each export. Use `session_export_off`, `session_export_queued`,
`session_export_failed` or `session_export_in_use`, and for the dialog `owner_action_off`,
`owner_action_not_installed`, `owner_action_locked`, `owner_action_lost_reply` or `owner_action_busy`.

The same page starts a Rekap capture, with an optional search for one customer number. The number is masked
and has no undo, and another page, Lock or a hidden window wipes it. Use `rekap_capture_off`,
`rekap_capture_queued`, `rekap_capture_incomplete`, `rekap_capture_leak`, `rekap_capture_failed` or
`rekap_capture_no_worker`.

Queue preview and Daily list read customer rows on entry, on a filter or page
change, or when refreshed. While the current API settings allow raw customer numbers,
the switch that shows full customer numbers reveals them temporarily. Entry and refresh start masked.
Lock, navigation and filter changes clear the reveal. The model drops customer
rows when you leave either screen. Customer rows and reveal preferences are
never written to disk. [GUI user guide](../docs/guides/gui-user-guide.md)

When the backend runs with `TASKBOT_API_DB2_PREVIEW=1`, Queue preview has a
second tab, **DB2 preview**: the database queue's customer selection for either
area, with a manual-list comparison and a same-day comparison. It is read-only.
With the switch off the tab is not shown and one line on Queue preview names the
switch. The desktop asks the backend once per unlock whether the route exists.

The **Setup** page is a read-only first-run checklist that opens the screen
for each step; see
[GUI first run](../docs/guides/gui-first-run.md).

### Privacy mode

`src/features/privacy` holds one answer for the whole window: may a page show full
customer numbers without its own reveal? It is on at start and lives in memory only.
A page passes the settings version its numbers were read under to `Privacy::gate` and
draws what the returned `Gate` says:

- `Manual` while the mode is on: the page keeps its own reveal control.
- `Shown` only when `GET /v1/settings` said within the last 20 seconds that masking is
  off, under the same settings version, and the page is current.
- `Hidden` with a reason in every other case.

`Controller::conceal` turns the mode on and forgets every revealed number. Lock, a
hidden or minimized window, a new origin and a rejected token all end there or clear
more. `src/window.rs` hears in the window's own messages that it left the view, however
short, and lets it draw once without numbers before it is back. If that cannot be set up,
`Privacy::window_unwatched` closes every reveal until TaskBot restarts. A page that starts to show customer numbers must use the gate, `privacy::view::line`
and, if it keeps numbers in memory, `Controller::drop_numbers`.
[Which places follow it](../docs/activities/2026-12-24-gui-number-privacy-mode.md#which-places-follow-the-mode)

## Package and verify

Run from this directory on Windows.

```powershell
$zip = .\package\package.ps1
cargo build --release --locked --features fixture --bin taskbot-fixture
$fixture = '.\target\release\taskbot-fixture.exe'
.\package\smoke.ps1 -Zip $zip.FullName -PreviousZip 'C:\scratch\previous.zip' -FixtureExecutable $fixture
```

The unsigned portable ZIP contains the release executable, the README, and a
manifest with the commit and executable SHA-256.
The smoke test extracts into a scratch directory, checks signed-out startup
and authenticated startup against the standalone fixture. It samples
process-specific TCP connections, removes the installation and launches a
distinct previous ZIP. Signing and MSIX remain open.

## Rehearse against the isolated test API

Run from this directory only after the coordinator grants the shared test
cluster slot. The checkout and its ancestors must be free of operational
dotenv files. From the repository root, provision the existing synthetic
PG18 harness and use `uv sync --locked` to prepare `.venv` beforehand.

```powershell
.\rehearsal\run-api-rehearsal.ps1 -ClusterSlotConfirmed
```

The launcher requires the stopped loopback test cluster, builds the ignored
Rust API test, discovers the executable from Cargo's JSON output and checks
the destination before creating one disposable database and one API role. It
starts the API on a non-default loopback port, checks cleanup and stops the
cluster. The scratch JSON records the Git commit, clean-tree flag, executable
SHA-256, observed step outcomes and verified cluster shutdown. The rehearsal
runs only the API.

The Recovery page has its own case with the API, the recovery journals and the
worker's recovery handler. It needs the running test cluster and a checkout
without a dotenv file. From the repository root:

```powershell
$artifact = Join-Path $env:LOCALAPPDATA "TaskBot\phase1-pg18\verification\gui-recovery-$(Get-Date -Format yyyyMMdd-HHmmss)"
.\tests\harness\run.ps1 -Case gui_recovery -Artifact $artifact
```

It builds into this checkout's own `gui/target` and fails unless every test ran.
[What it covers](../docs/activities/2026-12-24-gui-recovery-real-api.md)

## Benchmark

Run from this directory in a Windows desktop session.

```powershell
.\bench\measure.ps1 -Launches 10 -SettleSeconds 5 -IncludeLargeReport
```

The script measures the `bench` executable against the standalone populated
fixture. Its **warm-launch** timing uses a fresh GUI process with a warm
filesystem cache. It alternates the shell and dashboard order per pair, waits
300 ms after each process exits, and reports the shell marker in both modes.
The large report uses a separate fixture group. The script records working
set, lifetime peak working set, private bytes (commit), sampled private
working-set maxima and separate GPU samples. The
maximum paste goes through the same egui paste event path as the desktop.
Transfer from the Windows clipboard is outside the measurement. Results and
size totals are written to JSON and Markdown under a temporary directory.
The optional large-report mode loads 50,000 rows from the `large` fixture.
Each launch gets an empty profile under the output directory, so the saved
settings and the backend folder of this Windows account are not read.
Private working-set maxima use the highest native process page-list sample
in each action and settle window. These are lower bounds and may miss
transient peaks. Memory thresholds remain under owner review.

Three other starts are measured by
[`deployment_measurements.py`](../tests/harness/deployment_measurements.py): a new
file, a known file that Windows reads from the disk, and a relaunch. None of
them is a restart of the PC. Run it from the repository root, with the backend's
[package](../scripts/backend_package/INSTRUCTIONS.md) and a folder that does not exist yet:

```powershell
uv run --locked python tests/harness/deployment_measurements.py <new folder> <package ZIP> --parts starts
```

[Results and limits, 2026-12-25](../docs/activities/2026-12-25-deployment-measurements.md)

The **first start after a restart of the PC is UNVERIFIED**. For a manual measurement, build
the benchmark and fixture in advance. Reboot Windows and use the first
TaskBot GUI process after boot. Start the existing fixture first for a
dashboard sample, use a new marker path and record
`[Diagnostics.Stopwatch]::GetTimestamp()` immediately before launching the
benchmark executable. Subtract that value from the marker ticks and divide
by `[Diagnostics.Stopwatch]::Frequency`. Reboot between samples and record
which cache conditions and startup services were present.

On Windows, the `bench` feature recognizes `TASKBOT_GUI_BENCH_MARKERS`.
Automatic unlock requires `TASKBOT_GUI_BENCH_TOKEN` to equal the fixed
synthetic fixture token and the origin to use literal IPv4 loopback on a
non-default port. The script sets `TASKBOT_GUI_BENCH_PASTE_SIGNAL` to a
scratch path to trigger the large paste.

## Package layout and contract

The package contains private model, controller, view, transport and Serde
modules. Views read model state and borrow scoped draft inputs. The
synchronous controller owns state transitions and polling. The Tokio runtime
handles HTTP through bounded channels. The optional fixture binary and
in-process tests share Axum handlers.

The contract projection covers phases 1–3, customer views, recovery review
and deduplication.
Run mutations remain outside desktop scope. Hand-written Serde DTOs cover
OpenAPI 3.1 nullable fields and preserve quoted ETags and relative Location
headers. After an approved contract change, update the client, regenerate the
projection and review the diff.

```powershell
cargo test --locked regenerate_api_contract_projection -- --ignored
git diff -- contract-projection.txt
cargo test --locked
```
