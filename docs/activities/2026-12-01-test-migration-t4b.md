# Test migration T4b harness matrix

Base product revision `707d499`. All runs use the existing local Phase 1 test cluster, synthetic accounts and the isolated CLI setup from T4a. The external golden master remains the blocking gate. [Migration plan](../plans/2026-11-29-plan-playwright-test-migration.md#phases-with-proof-and-rollback) · [T4a safety and replay](2026-12-01-test-migration-t4a.md#isolation)

## Route cases

- Archived matrix `common` maps `type_nib`, `consent_nib` and `both_nib` to candidate cases with the same names. Each proves the ordered dialog sequence and one sale, then verifies quota 2 → 3.
- Archived matrix `updates` maps `close` and `both_update` to candidate cases with the same names. Closing records the skip and no submit. The update route records one save, one same-customer restart and one submit and receipt.
- Archived whole-app `extended` maps its `unclear` and `stock` branches to individual candidate cases. The unconfirmed case submits once, records a terminal error and has no receipt. The stock case leaves `later` in its queue, never visits it and records no receipt. [Archived route and negative-case evidence](2026-11-23-phase-1-behavior-baseline.md)

The tracked adapter's route mode selects these queues through the archived shop and single-account driver. It retains the archived lookup, workflow and sale assertions for matrix routes and adds the receipt, outcome, quota and stop checks for the two whole-app branches run in isolation. It collects both database tables, the supplemental receipt snapshot, the terminal journal, the raw shop ledger and process/report artifacts. The candidate compares the full report inventory and business bytes, including the unconfirmed screenshot, and checks diagnostic signatures.

The first unconfirmed pair failed because `items.jsonl` and the PostgreSQL error history embed the absolute source path of the exception frame. For this route only, staged external `entry.py` now imports the current product source directly from the same dotenv-free worktree as the candidate. It keeps the isolated working directory, browser guard and synthetic environment. Equal source paths make exact comparison possible without stripping traceback bytes or changing a product file.

**VERIFIED.** All 21 pairs passed, with three per route, 168 exact business files and three exact unconfirmed screenshots. The archived raw verifier matched the three screenshots to the reviewed pending screen and their preceding confirmation failures. The raw reports and ledger, database and journal snapshots are in `t4b-routes-*` under the local verification directory below. The final unconfirmed artifacts have the `equal-src` suffix. The readback summary is `t4b-route-comparisons.json`. The fresh default suite passed all 1,583 baseline IDs with zero skips and no comparator differences.

Run from the worktree root. Use a fresh label in the existing local verification folder.

```powershell
$r = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification/tests-t4a-9810d97-59123f5d"
$label = [guid]::NewGuid().ToString('N').Substring(0, 8)
foreach ($case in 'type_nib','consent_nib','both_nib','close','both_update','unclear','stock') {
    $external = "$r/t4b-routes-external-$case-$label"
    & ./tests/harness/replay_external.ps1 -Mode routes -Case $case -Output $external
    if ($LASTEXITCODE) { throw "External replay failed for $case" }
    $pairing = Get-Content -Raw "$external/paired.json" | ConvertFrom-Json
    foreach ($pair in $pairing.pairs) {
        $trial, $case, $id = $pair
        & ./tests/harness/run.ps1 -Case $case -Port $pairing.port `
            -Compare "$external/pass-$id" -Artifact "$r/t4b-routes-$case-$trial-$label"
        if ($LASTEXITCODE) { throw "Candidate comparison failed for $case" }
    }
}
```

## Default-suite and quality checks

The inherited isolated suite runner uses a fresh allow-listed database and removes it in its cleanup handler. The baseline used `707d499`. Compare each group to that baseline.

```powershell
& "$r/suite.ps1" -Stage current -Label t4b-routes -TestPaths @('-p','no:html')
uv run --locked python scripts/compare_junit.py "$r/t4b-base-707d499-junit.xml" "$r/t4b-routes-junit.xml"
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm.cmd exec --offline -- markdownlint-cli2 docs/activities/2026-12-01-test-migration-t4b.md `
    docs/plans/2026-11-29-plan-playwright-test-migration.md
git diff --check
```

## Month boundary

The archive's `clean` sale maps to candidate `month`. Both start from the November seed and run the normal CLI at December 1, 2026, 00:05 WIB. Both children set the Windows C runtime's process-local zone to WIB before importing TaskBot and fail if the effective offset at the fixture instant differs from +07:00. This controls the product's host-local conversions without changing the Windows host time zone. The adapter switches the selected matrix case's quota assertion from the same-month to the next-month expectation. The archive's `golden` mode keeps its November clock and assertions. The product still uses its own local zone during normal operation.

The product runs its monthly quota reset during database setup. It sets `KUOTA` to 0 for an operator row whose update month precedes the clock month. The reset touches the current quota, and the sale's upsert preserves the highest quota. The case therefore expects the queued row to move from quota 2 in November to quota 1 after one December sale. A November row outside the queue moves from 2 to 0. Both preserve their seeded maximum. This reproduces the current behavior documented for Database Q19. [Startup setup](../../src/database/operator_quota_store/operator_table_setup.py#L62) · [Reset SQL](../../src/database/operator_quota_store/operator_store.py#L82) · [F146](../plans/2026-11-25-plan-database-customer-selection.md#f146--verified--the-code-matches-the-owners-meaning-of-max_kuota-and-resets-quota-at-app-start) · [Database Q19](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-plan-questions)

**VERIFIED.** Three external/candidate pairs passed. All reported one shop and database receipt, quota 1 for the new sale and an empty terminal journal. The separate November row reset to 0 and both maximums stayed at 2. The full report inventory, 24 exact business files and diagnostic signatures matched. Raw evidence is in `t4b-month-external` and `t4b-month-1` through `t4b-month-3`. The fresh default suite passed the same 1,583 IDs with zero skips.

```powershell
$external = "$r/t4b-month-external-$label"
& ./tests/harness/replay_external.ps1 -Mode month -Output $external
if ($LASTEXITCODE) { throw "External month replay failed" }
$pairing = Get-Content -Raw "$external/paired.json" | ConvertFrom-Json
foreach ($pair in $pairing.pairs) {
    $trial, $case, $id = $pair
    & ./tests/harness/run.ps1 -Case $case -Port $pairing.port `
        -Compare "$external/pass-$id" -Artifact "$r/t4b-month-$trial-$label"
    if ($LASTEXITCODE) { throw "Month comparison failed" }
}
& "$r/suite.ps1" -Stage current -Label t4b-month -TestPaths @('-p','no:html')
uv run --locked python scripts/compare_junit.py "$r/t4b-base-707d499-junit.xml" "$r/t4b-month-junit.xml"
```

## Persistence cases

- Archived `jsonl` and `permanent` map directly to candidate cases of the same names. Each injects an append failure after the CSV sale and before the JSONL write. With one interruption, both final reports contain the sale and the run completes. With repeated interruption, the CSV retains the sale, JSONL stays empty, the run exits 1 and reports failed persistence. In both cases the independent shop and PostgreSQL receipt oracles find one sale and quota 3.
- Archived `db_once` and `db_always` also keep their names. The write connection sees quota 3 after the upsert, the independent reader still sees 2, and the rollback leaves committed quota 2. One rollback is followed by a successful delivery. Repeated rollback leaves quota 2, zero PostgreSQL receipts, and one ready journal event for the one shop receipt. The repeated failure sets run status and persistence to failed with CLI exit 0.

The candidate installs the two fault boundaries inside its isolated child and captures the report and database state at each boundary. Persistence mode uses the archived `faults.py` and original `matrix.py` assertions. The adapter supplies the direct customer for the archived `permanent` case, which the archive's golden driver normally configures. Journal comparison keeps the queue sequence, delivery state, source and decoded data. The raw snapshots retain the independently generated UUIDs.

**VERIFIED.** All 12 pairs passed, three per case. All 96 business files, 12 checkpoint files and three permanent-failure screenshots matched exactly. The archived raw verifier matched the three screenshots to the reviewed dashboard screen and their preceding file failures. The diagnostic signatures and normalized database, ledger and journal snapshots also matched. Raw evidence is in `t4b-persistence-*` under the local verification directory. The fresh default suite passed all 1,583 baseline IDs with zero skips and no comparator differences.

```powershell
foreach ($case in 'jsonl','permanent','db_once','db_always') {
    $external = "$r/t4b-persistence-external-$case-$label"
    & ./tests/harness/replay_external.ps1 -Mode persistence -Case $case -Output $external
    if ($LASTEXITCODE) { throw "External persistence replay failed for $case" }
    $pairing = Get-Content -Raw "$external/paired.json" | ConvertFrom-Json
    foreach ($pair in $pairing.pairs) {
        $trial, $case, $id = $pair
        & ./tests/harness/run.ps1 -Case $case -Port $pairing.port `
            -Compare "$external/pass-$id" -Artifact "$r/t4b-persistence-$case-$trial-$label"
        if ($LASTEXITCODE) { throw "Persistence comparison failed for $case" }
    }
}
& "$r/suite.ps1" -Stage current -Label t4b-persistence -TestPaths @('-p','no:html')
uv run --locked python scripts/compare_junit.py "$r/t4b-base-707d499-junit.xml" "$r/t4b-persistence-junit.xml"
```

## External gate and T4a compatibility

**VERIFIED with the tracked T4a adapter patches.** The external golden master passed all seven pairs and 56 exact business files on `707d499`. The raw verifier passed every case. It observed quota, receipt count and pending journal count move from `[2, 0, 1]` to `[3, 1, 0]`. Its second drain preserved that state. The runner exited 0 and removed its 14 disposable databases. See `t4b-external-golden/goldens.json` and `t4b-external-golden/db-recovery.json`. [Adapter scope](2026-12-01-test-migration-t4a.md#external-adapter-patches-and-verdict-scope)

One clean sale and one close/skip from the T4a launcher still match the original `external-paired-tracked` evidence at the same origin and report path. The new artifacts are `t4b-t4a-compat-direct` and `t4b-t4a-compat-close`.

```powershell
& ./tests/harness/replay_external.ps1 -Mode golden -Output "$r/t4b-external-golden-$label"
```

## Crash and recovery

The archived `acceptedcrash-45a12f05/crashes.py` cases `after_confirm` and `after_commit` map to the same candidate names. The tracked adapter runs that archived driver and its native exit, quota, receipt-count, journal-state and repeated-drain assertions. The adapter selects one case and three repetitions, gives the child stages isolated paths, and captures raw evidence in the candidate comparison's file layout. It uses the archived shop and crash callbacks from the Phase 1 entry. Each side has a fresh database and one journal scoped to its own three-process chain. The crash, first drain and second drain each have a separate working directory, local profile and temp folder. The adapter and candidate flush queued diagnostics after the selected product operation returns and before the fixture exits 77. This preserves records at the tested cut point. It exercises the durable state at that boundary, and leaves natural crash-time log survival outside the claim.

- **After confirm.** Exit 77 leaves one shop receipt, quota 2, no PostgreSQL receipt and one confirmed journal row. The first drain commits quota 3 and a receipt using the journal's UUID and customer. The second drain has no work. Both drains preserve the single shop receipt.
- **After commit.** Exit 77 leaves quota 3, one PostgreSQL receipt and the matching journal row still ready for delivery. The first drain removes the outstanding journal row and preserves the same database receipt and quota. The second drain preserves that state. The shop ledger still has just one submit and receipt.
- **PARTIAL: candidate checker on both sides · Journal order.** This adds a two-row fixture to the archive's single-row recovery checks. It seeds two already-confirmed synthetic records through the actual journal API in descending customer number and timestamp order, then runs the recovery CLI on both sides. Distinct, increasing PostgreSQL receipt insertion transaction IDs confirm that delivery follows SQLite queue sequence. Both receipts match the journal UUIDs, customer, timestamp and status. The second drain preserves quota, receipt identities and insertion transactions. The shop ledger stays empty throughout this seeded case. The archive has no two-row seed or native comparison for this case. The two runs have separate databases, shops and journals, and share the candidate assertions. Status 2026-12-25: a checker that shares no code with the harness now also judges the raw files of both sides, so an error in the shared assertions can no longer hide ([evidence](2026-12-25-test-gate-evidence.md#what-the-independent-checker-proves)).

The initial nine pairs passed with the candidate checker on both sides. The six crash pairs matched 36 business files byte for byte and matched the diagnostic sequence at the cut point. Recovery command diagnostics match after replacing only the wall-clock prefix and disposable database name. The review replay adds native archived verdicts for the six crash pairs. Their new `crashes.json` files carry the original per-run assertions. The additional candidate comparison still checks the richer ledger, database receipt and journal identities across both sides.

The first archived after-confirm check expected database delivery diagnostics before the selected cut point. The final check requires that log to be empty there, and still checks the application records. The first after-commit candidate reused the database-name variable for a method name and its connection guard refused the request. The final run keeps those values separate and preserves the allow-list.

Four additional modes remain in the external crash archive. They were outside this dispatch's after-confirm and after-commit port. Each needs a separate candidate mapping and repeated parity evidence.

- `after_stage` restarts the main CLI and checks that startup drains the staged event before starting a new shop run.
- `before_commit` cuts inside the database write before commit, then checks recovery of the uncommitted delivery.
- `remote_only` leaves the shop receipt unconfirmed in the journal. The archive checks blocked drain, masked list output and explicit confirmation before recovery.
- `after_begin` leaves an open journal record with zero sales. The archive checks blocked drain, masked list output and explicit no-sale resolution.

```powershell
foreach ($case in 'after_confirm','after_commit','journal_order') {
    $external = "$r/t4b-recovery-$case-external-$label"
    & ./tests/harness/replay_external.ps1 -Mode recovery -Case $case -Output $external
    if ($LASTEXITCODE) { throw "External recovery replay failed for $case" }
    $pairing = Get-Content -Raw "$external/paired.json" | ConvertFrom-Json
    foreach ($pair in $pairing.pairs) {
        $trial, $case, $id = $pair
        & ./tests/harness/run.ps1 -Case $case -Port $pairing.port `
            -Compare "$external/pass-$id" -Artifact "$r/t4b-recovery-$case-$trial-$label"
        if ($LASTEXITCODE) { throw "Recovery comparison failed for $case" }
    }
}
```

## Concurrent operator finish orders

The archived `workers-53009644` order cases map to `operator_01_first` and `operator_02_first`. Operator 1 processes one sale and one quota skip. Operator 2 processes one sale. Both real account threads reach the sale-report append barrier. The selected worker proceeds, and the other proceeds only after the real application emits its collection event for the first worker. The scheduler trace and application diagnostics separately record the actual finish order. Shop receipt order comes from the independent ledger.

The tracked adapter stages the archived worker shop and `observe.py` scheduler with the common isolated Phase 1 entry. Its additional browser probe uses a separate closure for each context and requires two positive abort results in the paired check. The adapter supplies the archived verifier's original spec and process-status files, calls `verify-workers.py`'s unchanged `getrun` on each run and calls its `compare` on the three combinations within each order. That native comparison projects the final snapshot to the two operator tables covered by the archive. Raw receipts and journals remain available to the paired checker. The candidate independently implements the same scheduling boundary and records both context probes. Each side uses its own database and two operator journals. The paired comparator checks both operator schemas and rows, two database receipts matched to their terminal item timestamps, two empty journals, the exit code, and the raw report inventory and business bytes. It compares the shop ledger and diagnostic sequence per operator to allow independent interleaving, and checks the exact global finish order separately. Raw logs, ledgers and scheduler traces retain the observed order.

The initial six pairs passed with the candidate checker on both sides. All 90 business files matched byte for byte. The per-operator routes and diagnostics, recorded exits, run status, and database and journal evidence matched. Receipt order differed from worker finish order in five of the 12 original external and candidate runs. The review replay adds native verdicts under `archived-worker-verification.json` for both finish orders. The paired check still covers CSV and item snapshot consistency, distinct database receipt UUIDs and receipt timestamps.

```powershell
foreach ($case in 'operator_01_first','operator_02_first') {
    $external = "$r/t4b-workers-$case-external-$label"
    & ./tests/harness/replay_external.ps1 -Mode workers -Case $case -Output $external
    if ($LASTEXITCODE) { throw "External worker replay failed for $case" }
    $pairing = Get-Content -Raw "$external/paired.json" | ConvertFrom-Json
    foreach ($pair in $pairing.pairs) {
        $trial, $case, $id = $pair
        & ./tests/harness/run.ps1 -Case $case -Port $pairing.port `
            -Compare "$external/pass-$id" -Artifact "$r/t4b-workers-$case-$trial-$label"
        if ($LASTEXITCODE) { throw "Worker comparison failed for $case" }
    }
}
```

## Review replay at the committed revision

The original evidence above was captured before the last T4b commits. The review reruns the affected month, recovery and worker scenarios against the committed implementation. In the local verification folder, `t4b-review-final/run-manifest.json` records the exact revision, three pairs per affected scenario, the native crash and worker verdicts, the distinct default-suite comparisons for recovery and workers, and the external golden result. The two suite runs each compare with `t4b-base-707d499-junit.xml` and have separate JUnit files.

```powershell
foreach ($group in 'recovery','workers') {
    $suiteLabel = "t4b-review-$group-suite-$label"
    & "$r/suite.ps1" -Stage current -Label $suiteLabel -TestPaths @('-p','no:html')
    if ($LASTEXITCODE) { throw "Default suite failed for $group" }
    uv run --locked python scripts/compare_junit.py "$r/t4b-base-707d499-junit.xml" "$r/$suiteLabel-junit.xml"
    if ($LASTEXITCODE) { throw "Default suite IDs or outcomes changed for $group" }
}
Get-Content -Raw "$r/t4b-review-final/run-manifest.json"
```

## Final matrix checks

The five groups completed 51 external/candidate pairs and matched 414 business files byte for byte. The final default suite passed all 1,583 tests. The fresh `t4b-final-matrix-junit.xml` matches the `707d499` baseline on IDs, statuses and skips. Ruff format, Ruff lint, mypy and Markdown lint passed.

The blocking external golden master passed its final rerun with seven pairs and 56 exact business files. The raw verifier passed each case and the second drain preserved quota 3, one database receipt and zero journal rows. The runner exited 0 and dropped its 14 disposable databases. Raw gate evidence is in `t4b-final-external-golden`.

```powershell
& "$r/suite.ps1" -Stage current -Label "t4b-final-matrix-$label" -TestPaths @('-p','no:html')
uv run --locked python scripts/compare_junit.py "$r/t4b-base-707d499-junit.xml" "$r/t4b-final-matrix-$label-junit.xml"
& ./tests/harness/replay_external.ps1 -Mode golden -Output "$r/t4b-final-external-golden-$label"
```
