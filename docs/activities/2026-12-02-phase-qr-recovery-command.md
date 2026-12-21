# Phase QR quota recovery command

Implementation branches from forge `ba3161c`. Phase QR covers the local command and the private quota journal. Both `python -m src.database.quota_delivery.recover_quota` and `python -m src.infrastructure.database.recover_quota` reach the same implementation. [Owner decisions](../plans/2026-11-26-plan-owner-questions-and-answers.md#modernization-plan-questions) · [Operator guide](2026-11-23-quota-crash-recovery.md#what-to-do-after-an-interruption)

## F340 · VERIFIED · Recovery list identifies the customer and attempt

`d82c732` adds a read-only PostgreSQL query for the selected operator's customer name and type, with the customer numbers passed as parameters. An empty journal requires no connection. If the query fails or finds no customer, `list` still prints the journal fields. It prints the journal's source report path as the run reference. For new terminal events staged from a checkpoint, the journal carries forward the checkpoint's start time. Old staged rows and terminal-only entries can have no recorded start time.

`386f899` bounds name and delivery-receipt lookups with a three-second connection timeout and a three-second statement timeout. A database decode error takes the same fallback as a failed lookup. `list` escapes characters the output encoding cannot represent, such as `\u96ea` on a CP1252 stream. The recovery-only read connection avoids the delivery connection's debug line on stderr.

## F341 · VERIFIED · Drain delivers known outcomes before reporting a receipt check

`a972ee0` reuses the ordinary delivery path. The CLI reports the remaining open ID and both follow-up commands, with code 3 so an unattended caller can distinguish unfinished recovery. The startup check still raises its existing error with the same text.

## F342 · VERIFIED · Event diagnostics distinguish evidence from absence

`53ec1a6` probes other configured operators' SQLite files in read-only mode, with no wait and no writer lease. SQLite can read committed rows while the separate lease is held. A busy pending database makes the lookup inconclusive unless another source gives a positive match. A ready row shows that the outcome is recorded and can be drained. A matching PostgreSQL delivery receipt identifies a settled sale and its operator. Clearing a no-sale event removes it without a receipt. A missing result therefore means the command found no entry or delivery receipt within its configured scope. `f32e34e` keeps the startup lock error's exact `RuntimeError` type and translates it at the recovery entry point.

## F343 · VERIFIED · Confirmed requires a valid time and explicit approval

`04d7857` validates times as timezone-aware instants from the attempt start through the current time, inclusive. The prompt shows only the masked customer number and ISO receipt time. The CLI requires a terminal and an explicit `y` or `yes`; an empty answer, EOF, or cancellation declines. Validation and the prompt happen before any journal reconciliation or SQL delivery. The existing single-writer lease covers the check, approval and reconciliation.

A worker can call `open_recovery_journal` to acquire the lease, `list_recovery_entries` for typed entries, `require_open_event` for diagnostics, and `drain_recovery` to send known work. Both `confirm_recovery` and `dismiss_no_sale` require a callback that returns the boolean `True` to record an outcome. The no-sale callback receives the event ID, operator ID and masked customer number. For the local CLI, entering `no-sale` with the event ID continues to give approval. `EventNotOpen` carries the ID, operator, diagnostic status and unavailable sources. `ReceiptCheckRequired` carries the operator and open ID. `InvalidReceiptTime`, `ConfirmationDeclined` and `JournalUnavailable` are separate exceptions. The worker owns the journal lease lifetime and the visibility of full customer details.

## Command output and exit codes

The examples use placeholders. Tracebacks shown below were on stderr with process exit 1. Expected errors now use one stderr message.

| Case | Before | After |
| --- | --- | --- |
| Help, code 0 | `List outstanding events with masked customer numbers` | `List outstanding events with customer details` |
| List entry, code 0 | `<id> <status> ****<last4> <finished-or-started>` | `<id> <status> \| Customer number: <number> \| Name: <name> \| Type: <type> \| Run: <source> \| Started: <start> \| Finished: <finish>` on stdout. Missing names, types and times use `unavailable`. |
| Drain after delivery, with an open item | `RuntimeError: Quota event <id> has no recorded outcome. Check the shop receipt and use the quota recovery command.` | ``Quota event <id> needs a receipt check. Check the shop, then run `uv run python -m src.database.quota_delivery.recover_quota <operator> confirmed <id> RECEIPT_TIME` or `uv run python -m src.database.quota_delivery.recover_quota <operator> no-sale <id>`.`` Code 3. |
| Another operator's open event | `ValueError: Unknown or already resolved quota event` | ``Quota event <id> belongs to operator <operator>. Run `uv run python -m src.database.quota_delivery.recover_quota <operator> list` before deciding how to recover it.`` Code 4. |
| Outcome recorded locally | Same `ValueError` | ``Quota event <id> already has an outcome. Use `uv run python -m src.database.quota_delivery.recover_quota <operator> drain` to deliver it.`` Code 4. |
| Delivery receipt found | Same `ValueError` | `Quota event <id> is already settled for operator <operator> according to its database receipt.` Code 4. |
| No evidence of the event | Same `ValueError` | ``Quota event <id> was not found in the configured journals or database receipts. Verify the ID and operator in the interruption log, then run `uv run python -m src.database.quota_delivery.recover_quota <operator> list`.`` Code 4. |
| Lookup incomplete | Same `ValueError` | `Quota event <id> could not be verified. Unavailable: <sources>. Check the interruption log and retry with the operator shown there (current: <operator>).` Code 4. |
| Selected journal busy | `RuntimeError: Quota journal is locked or unavailable for this operator` | `Quota journal for <operator> is locked or unavailable. Wait for TaskBot or the other recovery command to finish and retry.` Code 5. |
| Receipt before start or in the future | Delivery could succeed with code 0 | `The receipt time is before the attempt started.` or `The receipt time is in the future.` Code 6. |
| Missing or invalid attempt start | Delivery could succeed with code 0 | `The journal has no valid attempt start time with its time zone.` Code 6. |
| Valid receipt time | No prompt, delivery could succeed with code 0 | `Record a sale for customer number ****<last4> at <receipt time>? [y/N]` on stdout. On acceptance, successful delivery still prints `Quota recovery complete.` and exits 0. |
| Declined or non-interactive | No prompt, delivery could succeed with code 0 | `Confirmation declined. The event is still open.` or `Confirmation requires an interactive terminal. The event is still open.` Code 7. |

The empty list still prints nothing and returns 0. Unexpected errors, including a failed delivery, still print a traceback and exit 1. A malformed ISO time still gives `Provide the receipt time in ISO format with its time zone`, and a time without an offset still gives `The receipt time must include its time zone`, both as argument errors with code 2. Successful drain and no-sale still print `Quota recovery complete.` and exit 0.

## F344 · VERIFIED · Phase verification

At `f32e34e`, Ruff format and lint passed, mypy found no issues in 324 source files, and the focused contract module passed 24 tests. At `04d7857`, both command paths exited 0 for `--help`. Each also returned code 7 when a child process piped `y` to a synthetic open event, leaving the journal entry open. The existing tests import the compatibility modules. The new tests patch `OperatorDatabaseManager.from_env`, `recovery_directory`, and `DatabaseReportSyncer._deliver_event` through the old imports and verify the resulting fixture data, filesystem isolation and delivery calls.

The default suite was run serially from a forge archive and the Phase QR worktree with separate `--basetemp` directories and scratch `LOCALAPPDATA`. The explicit `PLAYWRIGHT_BROWSERS_PATH` points to the installed browser binaries so changing the state directory does not change browser availability.

```powershell
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
python -m pytest --basetemp <baseline-temp> --junitxml <baseline.xml> -q
python -m pytest --basetemp <candidate-temp> --junitxml <candidate.xml> -q
python scripts/compare_junit.py <baseline.xml> <candidate.xml>
git diff --stat ba3161c..f32e34e
```

- Forge `ba3161c`: 1,558 passed, 43 skipped in 102.23 seconds.
- Phase QR `04d7857` and `f32e34e`: 1,573 passed, 43 skipped. The final code run took 135.90 seconds.
- The JUnit comparison exited 1 because 15 cases were added. There were zero vanished cases, new failures, new skips, or status and failure-message changes.
- Five mutations in a scratch archive produced test failures. Turning off the read-only transaction failed `test_recovery_list_shows_customer_run_and_both_times`. Omitting delivery failed `test_recovery_drain_delivers_known_outcomes_before_guiding_open_item`. Ignoring the other journal failed `test_recovery_unknown_event_names_other_operator[True]`. Reversing the start-time comparison failed both cases of `test_recovery_refuses_receipt_time_outside_attempt_window`. Bypassing the terminal check failed the non-interactive case of `test_recovery_remote_only_requires_explicit_masked_confirmation`. The mutations were restored in the scratch archive.
- The contract module covers the local journal states left by `remote_only` and `after_begin`, with a dummy receipt and a delivery spy for the former and a forbidden delivery call for the latter.
- The code and test diff contains 755 insertions and 31 deletions across the recovery command, quota journal and recovery contracts.

To reproduce a mutation, use the isolated `f32e34e` archive from the default-suite procedure. Make one change in `src/database/quota_delivery/recover_quota.py`, run its listed test by ID and restore the original file before the next change.

| Change in the scratch copy | Select with `pytest -k` in the recovery contract module |
| --- | --- |
| In `_lookup_customers`, change `readonly=True` to `readonly=False`. | `test_recovery_list_shows_customer_run_and_both_times` |
| In `drain_recovery`, replace `syncer.finish_delivery()` with `pass`. | `test_recovery_drain_delivers_known_outcomes_before_guiding_open_item` |
| In `require_open_event`, replace `state = read_event_state(directory, destination, event_id)` with `state = None`. | `test_recovery_unknown_event_names_other_operator` |
| In `confirm_recovery`, change `timestamp < started_at` to `timestamp > started_at`. | `test_recovery_refuses_receipt_time_outside_attempt_window` |
| In `_prompt_confirmation`, replace `if not sys.stdin.isatty():` with `if False:`. | `test_recovery_remote_only_requires_explicit_masked_confirmation` |

The blocking external golden master exited 0 at `04d7857` and again at `f32e34e`. Each run compared seven scenario pairs and 56 exact business files, both operator tables, shop receipts and diagnostic signatures. The raw checker passed each scenario. The database-failure recovery probe moved `[quota, receipts, pending]` from `[2, 0, 1]` to `[3, 1, 0]`, and a second drain preserved that state. Each run dropped its 14 disposable databases.

The test session checked that `127.0.0.1:55432` was PostgreSQL 18, cluster `taskbot_phase1`, with the expected data directory, before any fixture opened a disposable database. The maintenance connection used `postgres` on that test cluster. Fixture databases had names matching `taskbot_quota_test_[0-9a-f]{8,12}`. Logs, JUnit comparisons and mutation output are under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\phase-qr-a1e4434159f8`.

```powershell
$evidence = Join-Path $env:LOCALAPPDATA 'TaskBot/phase1-pg18/verification'
$root = Join-Path $evidence ("phase-qr-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $root | Out-Null
& ./tests/harness/replay_external.ps1 -Mode golden -Output "$root/external-golden"
& ./tests/harness/replay_external.ps1 -Mode postgres -Output "$root/postgres"
foreach ($case in 'remote_only','after_begin') {
    & ./tests/harness/replay_external.ps1 -Mode recovery -Case $case -Output "$root/external-$case"
}
foreach ($case in 'after_confirm','after_commit','journal_order') {
    $external = "$root/external-$case"
    & ./tests/harness/replay_external.ps1 -Mode recovery -Case $case -Output $external
    $pairing = Get-Content -Raw "$external/paired.json" | ConvertFrom-Json
    $trial, $case, $id = $pairing.pairs[0]
    & ./tests/harness/run.ps1 -Case $case -Port $pairing.port `
        -Compare "$external/pass-$id" -Artifact "$root/harness-$case"
}
```

The external `after_confirm` and `after_commit` archived crash assertions each passed three trials. The repository harness passed a paired comparison for each with the first archive trial, including the shop ledger, exact business files, diagnostic signatures, operator state, database receipt identity and journal state at the cut point and after two drains.

The original external `journal_order` runner had an empty stdout log. Its exit 0 and three-trial `paired.json` are retained. The tracked `recovery_runner.py` verifies queue order per trial using PostgreSQL receipt transaction IDs, and checks that the second drain preserves the receipt identities and commit order. The paired repository runner exited 0. Both sides use the same two-row fixture and readback logic in separate databases and journals. The historical archive has no original oracle for this seeded case. The repository's `run.ps1 -Case api_crash` also exited 0.

Both archived manual-outcome modes passed three trials on the initial revision. Their adapters are now part of `replay_external`. They change staged copies of the archived drivers, check the code 3 drain and full local list, and provide an affirmative terminal response in the simulated fixture only after asserting the masked number and receipt time are in the prompt. The archive independently checks the shop ledger, quota and journal before and after:

- `remote_only` retained one shop sale. Quota and database receipt count went from `[2, 0]` to `[3, 1]`; the database receipt allowed a later lookup to identify the settled event.
- `after_begin` retained zero shop sales. Quota and receipt count stayed at `[2, 0]`; a later lookup found no event or receipt. Both modes finished with no pending item and a repeat drain.

The first opt-in launcher reused a single disposable database. The quota receipt tests intentionally create an unlogged `OPERATOR_99` with a nonstandard schema, and 12 following API cases failed against that fixture. The tracked `-Mode postgres` runner gives each module a fresh guarded disposable database. At `f32e34e`, all five modules passed: 5 quota-receipt, 19 API-store, 5 customer-view, 32 API HTTP and 2 DB1 example cases. These runs cover all 43 cases skipped by the default suite. The correction was confined to the test launcher.

The test cluster shut down with `pg_ctl -m fast -w stop` (exit 0), and TCP port 55432 had zero listeners afterward. The final count found five databases matching the disposable naming pattern. Their ownership was unverified, so they were left in place and the count was reported to the coordinator.

The archived `after_stage` and `before_commit` modes were outside this replay scope. All verification used synthetic configuration, shop data and database records.

### Review follow-up on December 3

At `386f899`, Ruff format and lint passed. Mypy found no issues in 325 files, and the recovery contract module passed all 37 tests. The added assertions cover interrupted input, the exact confirmation answers, strict boolean approval, missing and naive start times, inclusive time bounds, unavailable receipt lookup, read-only journal access, and staging a legacy checkpoint. The list tests prove the timeout settings, database decode fallback and encoding fallback. The worker no-sale test confirms that a truthy answer leaves the event open.

The full default suites ran serially with scratch profiles and separate `--basetemp` paths. Review base `501d6f7` had 1,573 passed and 43 skipped. Candidate `386f899` had 1,586 passed and the same 43 skips. The JUnit comparison found 13 added cases and no vanished IDs, new failures, new skips or changed outcomes. Comparison with the original forge baseline `ba3161c` found 28 added cases and no other differences.

All nine review mutations triggered assertions on isolated copies of `386f899`. These mutations approved interrupted prompts, accepted answers starting with `y`, accepted truthy approvals, accepted naive or missing start times, rejected the inclusive start boundary, treated a receipt outage as absence, omitted SQLite read-only mode, or assumed a legacy checkpoint always had the start-time key. The interrupted-prompt mutation failed both interruption cases.

The tracked `-Mode postgres` runner passed all five modules on `386f899`, with 63 passes covering all 43 default-suite skips. The tracked `remote_only` and `after_begin` adapters each printed a PASS for three trials. The `journal_order` replay printed `PASS journal_order: three seeded trials with database commit-order checks`. The artifacts for this revision are under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\phase-qr-review-386f899`. [Replay launcher](../../tests/harness/replay_external.ps1) · [Opt-in module runner](../../tests/harness/postgres_contracts.py)

The blocking golden master exited 0 on `386f899`. Its log retained the PASS for all seven pairs and 56 exact business-file comparisons, both operator tables, and diagnostic signatures. The raw checker passed all seven scenarios, including stable quota and receipt state on the repeated drain. The cluster was stopped with `pg_ctl -m fast -w stop` and had no listeners on port 55432 afterward. The set of five databases matching the disposable naming pattern was the same before and after the run.

### Connection guard recheck

Both lookups resolve `psycopg2.connect` at call time, so a harness can install its database guard after importing the command. The connection preserves `PGOPTIONS` and appends the recovery statement timeout. A server or network that goes silent after connecting can still block the client because the statement timeout runs on the server. The lookup unit contracts exercise the patched connection and database and decode failures. The five opt-in PostgreSQL modules do not exercise the recovery command's lookup.

The tracked PostgreSQL runner gives each pytest child its own local profile and a 180-second limit. It passes the separately verified cluster directory for the views fixture. The golden master was not rerun for this correction because the change affects lookup and test isolation only.
