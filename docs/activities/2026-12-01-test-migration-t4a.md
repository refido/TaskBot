# Test migration T4a harness pilot

Product revision `9810d971f46f546e2926e98d64949d4dcbb7f3ed`, tested in `refido/tests-t4a`. The pilot implementation is `70c5259`. The pilot runs TaskBot's `main.main()` in a separate Python process with one synthetic operator. It ports the Phase 1 `direct` confirmed sale and `close` NIB reminder skip. The shop records each submit independently and exposes its ledger for readback through Playwright's request context. [Migration plan](../plans/2026-11-29-plan-playwright-test-migration.md#how-to-bring-the-harness-into-the-repo) · [Phase 1 comparison rules](../plans/2026-11-23-plan-modernization.md#phase-1-acceptance-procedure)

The default pytest selection still covers `tests/unit`, `tests/contract` and `tests/integration`. The harness has an explicit Windows PowerShell entry point. [Pilot runner](../../tests/harness/run.ps1) · [pytest configuration](../../pytest.ini)

## Isolation

- The runner gets the disposable cluster credential through its existing local DPAPI file. It clears the pilot process environment and copies named Windows runtime variables. The CLI child receives a second allow-listed environment with only synthetic account and queue data, loopback URLs, isolated profile and temporary folders, and `PYTHON_DOTENV_DISABLED=1`. The entry point checks the worktree and ancestor paths for operational dotenv files and blocks attempts to open those filenames.
- The runner checks PostgreSQL identity, data-directory location, version, database name and port before use. Each run clones the existing synthetic Phase 1 seed on `127.0.0.1:55432`, inserts only its fixture customer and drops the database it created. The CLI process checks the connection destination again.
- Each CLI child starts in its own working directory. Its scratch `LOCALAPPDATA` redirects TaskBot's real journal path away from the owner's journal. The scratch external entry uses its existing journal override and also redirects `LOCALAPPDATA` for its historical reference. The pilot reads the journal independently in SQLite read-only mode.
- Every run creates a fresh report directory. When comparing with the external harness, the runner reserves the same staging path after the external run has relocated its directory. The product embeds this absolute path in `summary.json`. Both physical directories move to distinct artifact folders, and the comparison uses the unmodified file bytes.
- The process patches the Firefox launch and browser-context boundaries before calling the CLI. Its HTTP route allows only the exact loopback shop origin. WebSockets and service workers are blocked, and Firefox uses a closed loopback proxy for traffic outside the bypass. An isolated browser page attempts a request to the documentation address `192.0.2.1` and verifies the route aborted it before opening the shop. The one-account CLI opens its browser in the same Python process. Playwright's driver and Firefox run as its children.
- The puzzle fixture succeeds only after the browser reaches the loopback submit page with the shop's fixture marker. TaskBot still checks the receipt page and writes its normal reports and database records. The fixture clock remains November 23, 2026 at noon WIB, with run suffix `ab01`. The staged external entry and candidate both apply that time at database quota processing.
- Both CLI children use Python isolated mode (`-I`), which ignores `PYTHONUTF8`. The review follow-up removes that ineffective child setting and keeps the original interpreter mode. The candidate's non-isolated Python launcher still uses `PYTHONUTF8`, and the report and evidence file readers continue to specify UTF-8 explicitly.

## Run or compare

Use a dotenv-free worktree, the already-running Phase 1 test cluster, the cluster's synthetic seed and the installed Firefox browser for the locked Playwright version. Run from the worktree root. Raw evidence from this pass is in `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/tests-t4a-9810d97-59123f5d`.

```powershell
uv sync --locked
$r = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification/tests-t4a-9810d97-59123f5d"
$label = [guid]::NewGuid().ToString('N').Substring(0, 8)
& ./tests/harness/run.ps1 -Case direct -Artifact "$r/direct-$label"
& ./tests/harness/run.ps1 -Case close -Artifact "$r/close-$label"
```

The tracked adapter stages the archived harness in a fresh directory in the local verification folder. It uses the Phase 1 `acceptedgold-37984ff0` scripts and historical reference source plus the current worktree's product source. The historical diagnostic and raw verifier still come from `acceptance-cb9407b8`. Both archives are required local inputs. The adapter edits only the staged script copies. Use a fresh label for each replay. [PowerShell launcher](../../tests/harness/replay_external.ps1) · [Python adapter](../../tests/harness/replay_external.py)

```powershell
$external = "$r/external-paired-$label"
& ./tests/harness/replay_external.ps1 -Mode paired -Output $external
if ($LASTEXITCODE -ne 0) { throw "External pilot replay failed" }
$pairing = Get-Content -Raw "$external/paired.json" | ConvertFrom-Json
foreach ($pair in $pairing.pairs) {
    $trial, $case, $id = $pair
    & ./tests/harness/run.ps1 -Case $case -Artifact "$r/$case-$trial-$label" `
        -Port $pairing.port -Compare "$external/pass-$id"
    if ($LASTEXITCODE -ne 0) { throw "Pilot comparison failed" }
}
& ./tests/harness/replay_external.ps1 -Mode golden -Output "$r/external-golden-$label"
if ($LASTEXITCODE -ne 0) { throw "External golden master failed" }
```

The candidate compares initial and final table schema, primary keys and rows, the ordered shop ledger, the terminal journal, the report inventory and exact business bytes, CLI exit and run status, and diagnostic signatures in recorded order. For the direct sale, `QuotaJournal.begin` calls `uuid4()` independently on each execution. PostgreSQL uses that per-run value as its delivery key. Across the two runs, the receipt's operator table, customer, timestamp and terminal status must match exactly. Within each run, its timestamp must match the terminal item. The raw snapshots preserve both UUIDs, and the comparator checks their UUIDv4 format. The pilot reads the journal after delivery, so it cannot independently match a receipt UUID to a pre-drain journal row. [Journal allocation](../../src/database/quota_delivery/quota_journal.py#L80) · [PostgreSQL receipt](../../src/database/operator_quota_store/operator_store.py#L349) · [Comparison code](../../tests/harness/evidence.py)

## External adapter patches and verdict scope

- `series.py` points to the verified local cluster and takes its credential from the launcher. It replaces the archive's database-name prefix check with the disposable-test allow-list, checks the name before creation and tracks ownership immediately after creation. The archived database clone and seed SQL still run as written. The adapter drops only its recorded databases after the comparison or a failure.
- `entry.py` imports staged product source, keeps the isolated working directory and sends the existing journal override and blocked-request log into that directory. It uses the same cluster and disposable database allow-list as the parent. The adapter keeps the archived shop-origin request checks and adds WebSocket blocking and Firefox settings for direct-proxy fallback, DNS over HTTPS and WebRTC. These settings can expose a verdict-changing failure if a route requires other network traffic. The local fixture routes and archived assertions stay the same.
- `entry.py` also applies the archived November fixture clock to quota processing. The historical reference receives it as the monthly reset's reference time. The current store uses it for monthly reset and delayed-sale month selection. This patch **can change the verdict** compared with running the archive on the wall clock. The November seed produced quota 0 in a December replay, while the fixed November replay produces quota 3. The result verifies behavior at the frozen fixture date and leaves real month-boundary behavior outside this replay.
- `matrix.py` launches each CLI from its own directory and redirects its profile and temporary files there. It creates a fresh report directory at the shared staging path and then renames the whole directory into the run folder. This preserves the absolute path bytes that the archive compares in `summary.json`. Different staging path strings can fail the byte gate. The adapter records the origin, staging path and exit code separately from the reports, and keeps the archived file and route assertions.
- In paired mode only, the adapter selects the archived clean route and the NIB-close route from the archived updates case. It adds read-only receipt and terminal journal snapshots after each run. Both harnesses query their own databases and journals. Their receipt and journal SQL check equivalent fields and could miss a shared extraction error. Golden mode runs the seven archived cases with the original snapshots.
- `goldens.py` adds the import used to resolve the historical verifier from its original directory. `verify-raw.py` resolves that same verifier and points the recovery probe to the failed run's own journal, working directory, profile and temp folders. The raw checker still judges the original byte, diagnostic, image and recovery assertions. The launcher and both verification modes leave the archived scripts and reference artifacts in place.

## Initial attempts

- `golden` stopped before running TaskBot because the new verifier path used `os` without importing it. The staged `goldens.py` now imports `os`.
- `paired` and `candidate-smoke-direct-2` recorded a sale and quota 0. The wall clock was already in December while the seed and sale were in November. Both harnesses now use the November fixture clock in their quota paths.
- `golden-fixed` produced no reports because the staged historical source lacked the root-level `nik_parser.py`. The adapter now copies that module along with the historical entry point and source tree.
- `paired-fixed` stopped on the skip because its database had no receipt table. Supplemental capture now checks whether that table exists and preserves the absence in the snapshot. The pilot requires zero receipt rows for the skip.
- `golden-final` and the first candidate comparisons failed on `summary.json` bytes from different absolute output paths. The replay now follows the archive's staging approach, reusing the path for fresh directories and separately preserving the output of each run.
- `candidate-smoke-direct` failed to find Firefox because the browser cache path was built from the wrong parent. The runner now resolves the installed Playwright browser directory from the actual test host's local app data.

## Results

- **VERIFIED · Paired pilot.** Three fresh runs per scenario matched the external harness on the same revision and seed. All six pairs matched on the report path inventory and 48 business files byte for byte, diagnostic signatures, PostgreSQL snapshots and terminal journal state. The direct sale recorded one shop submit, one shop receipt, one database receipt and quota 2 → 3. It exited 0 with status `completed`. The NIB-close skip recorded zero submits and receipts, kept quota 2 and exited 0 with status `completed_with_errors`. Both terminal journals were empty. All six candidate Firefox contexts aborted the non-loopback probe. Pair IDs are in `external-paired-stage/paired.json` and the independent comparison summary is in `candidate-pair-comparisons.json`.
- **VERIFIED with adapter patches · External golden master.** The staged external runner completed all seven historical-reference pairs and compared 56 business files on `9810d97`. The raw checker passed every scenario and the database recovery probe showed quota, receipts and pending journal rows moving from `[2, 0, 1]` to `[3, 1, 0]`. A second drain left that state unchanged. The runner exited 0 and dropped all 14 databases it created. See `golden-stage.stdout.log`, `external-golden-stage/goldens.json` and `external-golden-stage/db-recovery.json`.
- **VERIFIED · Default suite.** The fresh baseline and candidate both passed all 1,583 cases. `compare_junit.py` returned 0 with zero additions, removals, skips, or status changes.
- **VERIFIED · Review follow-up.** The tracked adapter's `external-paired-tracked/paired.json` maps three reruns per scenario to `candidate-tracked-<trial>-<case>`. All six comparisons passed, including 48 exact business files, as recorded in `tracked-pair-comparisons.json`. For the encoding check, `encoding-tracked-direct` and `encoding-tracked-close` replayed against the original origin and report path used by `candidate-stage-1-direct` and `candidate-stage-1-close`. All 16 business files matched byte for byte across the pre-review and post-review candidates. The fresh `tracked-review-suite-junit.xml` matched the original baseline's 1,583 passing IDs with no differences.
- **VERIFIED with adapter patches · Tracked golden rerun.** The tracked launcher exited 0 on all seven golden pairs and 56 exact business files. The raw checker passed all seven and repeated the recovery result, including the unchanged second drain. See `external-golden-tracked/goldens.json` and `external-golden-tracked/db-recovery.json`. The paired run and golden rerun dropped the six and fourteen databases they created, respectively.

```powershell
& "$r/suite.ps1" -Stage current -Label baseline -TestPaths @('-p', 'no:html')
& "$r/suite.ps1" -Stage current -Label candidate -TestPaths @('-p', 'no:html')
uv run --locked python scripts/compare_junit.py "$r/baseline-junit.xml" "$r/candidate-junit.xml"
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm.cmd exec --offline -- markdownlint-cli2 docs/activities/2026-12-01-test-migration-t4a.md `
    docs/plans/2026-11-29-plan-playwright-test-migration.md `
    docs/plans/2026-11-26-plan-owner-questions-and-answers.md
git diff --check
```

The suite commands above used the base revision for the baseline and the pilot worktree for the candidate. Replays need fresh labels. Ruff format, Ruff lint, mypy and Markdown lint passed. The five candidate Python modules and the replay adapter are on the mypy strict list. The diff against `9810d97` has no product paths.

## Open items

The external golden master remains the blocking gate. Owner review of full T4b coverage and the comparison contract is pending under Q4 and Q6. CI operation and evidence retention are pending under Q7. [Owner questions](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-plan-questions)
