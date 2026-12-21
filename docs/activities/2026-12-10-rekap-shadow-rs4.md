# Rekap shadow reader tab (RS4)

## Progress

- Done. Moved the reader to a guarded tab in the operator's context. Added provenance, fixed navigation diagnostics, and the review cutoff. The same-context lifecycle and drain tests first failed against the prior behavior. Focused Firefox tests passed for isolated reading, refused navigation, login loss, tab failures, and active review.
- Done. The offline rerun passed 3,056 tests with 147 skips. All eight mutations were caught. The switch-off wire probe matched pre-HK Forge on all ten outputs. The final merchant login route addition passed the 17 focused classification tests.
- Done. Merged Forge `d2c0431` as `4408d85`, kept both sets of findings, and verified all ten switch-off outputs against merged Forge. The focused batch passed 634 cases. Its one intermittent legacy POST interrupt probe passed on an isolated rerun.
- Done. All 39 `run.ps1` cases and all 22 `replay_external.ps1` invocations passed with the same postmaster. The historical audit manifest was restored byte for byte. Released the test-cluster slot.
- Done. The RRS4 follow-up covers the direct login refusal, local frame signals, and a failed operator-request abort. It adds a 100 ms review event settle and separate reader-first refusal facts. All 693 Rekap cases passed, as did the offline wire comparison.
- Next. The owner runs pilot 5.

## F724 · VERIFIED · The reader uses one tab in the existing session

`BrowserReader.install()` checks the operator page, installs the context HTTP and socket routes, then opens a blank page. Only the new page drives the Rekap UI. `finish()` blocks pending work and closes the reader without running unload handlers. The context guard and socket protections last through account teardown. The loopback shop accepted the same session cookie in both tabs and recorded one login and one sale submit. A synthetic close failure left the comparison and sale intact. The account's context teardown still closed the page.

Pilot 4 established that the prior reader recorded a refused navigation and that the intended dashboard document was unseen. RS3's drain can also see a request after the goto has already failed. These results do not establish the causal order in the live run. [RS3 evidence](2026-12-09-rekap-shadow-rs3.md#f714--partial--a-navigation-the-page-starts-during-the-goto-gives-pilot-3s-fields-exactly)

## F725 · VERIFIED · Context refusals retain their source

`guard_aborts_by_source` counts refused operator main-frame, operator subframe, reader main-frame, reader subframe and unknown requests. An unreadable frame or a frame in another page remains `unknown`. A popup's first request is denied even when its frame is unavailable. A Firefox shop spy observed only the operator's initial document and the reader's permitted dashboard document while the pages attempted unrelated GETs, a sale POST, document navigations, a popup, a method override, a WebSocket upgrade, and a service worker registration. The context stayed blocked after the reader closed.

Operator traffic now falls under `guard_aborts.not_allowed` when no earlier branch applies. The `subframe` branch covers reader subframes. These branch counts cannot be compared directly with RS3 or pilot 4.

## F726 · VERIFIED · Refused documents have a fixed navigation class

`first_refused_navigation_class`, `first_refused_navigation_source`, and `first_refused_navigation_phase` describe the first observed refusal together. The class uses fixed shop route patterns, the two configured origins and browser scheme categories. A lookalike path stays `same_origin_other`. On the shared loopback origin, recognized shop documents win and known API data paths fall under `api_origin`. The browser may report an unexpected local document through a reader frame signal when there is no HTTP request. Only the exact blank signal can produce `about:blank`. Initialization of the reader's blank page is expected and is outside this signal.

The exact login cases include the merchant login document already modeled by the capture fixture. [Capture fixture](../../tests/integration/test_rekap_capture.py)

The `first_refused_reader_navigation_class`, `first_refused_reader_navigation_source`, and `first_refused_reader_navigation_phase` fields describe the first reader main-frame refusal. A prior operator or unknown refusal keeps its place in the any-source triple and leaves the reader triple available. A direct refusal of a reader login document sets `session_lost` and makes the comparison unavailable.

## F727 · VERIFIED · Dashboard visibility and refusal timing are independent

`intended_dashboard_seen` records whether the guard saw the first intended dashboard document during a reader goto or its drain. `intended_dashboard_status_class` records that request's response class if it was fetched. The RS3 dashboard fields still describe the last goto and its response. `before_goto` applies outside an active goto, including setup and the gaps between document reads. `in_goto` and `drain` distinguish an active goto from its post-error wait. A Firefox probe with an injected canceled goto delivered the operator request only during drain and sent nothing to the shop. Another Firefox probe recorded an operator navigation during a successful dashboard goto.

## F728 · VERIFIED · Session loss and active review leave comparison unavailable

`comparison_status: unavailable` is emitted for a lost session, a refused or failed-to-create tab, an ended comparison due to redirect or throttling, or an active outcome at review cutoff. The reason identifies the case. Direct login UI with a 2xx response, a blocked login redirect, and a refused dashboard response all produced one initial login and one sale in Firefox. The review cutoff considers observed unfinished writes and main-frame navigations on the operator page at the shop or API origin. The observer uses the same stock, receipt and attempt rules on both exits. A test left outcome traffic pending at review and verified no reader request was made. A receipt delivered after the observer cutoff could not change the recorded inputs.

On the review exit, Playwright gets a fixed 100 ms settle on the operator page before the observer checks for unfinished requests. The settle lets queued submit and main-frame receipt events reach the observer. An unfinished non-GET on either monitored origin can conservatively leave the comparison unavailable.

## F729 · VERIFIED · Writer, log and printer publish fixed evidence

The artifact and `account.rekap_shadow` event validate the class, source, phase, dashboard flag and response class. The printer validates them again using its own vocabulary. Source counters accept exact non-negative integers. Synthetic path, query, fragment and error-message sentinels were absent from all three surfaces. The dashboard redirect fixture sent a synthetic private query in Location. The guard classified the refusal without following or publishing that Location.

## F730 · UNVERIFIED · Pilot 5 needs owner evidence from the shop

### Pilot 5 checklist

1. Run the regular shadow-enabled pilot, then run `uv run --locked python -m scripts.rekap_shadow_evidence --day <date>` and read each operator's block.
2. Look for `intended_dashboard_seen: True` and `intended_dashboard_status_class: 2xx`. If it was unseen or had no response class, inspect the goto error and the first reader refusal class, source, and phase. Compare that triple with the first refusal from any source. A refusal during `drain` was observed after the goto failed.
3. Check that the report tile and read steps were reached. A completed comparison has day totals and attempt verdicts. If it stops later, record the fixed reason and `failed_step`, for example `report_tile`, `summary_read`, `report_read`, or `detail_read`.
4. For `comparison_status: unavailable`, check Rekap by hand after the run. Report the status class and reason, which can be `session_lost`, `reader_tab_open_failed`, `reader_tab_refused`, `redirect_blocked`, `shop_throttled`, or `review_outcome_in_flight`. Let an in-flight receipt settle before checking. Report `reader_tab_close_failed` separately because it can accompany a completed comparison.
5. Compare reader and operator web traffic under `guard_aborts_by_source`. Operator traffic now uses `not_allowed` when no earlier branch applies, and `subframe` covers reader subframes. RS3 and pilot 4 branch totals cannot be compared directly with pilot 5.

### Candidates kept

- One blank reader tab with the live context's original cookies and guard, plus a passive operator observer with a fixed cutoff.
- Source counts independent of the existing guard reasons, exact diagnostic classes, and first intended dashboard visibility separate from the last goto.
- The historical RS3 error probes explicitly initialize the shared-tab fixture in their test path. The new Firefox tests use the guarded reader lifecycle.
- Cancellation between Firefox creating a tab and `new_page()` returning it remains a recorded candidate. The guard is already installed, and context teardown closes the tab if `finish()` has no assigned page to close.

## Test mapping

| Evidence | Tests |
| --- | --- |
| Same context and login, reader closure, sentinel privacy and original sale | `test_reader_opens_and_closes_one_same_context_tab` |
| Active old tab, popup, bad origin, method override, socket, service worker and no extra sale submit | `test_operator_requests_never_reach_shop_before_during_or_after_read` |
| Browser timing with a successful goto and a controlled canceled goto | `test_firefox_pairs_refused_operator_navigation_with_goto_phase` |
| Exact patterns, origin overlap, blank frame signal and unknown popup | `test_navigation_class_uses_exact_route_and_origin`, `test_browser_signal_and_overlapping_origins_have_fixed_classes`, `test_first_popup_navigation_uses_unknown_tab_source` |
| Sign-out, refusal, failed creation, failed closure | `test_unavailable_reader_session_does_not_log_in_again`, `test_reader_tab_creation_failure_leaves_sale_completed`, `test_reader_tab_close_failure_leaves_sale_and_match_completed` |
| Review before outcome completes, late receipt cutoff, requests finished or failed | `test_active_review_outcome_skips_shadow_without_interrupting_it`, `test_transaction_evidence_keeps_same_cutoff_on_both_exits`, `test_finished_outcome_traffic_does_not_skip_review` |
| Writer and printer reject malformed telemetry | `test_new_values_outside_the_allowlists_are_not_written`, `test_writer_checks_each_refusal_value_even_when_others_are_valid`, `test_rs4_printer_checks_fields_and_count_types`, `test_allowlists_match_the_reader` |
| Prior Firefox navigation failure signatures | The two `test_interrupting_*_navigation_*` cases and the standalone RS3 probe retain the shared-tab fixture and assertions. |
| Direct login refusal under DEC-078 | `test_refused_direct_login_navigation_makes_comparison_unavailable` checks the abort, session loss, unavailable status and privacy. |
| Local reader frame signals and lifecycle | `test_reader_frame_signal_records_local_document_before_finish`, `test_frame_signal_ignores_operator_and_finished_reader` |
| Requests waiting for the sync dispatcher at the review boundary | `test_review_settle_dispatches_queued_outcome_before_cutoff` covers submit and receipt traffic. |
| Both refusal triples and sentinel protection | `test_reader_refusal_is_retained_after_operator_refusal`, `test_reader_refusal_writer_rejects_private_fields`, `test_rs4_printer_checks_fields_and_count_types` |
| Operator failure stays isolated and the write stays blocked | `test_operator_guard_abort_error_preserves_sale_and_fails_closed` forces a first abort error and verifies the retry, unchanged sale and reader match. |

The line references below use reviewed revision `c081f15`.

| Existing test ID or input | Old input or setup | RS4 input or setup | Intent preserved |
| --- | --- | --- | --- |
| `test_rekap_rs2_shadow_fix.py:685`, `test_guard_failure_request_names_the_request_kind[navigation_refused]` | `/login` | `/unknown` | DEC-078 classifies a refused login as `session_lost` and unavailable. An unlisted neutral route still tests `unexpected_route` and its request kind. |
| `test_rekap_rs3_goto_diagnostics.py:374`, `test_recorded_navigation_stops_are_named[refused_document]` | `/login` | `/unknown` | DEC-078 gives a refused login its own unavailable result. The original assertion still checks the `unexpected_route` stop. |
| `test_rekap_rs3_goto_diagnostics.py:401`, `test_first_navigation_stop_is_kept` | `/login` for the first refusal | `/unknown` for the first refusal | DEC-078 makes a refused login `session_lost` and unavailable. A neutral refusal still sets the original stop and lets the test check that later requests leave it in place. |
| `test_rekap_shadow.py:854`, `test_failed_sale_page_reads_do_not_end_the_comparison` | `run_pilot(stock_out=True)` | `run_pilot(stock_out=True, legacy_reuse=True)` | DEC-078 normally reads in its own tab. The shared-tab fixture retains the F670 operator UI-read failure that the existing assertions exercise. |
| `test_each_silent_abort_is_counted_under_its_branch_and_kind`, `subframe_navigation` and `subframe_ui_read` | A frame labeled `child` | An explicit fake frame owned by the reader page | Ownership is required to classify a reader subframe under DEC-078. The original branch and abort expectations are unchanged. |

## Red runs and mutations

- `uv run --locked python -m pytest --basetemp <scratch>/pytest tests/integration/test_rekap_shadow.py -k opens_and_closes -q` failed on `19c636a` with the reader on the operator page and no reader close. The same test passed after the lifecycle change.
- `uv run --locked python -m pytest --basetemp <scratch>/unit tests/unit/test_rekap_rs3_goto_diagnostics.py -k refusal_seen_only -q --tb=short` failed before the new refusal facts were implemented. It passed with source, class and phase recorded.
- A first writer mutation survived because the source and phase were invalid too. Three narrower cases now independently corrupt one value of the validated triple. Removing the class check then failed the corresponding test.

Each mutation below ran in isolation with `uv run --locked python -m pytest --basetemp <scratch>/mutation-<name> -q --tb=no --show-capture=no <test-id>`. It failed at least one intended check and was restored before the next run.

| Mutation | Test that failed |
| --- | --- |
| Install the HTTP route on the operator page instead of the context | `test_operator_requests_never_reach_shop_before_during_or_after_read` |
| Count the operator main frame as an operator subframe | `test_operator_requests_never_reach_shop_before_during_or_after_read` |
| Classify the report with a path prefix | `test_navigation_class_uses_exact_route_and_origin` |
| Send otherwise-allowed documents during drain | `test_drain_counts_every_request_and_sends_none_to_the_shop` |
| Leave the drain phase unset during the wait | `test_refusal_seen_only_in_drain_keeps_fixed_class_and_phase` |
| Accept any non-empty refusal class at the writer | `test_writer_checks_each_refusal_value_even_when_others_are_valid[class]` |
| Print refusal values directly instead of checking the allow-list | `test_rs4_printer_checks_fields_and_count_types` |
| Bypass the active-review skip | `test_transaction_evidence_keeps_same_cutoff_on_both_exits[True]` |

### RRS4 fix-up red runs and mutations

The new focused tests ran on the reviewed implementation before any production changes. The first mixed run reported six failures and four passes. One failure was a test fixture error because two fake frames compared equal by value. With distinct frame identities, the pre-change unit run gave five intended failures and four passes. The missing 100 ms event pump failed both queued-outcome tests. The missing reader-only triple failed the writer and retained-refusal tests, and the printer omitted those fields. Direct login, local frame observation, and operator abort recovery already worked on the pre-change code. Their red runs used the reviewer's mutations.

```powershell
uv run --locked python -m pytest --basetemp <scratch>/red-units tests/unit/test_rekap_rs3_goto_diagnostics.py tests/unit/test_rekap_pilot_observer.py tests/unit/test_rekap_shadow_evidence.py -k 'review_settle_dispatches or refused_direct_login or reader_frame_signal or frame_signal_ignores or reader_refusal or rs4_printer_checks' -q --tb=short --show-capture=no -p no:cacheprovider
```

After the fix, a focused run of those selectors plus the synthetic Firefox operator-abort case passed all 12 selected tests. Each mutation below was applied to a single source file, run against the named test and restored before the next run. Each command used `uv run --locked python -m pytest --basetemp <scratch>/mutation-<name> -p no:cacheprovider -q --tb=short --show-capture=no <test-id>`.

| Mutation | Target test and observed red result |
| --- | --- |
| `login_nav_not_session_lost` | `test_refused_direct_login_navigation_makes_comparison_unavailable` failed once because the stop was `unexpected_route`. |
| `frame_signal_ignored` | Both `test_reader_frame_signal_records_local_document_before_finish` cases failed because the reader did not record the local document. |
| `guard_failed_any_source` | `test_operator_guard_abort_error_preserves_sale_and_fails_closed` still saw one completed sale and two abort attempts, but failed because the reader comparison lost its match. |
| Remove the review settle | Both `test_review_settle_dispatches_queued_outcome_before_cutoff` cases failed because the operator-page event pump was absent. |
| Let the first operator refusal suppress the reader refusal | `test_reader_refusal_is_retained_after_operator_refusal` failed because the reader-specific class was absent. |
| Drop validation of the writer's reader class | `test_reader_refusal_writer_rejects_private_fields[class]` failed because the private class reached the writer output. |
| Print the reader class without the fixed vocabulary | `test_rs4_printer_checks_fields_and_count_types` failed because the printer emitted the synthetic sentinel. |

## Verification

Python tests ran with `PYTHON_DOTENV_DISABLED=1`, scratch `LOCALAPPDATA` and pytest base paths, and `PLAYWRIGHT_BROWSERS_PATH` pointing to the local browser installation. The following focused checks passed before the final broad run.

- `uv sync --locked` installed the locked environment.
- `uv run --locked ruff format --check .` and `uv run --locked ruff check .` passed. `uv run --locked mypy .` reported no issues in 329 files, with both changed Rekap modules added to the strict override.
- `npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-10-rekap-shadow-rs4.md docs/plans/2026-11-23-findings.md` reported zero issues.
- `uv run --locked python -m pytest --basetemp <scratch>/unit tests/unit -k rekap -q --tb=line` passed 591 tests before the final additional popup and writer cases.
- `uv run --locked python -m pytest --basetemp <scratch>/browser_next tests/integration/test_rekap_rs4_reader_tab.py tests/integration/test_rekap_shadow.py -k 'rs4_reader_tab or opens_and_closes or unavailable_reader_session or reader_tab_creation or reader_tab_close or beforeunload or interrupting_get_navigation or interrupting_post_navigation' -q --tb=line --show-capture=no` passed 13 tests.
- `uv run --locked python -m pytest --basetemp <scratch>/review tests/integration/test_rekap_shadow.py -k active_review_outcome -q --tb=line --show-capture=no` passed.
- `uv run --locked python -m pytest --basetemp <scratch>/fixture_retest 'tests/integration/test_rekap_capture_tags.py::test_standard_tag_matching_a_retained_key_publishes[chromium-output-False]' tests/integration/test_rekap_rs4_reader_tab.py -q --tb=short --show-capture=no` passed all four cases. The Firefox fixture reuses the existing Playwright dispatcher. The traffic test waits for the operator fetches while the dashboard transaction is routed, so navigating the old tab cannot cancel those test requests before the guard sees them.
- `uv run --locked python -m pytest --basetemp <scratch>/auth_class tests/unit/test_rekap_rs3_goto_diagnostics.py -k 'navigation_class_uses_exact_route or browser_signal_and_overlapping_origins' -q --tb=short` passed all 17 exact-route and origin cases.
- `uv run --locked python -m pytest --basetemp <scratch>/collect tests/unit tests/contract tests/integration --collect-only -q` collected 3,165 IDs from the `f8daad7` archive and 3,204 from RS4. Comparing the lists after stripping the archive directory prefix found 39 added IDs and no removed IDs.

### Switch-off wire comparison

The offline probe sends requests through the normal FastAPI ASGI entry point using fixed direct, crash and database-queue run records and report fixtures. The probe supplies the same run identifiers, timestamps and report contents on both revisions. It omits the shadow switch, while a synthetic shadow artifact exists on disk. The ten outputs comprise the OpenAPI body, three pairs of run and summary bodies, and three summary ETags. Each summary ETag also returns 304 on a repeat request. No output was normalized.

With the offline test environment described above, run the following from the candidate worktree where `$scratch` is a fresh scratch directory and `$baseline` is the Forge revision to compare.

```powershell
git archive --format=zip --output="$scratch/forge-src.zip" $baseline src
Expand-Archive -LiteralPath "$scratch/forge-src.zip" -DestinationPath "$scratch/forge-src"
uv run --locked python -I tests/harness/rekap_rs4_api_wire.py "$scratch/forge-src" "$scratch/forge-wire"
uv run --locked python -I tests/harness/rekap_rs4_api_wire.py . "$scratch/rs4-wire"
foreach ($file in Get-ChildItem -File "$scratch/forge-wire") {
    $candidate = Join-Path "$scratch/rs4-wire" $file.Name
    if ((Get-FileHash -LiteralPath $file.FullName).Hash -ne (Get-FileHash -LiteralPath $candidate).Hash) {
        throw "Response differs: $($file.Name)"
    }
}
```

The initial probe compared `f8daad7` and `72eaae2`. All ten files matched. The OpenAPI SHA-256 was `39319a5a688be503f99e468448e6e91f2b2bb7c63fbaf6c6e553571d5931b214`. The PostgreSQL harness runs generate their own run IDs and timestamps. They exercise case behavior in the shared-cluster slot. The offline comparison uses identical inputs to test response bytes independently of those generated values.

The broad offline rerun at `64ad19e` used the command below with the test database and shadow settings unset. The first broad attempt was interrupted before its summary. The rerun exited 0 in 2,343.47 seconds with 3,056 passed and 147 skipped. The additional merchant login case entered in `8d0a904` passed the focused run listed above.

```powershell
uv run --locked python -m pytest --basetemp <scratch>/full_retry tests/unit tests/contract tests/integration -q --tb=line --show-capture=no --junitxml=<scratch>/full-retry.xml -o cache_dir=<scratch>/pytest-cache
```

### Verification after the Forge merge

On merge revision `4408d85`, `uv run --locked ruff format --check --extend-exclude .rs4-scratch .`, `uv run --locked ruff check --extend-exclude .rs4-scratch .`, and `uv run --locked mypy --exclude '[.]rs4-scratch' .` passed. The two Ruff commands checked 340 formatted files and mypy checked 332 source files. The scope exclusions kept generated scratch inputs out of the checks.

```powershell
uv run --locked python -m pytest --basetemp <scratch>/merged tests/unit tests/contract/test_rekap_summary.py tests/integration/test_rekap_rs4_reader_tab.py tests/integration/test_rekap_shadow.py -k 'rekap and (not test_shadow_uses_same_session_without_changing_outcome)' -q --tb=short --show-capture=no
uv run --locked python -m pytest --basetemp <scratch>/legacy-retry tests/integration/test_rekap_shadow.py::test_interrupting_post_navigation_is_named_by_its_silent_branch -q --tb=short --show-capture=no
```

The first command reported 634 passes, 1 failure, and 1,655 deselections. In the legacy shared-tab POST interrupt probe, the reader matched because the synthetic `beforeunload` interruption did not occur in the batch. The same test passed alone in 38.10 seconds. Both the test and its assertions remain in the suite. The wire probe at `4408d85` matched all ten outputs from `d2c0431` without normalization.

The shadow-on Firefox cases produced two checked artifacts. The reader-tab case had one match and no errors. `scripts.rekap_shadow_evidence` printed `same_origin_other` from `operator_main_frame` in `before_goto`, one operator main-frame refusal, and an intended dashboard document seen with a `2xx` response. The active-review case had `comparison_status` unavailable and `intended_dashboard_seen` false.

### Switch-off golden master

After the coordinator granted the slot, the harness preflight verified the loopback host and port and the disposable database name allow-list. The replay validated the test cluster identity. The shadow switch was unset.

```powershell
& 'C:/Program Files/PostgreSQL/18/bin/pg_isready.exe' -h 127.0.0.1 -p 55432
powershell.exe -NoProfile -File tests/harness/replay_external.ps1 -Mode golden -Output <fresh-rs4-output>/replay-golden
```

The golden run exited 0 after 611.76 seconds. It passed seven pairs, 56 business-file comparisons, both operator tables and diagnostic signatures. All seven raw comparisons passed with eight files each. The wrapper's before and after evidence matched PID `1456` and creation time `2026-12-10T19:59:09.4481439Z`. The independent post-case check matched the same identity.

### Switch-off API harness

All 20 `api_*` cases from the `run.ps1` validation set exited 0. Each invocation used the following command with `TASKBOT_REKAP_SHADOW` unset. The parent launcher did not pass operational dotenv to any child. Each case's sibling `.postmaster.json` and independent post-case observation matched the golden master's PID and creation time.

```powershell
powershell.exe -NoProfile -File tests/harness/run.ps1 -Case <api-case> -Port 0 -Artifact <fresh-rs4-output>/<api-case>
```

### Remaining CLI and replay cases

The same `run.ps1` command passed all 18 regular non-API cases. The 22 replay invocations covered `golden`, `paired`, all seven `routes` cases, `month`, all four `persistence` cases, all five `recovery` cases, both `workers` cases, and `postgres`. Every invocation exited 0. Both `type_nib` commands passed on their first run. The `postgres` replay passed its five suites with 6, 25, 10, 66, and 2 tests respectively.

```powershell
powershell.exe -NoProfile -File tests/harness/run.ps1 -Case <regular-case> -Port 0 -Artifact <fresh-rs4-output>/<regular-case>
powershell.exe -NoProfile -File tests/harness/replay_external.ps1 -Mode <mode> -Output <fresh-rs4-output>/<label>
powershell.exe -NoProfile -File tests/harness/replay_external.ps1 -Mode <mode> -Case <case> -Output <fresh-rs4-output>/<label>
```

The historical `review_audit` ordinarily rewrites the shared T5 verification manifest. I saved its original bytes before running the audit. The first audit passed its catalog checks, then the restoration helper failed because PowerShell passed an empty backup path to `File.Replace`. I restored and verified the original bytes, then reran the audit with an explicit disposable backup path. The retry exited 0, reported 60 historical review runs and 45 development folders, and preserved the original manifest hash. The extra development folder was the first audit's temporary output. Both attempts had complete postmaster evidence.

```powershell
powershell.exe -NoProfile -File tests/harness/run.ps1 -Case review_audit -Artifact <verification>/t5-review-audit-rs4-<stamp>
```

Every case recorded the same postmaster PID and creation time before and after, and the final independent check matched that identity. The coordinator was notified that the slot was released. No live shop run was part of the verification.

### RRS4 fix-up verification

The production and test changes are in `d7bcc3a`. The full Rekap selector included unit, integration, and contract tests. It exited 0 with 693 passes in 1,533.76 seconds.

```powershell
$files = @(rg --files tests -g 'test_rekap_*.py')
uv run --locked python -m pytest --basetemp <scratch>/rekap @files -q --tb=short --show-capture=no -p no:cacheprovider --junitxml=<scratch>/rekap.xml
```

The switch-off wire probe above matched all ten outputs against Forge `d2c0431`. The OpenAPI SHA-256 was `39319a5a688be503f99e468448e6e91f2b2bb7c63fbaf6c6e553571d5931b214`. Ruff format and lint, mypy, and markdownlint passed. UC held the cluster slot during the fix-up. The database harness and external golden results above are from the earlier RS4 revision.

## Changed files

- [Reader](../../src/business_workflow/operator_run/rekap_reader.py), [shadow run and pilot observer](../../src/business_workflow/operator_run/rekap_run.py), [published reason vocabulary](../../src/shared/rekap_shadow_summary.py), [evidence printer](../../scripts/rekap_shadow_evidence.py), and [mypy configuration](../../pyproject.toml).
- [Firefox reader guard cases](../../tests/integration/test_rekap_rs4_reader_tab.py), [shadow workflow cases](../../tests/integration/test_rekap_shadow.py), [historical probe](../../tests/integration/rekap_rs3_goto_probe.py), [observer tests](../../tests/unit/test_rekap_pilot_observer.py), reader diagnostics tests, and [evidence printer tests](../../tests/unit/test_rekap_shadow_evidence.py).
- [Loopback shop fixture](../../tests/harness/worker_shop.py), [Rekap fixture](../../tests/harness/rekap_fixture.py), and [switch-off API wire probe](../../tests/harness/rekap_rs4_api_wire.py).
- This activity note and [findings index](../plans/2026-11-23-findings.md).

## Limitations

- The test shop models login sharing with a cookie. The live shop may also depend on tab-local state. No live shop was contacted by this worker.
- Firefox only reports requests and navigation signals delivered to Playwright. A popup or request with no readable frame still contributes to `unknown`, but a main-frame classification requires evidence of a main frame.
- The active-review cutoff covers the request types stated under F728. It cannot report an outcome that the shop has not yet emitted or one carried only in an application message.
