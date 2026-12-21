# T5 worker and database harness

Base product revision `5f8c3c1`. The harness runs explicitly outside the default suite. The
Phase 1 external golden master remains blocking. A7 and DB6 owner evidence is independent.
[Migration plan](../plans/2026-11-29-plan-playwright-test-migration.md#phases-with-proof-and-rollback)

## Safety and limits

The PowerShell launcher clears inherited variables and admits only system values and the
Phase 1 fixture bootstrap. The worker, API, and CLI receive isolated environments with
dotenv disabled. The Python startup guard verifies dotenv paths without opening them
and rejects operational dotenv access through an audit hook.

The harness serves the product ASGI app and controller context via Uvicorn on a test-owned
socket bound to `127.0.0.1:0`. It verifies the bound port and every HTTP destination before
connecting, rejects port 8765, and makes direct requests without proxies or redirects.
Each run uses a new bearer token and Fernet key. The API runs under a unique
`taskbot_test_api_<hex>` login with the product grants. Schema and grants target only the
verified disposable database. The bounded passfile is removed in the cleanup path and the
database is dropped before its API login. No cluster stop is needed.

The supervisor executes `api_worker.py` with no arguments. The harness intercepts only its
child launch to prepend the isolation bootstrap and use a scratch working directory.
It forwards the actual claimed IDs and product-generated environment. The supervisor's
claim, retention, wait and recovery logic run normally. CLI and worker roles share the
scratch `LOCALAPPDATA` journal within their scenario. The API and all child reports are
scoped to verification scratch. Firefox allows requests only to the exact dummy-shop
origin, disables WebSockets and service workers and must abort an external probe in each
created context. The worker lease observation calls the original lease function before
recording its result. The crash is injected immediately after the real journal confirmation
returns, by terminating only that test child with exit 77.

## Supervisor loop

- `api_direct` submits a batch over HTTP, observes it queued, and runs the supervisor.
  It checks claim-time settings, exit 0, completed status, the drained batch and journal,
  and the sale in the shop ledger, database receipt and item report.
- `api_sequence` holds a real CLI lease and waits for the supervisor to observe it.
  The HTTP run stays queued until release. The stock-stop run records its first item,
  leaves the unvisited item pending and exits 0. A settings PATCH between runs changes
  masking, and the next run consumes only the unvisited customer. The suite checks both
  report values, order at the shop, the two distinct sales, and the drained journal.
- `api_crash` observes exit 77 and `needs_review/worker_stopped_during_run`. It reads one
  shop sale, no database receipt and a confirmed journal row at that point. A restarted
  supervisor with a fresh queued run drains that exact UUID to the database, stops before
  browser startup and reports `needs_review/previous_quota_recovered`. The recovery child
  exits 1 because its local report aggregates to `failed` after the deliberate early stop.

All artifacts are under `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification`. Use fresh paths.

```powershell
$v = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification"
foreach ($case in 'direct', 'crash', 'sequence') {
    foreach ($i in 1..3) {
        & ./tests/harness/run.ps1 -Case "api_$case" -Artifact "$v/t5-supervisor-$case-$i"
        if ($LASTEXITCODE -ne 0) { throw "Failed: $case $i" }
    }
}
```

Development failures are retained locally. `t5-dev-direct-1` reached the child, where the
CLI-only persistence fixture read `NIK_1` even with no fault armed. The supervisor correctly
strips inherited input keys. The bootstrap now enables that fixture only for its explicitly
selected faults. `t5-dev-crash-1` reached the confirmed cut point with journal state 2
(`confirm`), which the first check incorrectly treated as state 1 (`stage`).
`t5-dev-crash-2` reached the correct recovery run status but the harness waited for exit 0.
The test now checks the observed exit 1 alongside the product's HTTP and receipt outcomes.

## CLI and API parity

`api_parity` follows the paired seed, result readback, and receipt approach of
`api-a0a4-a632230/api_e2e.py`. The earlier `api_crash.py` provides the after-confirm
reference for the supervisor crash case. The archive remains untouched. Its API script
called controllers directly and started a child; the tracked pair submits through HTTP
and lets the supervisor claim the work. One synthetic customer number runs via API batch and via
the CLI's `NIK_1`. Each side gets its own identical quota seed and private journal.
Both use the same dummy-shop origin and stage the reports at the same absolute path
at different times, keeping the original bytes in each side's artifact folder.

The comparator checks initial quota seed, shop events and receipts, empty journals, all
operator and receipt row fields, completed status, exit 0, exact ordered diagnostic
signatures, and exact bytes for every business file. It excludes only each independently
generated receipt UUID from row equality and checks that it is UUIDv4. Raw database
snapshots keep those UUIDs and all timestamps.

```powershell
foreach ($i in 1..3) {
    & ./tests/harness/run.ps1 -Case api_parity -Artifact "$v/t5-parity-final-$i"
    if ($LASTEXITCODE -ne 0) { throw "Failed: parity $i" }
}
```

## Inside database queue

`api_db_inside` seeds two eligible inside customers and runs the DB2 preview as a
disposable SELECT-only reader. The equal-priority, equal-time candidates use the customer
number as the tie-breaker. The API worker's actual lookup order must match the preview.
The CLI runs the same ordered list on a separate identical quota seed, then compares
shop ledger, journal, all persisted sale fields except per-run UUIDs, and exact item
CSV and JSONL bytes. Report context and diagnostic files remain available from both paths.

`api_db_max` limits the offered order to one customer and checks that the omitted
customer's quota row is unchanged. `api_db_empty` completes with zero items and does
not create a browser context. `api_db_missing`, `api_db_writer`, and `api_db_writable`
cover the three invalid reader configurations, each with its specific pre-browser
diagnostic and no receipt. `api_db_unresolved` seeds an open quota event and verifies
the same journal row survives the pre-browser stop and produces no sale.

The preview login is unique per run, receives only SELECT on the two operator tables,
and has a separate passfile. The writable negative case grants UPDATE on the first
synthetic table expressly to test effective privilege rejection. The worker guard permits
only the named preview login and its exact read connection options. Both passfiles are
removed during cleanup, and both roles are verified absent after dropping the database.

```powershell
foreach ($case in 'inside', 'max', 'empty', 'missing', 'writer', 'writable', 'unresolved') {
    foreach ($i in 1..3) {
        & ./tests/harness/run.ps1 -Case "api_db_$case" -Artifact "$v/t5-inside-final-$case-$i"
        if ($LASTEXITCODE -ne 0) { throw "Failed: $case $i" }
    }
}
```

The first inside, max and unresolved attempts asserted the wrong direction for the
customer-number tie-breaker. The DB2 SQL orders by priority, time and ascending number.
The empty and missing-reader runs produced the expected product results, but `taskkill`
returned 255 during the first parallel cleanup. The harness now retries the owned process
tree and checks whether the child exited. The first CLI/API stability batch also overlapped
an import rename in this increment. Its second launch failed to import the renamed fixture.
Use a stable checkout for each run.

The first full inside loop caught a harness comparison error. It compared PostgreSQL
row tuples to lists loaded from the initial JSON snapshot. The raw row snapshots
confirmed that omitted fixture rows were unchanged. The comparator now uses lists
on both sides and still compares every field of an unselected fixture row. The first
list conversion still left Python datetime objects on one side. The final comparator
reads both persisted JSON snapshots so dates and row values use the same representation.

## Outside database queue

The outside scenarios use the same HTTP and supervisor path with `area: outside`.
They clear the inherited synthetic rows only in each newly created outside fixture
database and seed a named queue. The Phase 1 seed template is unchanged. The tracked
DB2 preview is executed with the SELECT-only role and retains each accepted position
or rejection reason. Shop lookups, receipts, quota changes and report items must match
the offered order.

- `api_db_outside_refused` adds an eligible inside customer. DB2 gives all outside
  candidates the inside-queue refusal reason and the worker never opens a browser.
- `api_db_outside_closed` sets `closed: true`. The reason changes to monthly closure
  and the worker never opens a browser.
- `api_db_outside_cap` starts from three inside and one outside confirmed sales.
  Two additional outside sales reach 50 percent. The third seeded candidate is
  rejected. The worker logs one projected-share warning at the 30 percent threshold.
- `api_db_outside_max` uses the same capacity with `max_items: 1`. The worker sells
  to the leading candidate only and logs the projected-share warning for that selection.

```powershell
foreach ($case in 'refused', 'closed', 'cap', 'max') {
    foreach ($i in 1..3) {
        & ./tests/harness/run.ps1 -Case "api_db_outside_$case" -Artifact "$v/t5-outside-final-$case-$i"
        if ($LASTEXITCODE -ne 0) { throw "Failed: outside $case $i" }
    }
}
```

The first outside probes stopped at preview. The inherited template's unrelated
synthetic rows also qualified as outside candidates and changed the fixture ranking.
The outside-only seed preparation removes those rows from the disposable copy before
adding the explicitly named case rows.
The first named-queue replay completed the expected product actions. Its row check
still compared native datetimes to serialized values, as in the inside attempts.
The final shared comparison reads both JSON snapshots.

## Source switch and run-all

- `api_db_switch_inflight` pauses the claimed child immediately before Firefox launch.
  The API holds a second database run queued while the first remains running. The
  HTTP settings PATCH cancels the queued run with `database_queue_disabled`, no start
  timestamp and no report. The running child then completes under its original
  settings version with exactly one sale and a drained journal.
- `api_db_switch_claim` prepares a queued database run, then writes the disabled
  flag directly in the disposable settings row. The public PATCH cancels queued
  work atomically, so the direct write is confined to constructing the stale fixture.
  The actual supervisor cancels it at claim with the same reason and no child,
  browser, report, journal or quota write.
- `api_run_all_input` posts an inline list to `POST /v1/runs` with the switch off.
  It verifies input mode, creation of the batch and the supervisor's sale and delivery.
- `api_db_run_all` posts `area: inside` and a limit to the same route with the switch on.
  It verifies database mode and no batch, then compares the actual selected sale and
  delivery with the leading customer from the isolated DB2 preview.

```powershell
foreach ($case in 'db_switch_inflight', 'db_switch_claim', 'run_all_input', 'db_run_all') {
    foreach ($i in 1..3) {
        & ./tests/harness/run.ps1 -Case "api_$case" -Artifact "$v/t5-switch-$case-$i"
        if ($LASTEXITCODE -ne 0) { throw "Failed: $case $i" }
    }
}
```

## Acceptance checks

**VERIFIED on the synthetic fixture.** The five implementation commits are
`efe875f` (supervisor), `cfac750` (CLI/API parity), `693c352` (inside),
`379baae` (outside), and `491f70b` (switch and run-all, including the shared
serialized-row comparison correction). Across them, 19 scenarios passed three
runs each. The final inside, outside, and switch scenarios used the corrected
comparator. The 57 artifact folders and their cleanup audit are indexed in
`t5-run-manifest.json` under verification.

**PARTIAL for comparison with archived API evidence.** The tracked CLI/HTTP pair
compares the same quota seed and workload on both current entry paths. The archived
API scripts serve as design references. They predate the new HTTP supervisor,
reader, outside-area and switch scenarios and supply no native verdict for them.
The DB2 preview, manual CLI, dummy ledger, report bytes and database readbacks
provide the comparisons described in each section. The synthetic results leave
live A7 and DB6 evidence and the decision to change the gate open.
[Test migration Q4](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-q4--when-should-the-repo-harness-become-the-gate)

**VERIFIED default suite.** All five JUnit comparisons against the fresh `5f8c3c1`
baseline exited 0. Each contained the same 1,583 passing IDs with zero failures,
errors, skips, added IDs or vanished IDs. The JUnit files and comparator logs are
retained beside the suite runner. The final implementation passed Ruff format and lint,
mypy in 317 source files and Markdown lint.

One early outside JUnit comparison read the placeholder XML while pytest was
still running. The comparison was repeated once the runner finished writing.
The default suite retains the existing Swagger CDN test from Q5. The loopback
guard applies to the T5 HTTP and dummy-shop processes and their worker children.

The recorded T5 origins and cleanup files identify each isolated socket, disposable
database and test login. The origin guard additionally rejected port 8765, HTTPS,
a non-loopback host and a URL with a path in a direct check without network I/O.
The harness did not read the owner's environment files, contact the owner's API or
stop the test cluster.

**VERIFIED external golden master with the tracked T4a adapter.** On `491f70b`,
the replay exited 0 after seven pairs, 56 exact business-file comparisons, both
operator tables and diagnostic signatures. The native raw verifier passed all
seven cases. Its recovery probe changed quota, database receipts and pending
journal rows from `[2, 0, 1]` to `[3, 1, 0]`. A second drain preserved that state.
The runner dropped all 14 databases that it created. See `t5-external-golden/goldens.json`
and `t5-external-golden/db-recovery.json` under verification.
[Tracked adapter scope](2026-12-01-test-migration-t4a.md#external-adapter-patches-and-verdict-scope)

```powershell
$r = "$v/tests-t4a-9810d97-59123f5d"
$baseline = "$r/t5-base-5f8c3c1-junit.xml"
# Capture the baseline at 5f8c3c1 using -Label t5-base-5f8c3c1.
foreach ($group in 'supervisor', 'parity', 'inside', 'outside', 'switch') {
    & "$r/suite.ps1" -Stage current -Label "t5-$group" -TestPaths @('-p', 'no:html')
    if ($LASTEXITCODE -ne 0) { throw "Suite failed: $group" }
    uv run --locked python scripts/compare_junit.py $baseline "$r/t5-$group-junit.xml"
    if ($LASTEXITCODE -ne 0) { throw "Compared suite changed: $group" }
}
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-01-test-migration-t5.md docs/plans/2026-11-29-plan-playwright-test-migration.md
& ./tests/harness/replay_external.ps1 -Mode golden -Output "$v/t5-external-golden"
```

## Review follow-up

Revision `52daa5b` applies Agent C's review findings. The API and both dummy shops
share a loopback socket allocator. Explicit port 8765 is rejected before bind, and
an ephemeral allocation of 8765 is closed before listen and retried. Windows sockets
set `SO_EXCLUSIVEADDRUSE` and omit address and port reuse. Each CLI, supervisor and
worker bootstrap validates its shop origin and rejects a mismatching configured
URL. The archived adapter applies the same
listener and origin checks to its staged copies and preserves the original archive.
These changes can fail a run on an unsafe destination or occupied port. They leave
the golden assertions and comparison rules in place.

The invalid-reader cases now check an independent Firefox launch marker as well as
the browser context log. The dummy shop records parsed HTTP requests, including
requests with no login, lookup or receipt event. Its request snapshot is taken before
the harness reads the ledger. All three invalid reader variants require zero requests
and neither browser marker. The new `api_db_outside_below` case confirms one sale after
ten seeded inside sales, a projected outside share of 1/11. It checks the leading DB2
candidate, report and receipt, and requires zero 30 percent warnings.

The cleanup query uses `DROP DATABASE ... WITH (FORCE)` only for an allow-listed name
recorded as owned by the run and on the verified test cluster. The catalog audit checks
the forced cleanup with a connection held open and reports any remaining test roles
or 12-hex disposable databases. It also adds failed and development artifact folders
to the local `t5-run-manifest.json`.

```powershell
uv run --locked python -B tests/harness/test_loopback.py
# This must throw before it starts the harness.
& ./tests/harness/run.ps1 -Case direct -Artifact "$v/t5-review-unused" -Port 8765
```

The offline tests replace network entry points for the reserved-port checks and
simulate the OS handing out port 8765. The occupied-port check opens a different
scratch listener and verifies that neither shop can bind to that port.

```powershell
$cases = 'direct','crash','sequence','parity','db_inside','db_max','db_empty',
    'db_unresolved','db_missing','db_writer','db_writable','db_outside_refused',
    'db_outside_cap','db_outside_closed','db_outside_max','db_outside_below',
    'db_switch_inflight','db_switch_claim','db_run_all','run_all_input'
foreach ($case in $cases) {
    foreach ($i in 1..3) {
        & ./tests/harness/run.ps1 -Case "api_$case" -Artifact "$v/t5-review-$case-$i"
        if ($LASTEXITCODE -ne 0) { throw "Failed: $case $i" }
    }
}
& ./tests/harness/replay_external.ps1 -Mode golden -Output "$v/t5-review-external-golden"
# Run the default suite after the browser harnesses finish.
& "$r/suite.ps1" -Stage current -Label t5-review-serial -TestPaths @('-p', 'no:html')
uv run --locked python scripts/compare_junit.py $baseline "$r/t5-review-serial-junit.xml"
# Audit after all runs finish.
& ./tests/harness/run.ps1 -Case review_audit -Artifact "$v/t5-review-audit"
```

The legacy entry points and staged adapters can be checked separately with the same
listener controls.

```powershell
foreach ($case in 'direct','after_confirm','operator_01_first','operator_02_first') {
    foreach ($i in 1..3) {
        & ./tests/harness/run.ps1 -Case $case -Artifact "$v/t5-review-legacy-$case-$i"
        if ($LASTEXITCODE -ne 0) { throw "Failed: $case $i" }
    }
}
foreach ($case in 'operator_01_first','operator_02_first') {
    & ./tests/harness/replay_external.ps1 -Mode workers -Case $case -Output "$v/t5-review-legacy-external-$case"
    if ($LASTEXITCODE -ne 0) { throw "Failed: archived $case" }
}
& ./tests/harness/replay_external.ps1 -Mode recovery -Case after_confirm -Output "$v/t5-review-legacy-external-after_confirm"
```

The first default-suite attempt, `t5-review-final`, ran alongside the browser harnesses.
It passed 1,582 cases. The existing `chromium-False` cannot-transact modal test returned
`unknown` under its 100 ms deadline. The comparator found zero added IDs, vanished IDs
or skips. The JUnit, log and comparison retain that failure. The retry runs the same
suite with the browser harnesses stopped.

**VERIFIED harness checks.** All five offline tests passed. The PowerShell launch
rejected the reserved port before startup. All 20 T5 cases passed three runs each.
All nine invalid-reader runs captured zero shop requests and no Firefox launch or
context marker. The below-threshold case sold once in each of its three runs, with no
warning. The legacy CLI, recovery and worker-order cases passed three runs each,
as did the staged worker-order and after-confirm checks. The final origin guard
also passed three direct CLI runs and three supervisor sales in the
`t5-review-legacy-guard-*` folders.

**VERIFIED external golden master.** The review replay exited 0 with seven pairs,
56 exact business-file comparisons, and all seven native raw checks passing.
Recovery advanced quota, receipt and journal counts from `[2, 0, 1]` to `[3, 1, 0]`,
with an identical second drain. The replay dropped all 14 disposable databases.

**VERIFIED serial default suite and cleanup.** The retry passed all 1,583 tests on
`52daa5b`. The comparator exited 0 with the same 1,583 IDs and zero failures, errors,
skips, added IDs or vanished IDs. The catalog audit closed a deliberately held
fixture connection via FORCE and found zero `taskbot_test_*` roles and zero
12-hex disposable databases. It indexed the 60 review runs and 43 failed or
development folders in `t5-run-manifest.json`. The audit result is retained in
`t5-review-audit/catalog.json`. Ruff format and lint, mypy and Markdown lint passed.
