# Dashboard overlay stopped customer entry

## F460 · VERIFIED · A visible tile concealed a blocked dashboard

Agent A supplied the incident timeline from the 2026-12-03 run. Operator 02
processed 106 customers. Nine completed, 17 reached max quota, and 80 ended in
error. One isolated error was a confirmation timeout. The final 79 customers
errored consecutively. Operator 01 was unaffected.

- At 12:55:00, a completed sale returned to the dashboard.
- At 12:55:01, the next attempt opened Catat Penjualan, filled the customer
  form and clicked LANJUTKAN PENJUALAN.
- At 12:55:27, the precheck timed out after 10 seconds without a known
  customer state. The run captured no screenshot of the unknown screen.
- The first retry found the input already visible and then could not find
  LANJUTKAN PENJUALAN. The second retry timed out clicking Catat Penjualan.
  Playwright saw a visible, enabled and stable tile with another subtree
  intercepting pointer events.
- The rest of the queue repeatedly timed out on the same tile. Three
  five-second click attempts took approximately 18 seconds per customer.

`Dashboard.ensure_on_dashboard` accepted a visible tile before Playwright had
checked whether the tile could receive pointer events. Error recovery therefore
returned without taking the hard-navigation fallback. The synthetic Chromium
reproduction reached the same intercepted-click timeout before and after the
baseline recovery call on `f5a6884`.

## F461 · VERIFIED · Recovery checks dashboard actionability

`Dashboard.ensure_on_dashboard` probes the tile with a trial click. Recovery
uses the existing return, home and close controls with exact labels, excludes
form-submit buttons and tries Escape if the tile is still blocked. A final
failed trial raises a dashboard error. `SessionRecoveryService` then navigates
to the configured shop URL, checks for login, and requires an actionable
dashboard after navigation or reauthentication.

All direct callers share the stricter readiness check.

- `SessionRecoveryService.handle_session_recovery` now reaches its hard
  fallback when the visible tile is still blocked. Its post-navigation check
  detects a persistent block. `restore_logged_out_session` keeps the existing
  retry limiter and login steps, then checks actionability.
- `Dashboard.reset_nik_input_or_return_to_dashboard` still resets a visible
  input. Its dashboard fallback can now dismiss an overlay or raise. This
  covers the precheck modal and customer-data prompt mixins that use it.
- The customer update success branch of `handle_pre_checks` requires a usable
  dashboard before restarting the same customer. Existing update error
  handling still receives cleanup failures.
- `_skip_nik_parsing_failure` still records the skip before browser cleanup.
  The stricter check can route a blocked dashboard to its existing recovery
  outcome after that record.

Navigation failures and unknown customer states capture the screen before
recovery. They reuse the confirmation screenshot's run directory, customer
filename formatter and retention. The diagnostic event records a visible
dialog's role and title when the title matches a static shop label. Other
titles are redacted in the log because a title can contain customer data.

## F462 · VERIFIED · Persistent dashboard failures stop the account

Three consecutive queue entries whose pre-sale navigation fails and
whose hard recovery cannot restore the dashboard stop the account. A successful
recovery can still retry the same customer. Three unrecoverable entries allow
two opportunities for a transient failure to clear, and cap the number of
error rows created by a persistent block. Any intervening normally handled
customer resets the streak. A confirmation timeout uses the existing
confirmation path and does not enter this policy.

The attempted customer keeps one error row for the original failure. The
remaining customers never reach `start_item`. Account finalization uses the
existing remaining-count and report flow. `batch_store.record_run_results`
returns claimed items without outcomes to pending with the attempt count
unchanged. Database-queue runs reselect from DB2 on the next run, so an
unattempted customer remains eligible subject to the usual selection rules.
Sale submission, confirmation and quota delivery code were outside the change.

## F463 · VERIFIED · Browser regression and patch reach

The initial implementation revision was `86d0cf4`. The focused browser and confirmation
run passed eight cases. Chromium covered an intercepted pointer over a visible
tile, exact close and Escape, hard navigation, reauthentication, an overlay
that survives hard navigation, a reset of the failure streak, and screenshots
and privacy checks for unknown customer state. The contract case confirmed
that an isolated confirmation timeout records one error, submits that sale
once and continues to the next customer.

Five deliberate mutations each failed the selected test with pytest exit 1.
The original files were restored after every run.

- Replacing the initial trial click with a visibility check left the next
  real click intercepted in
  `test_visible_tile_blocked_after_customer_recovers_on_hard_navigation`.
- Removing Escape caused the Escape dismissal case to navigate away when it
  should have dismissed the overlay in place.
- Skipping the final dashboard trial after hard navigation started the
  fourth customer in `test_persistent_overlay_stops_queue_after_three_customers`.
- Raising the cutoff from three to four also started the fourth customer in
  that test.
- Removing the reset after successful processing prevented a later customer
  from starting in `test_usable_dashboard_breaks_consecutive_failure_streak`.

A separate patch probe checked module identity at the old and moved
transaction processor, dashboard and session recovery paths. Patches applied
at the old processor path replaced the dashboard and recovery factories
actually called by the processor. A patch at the old dashboard class path
intercepted the real session service's readiness call.

## F464 · VERIFIED · Initial verification gates

The first full suite on `86d0cf4` found one changed ID. The fake locator in the
customer-data close wrapper treated a trial click as a real click and lacked
locator intersection. The real Chromium home-return case passed. Revision
`e139460` updates the fake to model the new calls, preserves the existing
assertions, and checks that the tile was probed before and after returning home.
All 24 tests in the wrapper file passed after this correction.

The serial default suite passed 1,654 tests with 108 skips on `e139460`.
The baseline `f5a6884` passed 1,646 tests with 108 skips. The JUnit comparison
found eight added IDs, zero vanished IDs, zero status changes and zero new
failures or skips. The comparator exited 1 because it treats added IDs as
a difference. Ruff format and lint, mypy and Markdown lint passed.

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
uv sync --locked
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-03-overlay-error-loop.md docs/plans/2026-11-23-findings.md

# Before implementation, from f5a6884 with the new test file present.
uv run --locked python -m pytest tests/integration/test_dashboard_overlay_recovery.py::test_visible_tile_blocked_after_customer_recovers_on_hard_navigation --basetemp "$env:TEMP/taskbot-overlay-red-py" -q

# Run the default suites serially, from f5a6884 and e139460 respectively.
uv run --locked python -m pytest --basetemp "$env:TEMP/taskbot-overlay-base-py" --junitxml "$env:TEMP/taskbot-overlay-base.xml" -q
uv run --locked python -m pytest --basetemp "$env:TEMP/taskbot-overlay-final-py" --junitxml "$env:TEMP/taskbot-overlay-final.xml" -q
uv run --locked python scripts/compare_junit.py "$env:TEMP/taskbot-overlay-base.xml" "$env:TEMP/taskbot-overlay-final.xml"
```

### Dummy-shop and golden-master replay

With the coordinator's exclusive slot, the detached PostgreSQL 18 startup
was checked against the expected `taskbot_phase1` data directory and the
loopback endpoint `127.0.0.1:55432`. The tracked harness launches the dummy shop
and provisions allow-listed disposable databases for its own runs. The evidence
directory is
`%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/overlay-e139460-20261203-144922`.
The five case logs, golden replay log and inventory logs each identify the
full commit tested.

The `after_confirm`, `after_commit`, `journal_order`, `unclear` and `close`
cases each exited 0. The first cluster launch waited on the Windows process
tree after PostgreSQL became ready. It was stopped before any harness ran.
The successful launch waited for the launcher process alone.
The blocking golden master passed on the first replay, with seven pairs,
56 exact business-file comparisons and seven raw checks. The before and after
inventories matched by name and OID for the same five databases. Fast shutdown
exited 0, `pg_ctl status` reported no server and `pg_isready` got no response.

```powershell
# Use a fresh evidence directory under the verified cluster's verification folder.
$v = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification"
$evidence = Join-Path $v ("overlay-e139460-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
New-Item -Path $evidence -ItemType Directory
foreach ($case in 'after_confirm', 'after_commit', 'journal_order', 'unclear', 'close') {
    & ./tests/harness/run.ps1 -Case $case -Artifact "$evidence/run-$case"
}
& ./tests/harness/replay_external.ps1 -Mode golden -Output "$evidence/external-golden"
```

## F465 · VERIFIED · Review follow-up

The review found a fatal account error when a pre-sale click outside customer
navigation failed under a persistent overlay. The recovery handler now also
records the original pre-sale error and counts a hard recovery failure toward
the same threshold. The handler checks whether sale submission has started.
An error that reaches the outer boundary and cannot be recovered ends the
queue with the same stop reason. A successful outer-boundary recovery resets
the streak.

When returning home after a customer update, the dashboard check defers a
visible registration-limit modal to the existing precheck detector. That
detector owns its classification and dismissal. The browser test includes
an Escape handler and a close button, and requires the detector to still see
the modal after the dashboard check.

The clean stop now carries `dashboard_unusable` through account metadata,
the CLI run summary, the persisted API run status and the API summary. The
account status remains `completed_with_errors` with the existing remaining
count, and the stop reason is a fixed public value.

The focused review run passed 253 tests. The tests verified a persistent
overlay after an unknown state and after an intercepted precheck click, and
checked the reason in run metadata and through the summary HTTP route.
Four temporary mutations failed their selected tests with exit 1.

- Clearing the unknown-state flag caused retry events even though hard
  recovery had failed before a retry could begin.
- Omitting the streak reset after successful outer-boundary recovery
  prevented a later customer from starting.
- Allowing explicit submit-type buttons clicked a fixture submit control.
- Disabling registration-limit preservation removed the modal before the
  existing detector could classify it.

The first full review run on `15af62b` caught the stale OpenAPI document.
`uv run --locked python scripts/export_openapi.py` regenerated the committed
schema. The generated diff adds only the optional summary status reason.

## F466 · VERIFIED · Final verification

On `9dbf0a2`, all five OpenAPI tests passed, and the serial default suite
passed 1,660 tests with 108 skips. Compared with `f5a6884`, the JUnit reports
showed 14 added IDs, zero vanished IDs, zero changed outcomes and zero new
failures or skips. The comparison exited 1 for the added IDs. Ruff format
and lint, mypy and Markdown lint passed.

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
uv run --locked python -m pytest tests/contract/test_api_openapi.py --basetemp "$env:TEMP/taskbot-overlay-openapi-py" -q
uv run --locked python -m pytest --basetemp "$env:TEMP/taskbot-overlay-reviewed-rerun-py" --junitxml "$env:TEMP/taskbot-overlay-reviewed-rerun.xml" -q
uv run --locked python scripts/compare_junit.py "$env:TEMP/taskbot-overlay-base.xml" "$env:TEMP/taskbot-overlay-reviewed-rerun.xml"
```

On `9dbf0a2`, the five dummy-shop cases exited 0 again. The blocking external
golden master passed on its first replay with seven pairs, 56 exact
business-file comparisons, and seven raw checks. The logs are under
`%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/overlay-9dbf0a2-20261203-151308`
and record the full tested revision in each case and replay log.

For both cluster turns, the five pre-existing test databases matched by
name and OID before and after the harness. Final shutdown exited 0.
`pg_ctl status` returned 3, `pg_isready` returned 2, and the test data directory
had no postmaster PID file.

## F493 · VERIFIED · Combined with the unconfirmed-sale fix

Branch `refido/safety-fixes` merges this fix into
`refido/unconfirmed-keeps-event` (`daec096`) and integrates `forge` `e490787`
(`32978ec`). The details are in the
[unconfirmed-sale note](2026-12-03-unconfirmed-sale-keeps-event.md), F490 to
F492.

- A possible sale takes precedence over the dashboard stop. When an unconfirmed
  sale is followed by `DashboardRecoveryError`, the run ends as
  `needs_review` with the open event kept, never as `dashboard_unusable`.
  Without a pending sale, the stop described in F462 and F465 is unchanged.
- `test_isolated_confirmation_timeout_does_not_stop_next_customer` became
  `test_isolated_pre_sale_error_does_not_stop_next_customer`, because a
  confirmation timeout now stops the operator for review.
- The review gaps T1 (M11, outer-handler recovery) and T2 (M14, the
  `sale_submission_started` re-raise) now have tests, and both mutations fail
  them. P1 is fixed: after the submission starts, no error is retried
  (F491).
- The browser and contract tests added by this fix pass unchanged on the
  combined tree.
- On `f0da2a8` the five dummy-shop cases, the five recovery replays, the
  opt-in PostgreSQL contracts and the blocking golden master passed (F492).
  The `unclear` case now expects the receipt check instead of
  `completed_with_errors`.
