# Live run summary

Base revision `ba3161c`, worktree branch `refido/run-summary`. The implementation is
`69aa448`, with test-fixture repairs in `a119606`.

## F320 · VERIFIED · A Windows reader can share the in-place snapshot

The report writer opens `summary.json` for truncation and rewrite. The API reads the
bytes with a shared handle, closes it, then parses. It makes up to three attempts with
20 ms between attempts. A known run with no complete snapshot returns
`409 run_summary_not_ready`.

The contract test tries every proper byte prefix of a writer-shaped JSON object,
including an incomplete UTF-8 character. A rename during the deliberately
interleaved parser call proves the read handle has already closed on Windows. The
Windows test also overlaps an open read handle with an actual `FileWriter.write_json`
call, then runs 100 rewrites with three concurrent readers.
[Reader](../../src/api/run_summary.py) · [Contract tests](../../tests/contract/test_api_run_summary.py)

## F321 · VERIFIED · Summary routes expose reason codes and current masking

The existing redactor hid the email and masked the number in the synthetic shop
message. It left the name-like field visible. The summary emits fixed reason codes
with counts and groups unclassified text. The aggregate includes only typed metrics
and code keys. The customer route accepts a group and an offset with a maximum page
size of 100. It reads the current masking setting and version together, preserves
artifact masking and omits values outside the customer-number format.

Both bearer-token routes return strong SHA-256 ETags of the serialized response.
The HTTP tests cover unauthorized requests, missing and partial snapshots, an older
format, masking changes, 304, the final state and per-operator non-final totals
while a run is still marked running.
[API guide](../guides/operator-api-guide.md#live-run-summary) · [OpenAPI](../api/openapi.json)

## F322 · VERIFIED · The worker starts the live link alongside account startup

The worker writes running metadata and then starts one background link transaction
for the selected running, unlinked API runs. The connection uses a two-second
libpq timeout. The transaction uses a 100 ms lock timeout and 250 ms limits for
statements and idle time inside the transaction. The account workflow proceeds
independently of the attempt. The finish
transaction records the final report ID and outcome. A supervisor interruption
keeps any existing link and sets
`needs_review`. Legacy totals remain partial for an active or interrupted run.
The items endpoint can return the complete lines written so far.
Before the first sale, the added work is one thread start. C measured 0.25 to
0.31 ms in simulation. The 2 s connect, 100 ms lock, and 250 ms statement limits
run on that other thread. A connection that goes silent after connecting can
keep the thread until the process exits without holding up a sale.
[Worker](../../api_worker.py) · [Link predicate](../../src/database/app_store/run_store.py)

The `api_db_inside` case verified the completed summary against the seeded
queue. The supervisor crash case checked that the worker left a readable,
linked summary tagged `needs_review` and that recovery did not replay the sale.
[Database queue case](../../tests/harness/database_cases.py) · [Supervisor case](../../tests/harness/api_runner.py)

## F323 · VERIFIED · The GUI polls open running summaries and drops closed customer pages

The GUI polls while the run is open and the window is visible, then tries up to
three final reads, stopping on the first success or unchanged response. An
unchanged response keeps the current snapshot.
A temporary failure keeps the last successful aggregate visible and marks it
stale. Outcome lists load on selection in pages of 50. Closing the list, paging,
Lock and navigation clear reveal. Open customer pages continue to check the
settings version every three seconds after the run ends and clear reveal
when it changes.
[GUI guide](../guides/gui-user-guide.md#runs-and-reports) · [Desktop tests](../../gui/src/read_tests.rs)

## Verification

Focused Python contract and OpenAPI tests passed. The Forge baseline used
`python -m pytest` from an isolated export with a scratch `LOCALAPPDATA` and an
explicit `PLAYWRIGHT_BROWSERS_PATH`. The first baseline attempt inherited the
scratch browser lookup and failed to find Chromium. The corrected baseline had
1,558 passes and 43 skips.

The first implementation run had two failures and no missing IDs. The worker unit
test needed a transaction fixture for the new early link. The HTTP test needed to
reuse the suite's Playwright fixture. Before and after the repair, the worker test
requires exit 0 and compares the full inside and outside account arguments,
including the inside limit and outside sales context. The new mock cursor also
checks that the worker links both API run IDs to the shared report ID before
either account starts. Eight focused Python checks passed after the repairs.

The fresh default run at `a119606` had 1,561 passes and 43 skips. JUnit
comparison preserved all 1,601 Forge IDs and their outcomes and added the
three expected passing summary tests. The stock comparison command exits 1
when IDs are added. A separate equality check against the full original ID
set and the three expected additions passed.

The isolated PostgreSQL follow-up passed all 63 selected tests, including
all 43 IDs that the default suite skipped. The application and DB1 group had
53 passes, receipt delivery had five and customer views had five. The test
database and role inventory matched before and after the opt-in cases.

On the isolated loopback test cluster, `tests/harness/run.ps1` passed
`api_db_inside`, `api_direct` and `api_crash`. The first direct attempt
recorded a failed execution with successful persistence. C found that Firefox
interrupted its first navigation with a second navigation to the same URL
before login. The account had started and the link had returned. The same error
occurred on 2026-11-28. The direct retry passed on the same revision. The cause
of the second navigation remains unverified.
C subsequently ran `api_direct` eight times on `61cb269` and eight times on
`ba3161c`. All 16 passed.

`tests/harness/replay_external.ps1 -Mode golden` passed the blocking gate.
Seven pairs and 56 business-file byte comparisons passed. Both operator
tables and diagnostic signatures matched. Recovery moved quota, receipts and
pending rows from `[2, 0, 1]` to `[3, 1, 0]`, and a second drain was identical.
The artifact roots under `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification`
are `run-summary-a67f28c9ac` and `run-summary-b9c43ed425`. The cluster was stopped
with `pg_ctl -m fast -w stop`, and loopback readiness confirmed no response.

Four deliberate source mutations each produced a targeted test failure. The retry
test caught one-attempt reads. The HTTP lifecycle test caught ignored
`If-None-Match`, bypassed customer masking and a lost terminal state. Each source
file was restored immediately after its mutation.

The GUI test run had 61 passes and 3 existing opt-in tests ignored. The
contract projection was regenerated explicitly. The Windows Credential
Manager round-trip and separate GUI API rehearsal remain opt-in. Clippy
passed with default, `bench` and `fixture` features. Ruff format, Ruff check,
mypy, Cargo format and Markdown lint passed. The default and `bench` release
builds passed.

### Review follow-up

- The worker test keeps the exact account mapping and exit assertions. It now
  checks byte-identical `run_meta.json` and identical finish arguments across
  a baseline with the display write disabled and the raising, hanging and
  PostgreSQL lock-timeout cases. The lock case also compares persisted outcomes.
- Python mutations P2, P7, P9, P10, R1, R2, T2 and E2 each failed a targeted
  assertion. The cases cover current masking, reason codes, report identity and
  containment, interrupted totals, and the settings version in the page ETag.
- GUI mutations G1, G5, G6, G7, G8, G11, G12 and G14 each failed a targeted
  assertion. AccessKit verifies that raw numbers are absent before reveal,
  present after it, and hidden again when stale. Collapsing the list drops
  the selected page.
- The GUI run passed 65 tests with the three original opt-ins ignored. Cargo
  format, default, bench and fixture Clippy, and the default release build passed.
- The follow-up covers wrong-run pages, masking and keyboard focus during a
  recheck, hidden windows, and attempts to reveal an unconfirmed page. The
  worker tests cover the short connection timeout, daemon setting, and thread
  startup failure. The reader tests cover the exact 8 MiB boundary and growth
  after inspecting file size.
- The crash harness waits up to four seconds for the asynchronous link call to
  return after the synthetic confirmation and before the forced exit. It still
  requires the interrupted run to have the report ID in the database.

### Verification at acdab19

- The serial default run passed 1,567 tests and skipped 45. The JUnit comparison
  against `ba3161c` preserved all 1,601 existing IDs and outcomes. Nine new IDs
  passed by default and two require opt-in PostgreSQL.
- All 69 selected PostgreSQL-suite tests passed, including all 45 opted-out
  default IDs. The held-row case ran both accounts while the display link
  timed out with `LockNotAvailable`. Its final report metadata bytes, finish
  arguments, and persisted outcome matched the baseline apart from the
  database-assigned completion timestamp. The L3, L4 and L5
  predicate mutations each failed the PostgreSQL test, and the opt-in database
  and role inventory matched before and after the checks.
- `tests/harness/run.ps1` passed `api_db_inside`, `api_direct` and `api_crash`
  on their first attempts at this revision. Firefox showed no interrupted
  navigation in the direct worker log.
- The blocking `tests/harness/replay_external.ps1 -Mode golden` passed all seven
  pairs and 56 raw business-file comparisons. With the display link deliberately
  disabled, the crash worker reached the confirmation, waited until the deadline
  and exited 78. The harness failed on the unchanged report-link assertion.
  The original source bytes were restored.
- The evidence is in `run-summary-review-df8f88414e` under
  `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification`. The five databases with
  unverified ownership were left alone. Fast stop succeeded, `pg_ctl status`
  confirmed no server running, and `pg_isready` reported no response.
- The GUI suite passed 66 tests with three original opt-ins ignored. Ruff,
  mypy, Markdown lint, Cargo format and Clippy with default, bench and
  fixture features passed. The default release build passed.

## Measurements

One minute on Windows with the original feature's native release GUI polling a
5,000-customer file.
This used the actual loopback HTTP routes and file reader with an in-memory run
lookup. Working sets were sampled once per second.

- Polls, 20. HTTP 200, 1. HTTP 304, 19.
- Response body bytes, 791 for 200 and 0 for 304.
- API time in milliseconds, 3.461 for 200, 3.311 median for 304 and 3.312 overall median.
- Private working set in bytes, 33,206,272 median and 35,733,504 maximum.
- Total working set in bytes, 110,743,552 median (105.6 MiB) and 113,254,400 maximum (108.0 MiB).

C measured 0.032 s to read and group 5.4 MB and 0.119 s for 27 MB.
The live reader caps snapshots at 8 MiB. It checks the open file size and
reads at most one byte beyond the cap to detect growth during the read.

## Live installation

After integration and owner acceptance, let active runs finish and restart the
API and worker from the deployed revision. Build or install the updated GUI
against the same API revision. The change requires no schema migration or new
configuration. Runs already linked can use their existing summaries.

Regenerate `docs/api/openapi.json` from the integrated API before running the
GUI contract projection check if another branch also changes the route contract.
