# T2 browser test migration

Branch `refido/tests-t2` starts at `4101e6a`. The external golden master was
outside this verification run because the change contains only tests, their
strict mypy entries and documentation. The existing golden-master gate stays
blocking when applicable.

## Replay

Copy the T0/T1 `tests-t0t1-0cbe93a/suite.ps1` runner into a new branch-specific
verification directory. Point its project path at the T2 worktree. The recorded
runs used `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/tests-t2-4101e6a`
and the runner's separate test database for each invocation. The runner
verifies the cluster and allow-listed database, checks for operational dotenv
files in the worktree and its ancestors, and sets `PYTHON_DOTENV_DISABLED=1`.

```powershell
$root = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification"
$r = "$root/tests-t2-4101e6a"
$baseline = "$root/tests-t0t1-0cbe93a/review-full-junit.xml"
& "$r/suite.ps1" -Stage current -Label t2a-focus -TestPaths @('-p','no:html','tests/unit/test_customer_page_objects.py')
& "$r/suite.ps1" -Stage current -Label t2a-full -TestPaths @('-p','no:html')
uv run --locked python scripts/compare_junit.py $baseline "$r/t2a-full-junit.xml"
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-01-test-migration-t2.md docs/plans/2026-11-29-plan-playwright-test-migration.md
git diff --check
git diff --stat 4101e6a -- . ':!tests' ':!docs' ':!pyproject.toml'
```

Use fresh runner labels for a replay. The comparator reports differences with
exit 1 when passing IDs have been added. Check the listed IDs and status.

## T2a · Customer update form

`tests/conftest.py::synthetic_page` uses the pytest-playwright context factory
for per-case teardown and trace support. It disables service workers and aborts
routed browser requests outside `about:` and `data:`. An init script rejects
WebSocket construction before a connection starts. Cases load inline HTML with
`Page.set_content`. Playwright's separate API request clients bypass page routing.

The customer update form tests capture real clicks and the submitted values.
They check exact day selection alongside an inexact match, verify the mapped
city, day, month and year, and assert one submit followed by a visible
confirmation dialog. The attempted second submit rejects the hidden or detached
form and adds zero clicks.

Added IDs in `tests/unit/test_customer_page_objects.py`:

- `test_browser_update_form_maps_state_and_submits_once[chromium-hidden]`
- `test_browser_update_form_maps_state_and_submits_once[chromium-detached]`

The focused run passed all 7 cases. The full run passed all 1,541 cases.
The two IDs above were the only additions versus the 1,539-case reference.
There were zero new failures, vanished IDs or skips. Ruff format (300 files),
Ruff lint, mypy (297 files) and Markdown lint passed.

### Proposed retirements

- **Keep** `test_customer_update_form_maps_fields_and_submits_exactly_once`
  for its assertion that the confirmation locator is never queried. In
  `test_browser_update_form_maps_state_and_submits_once[chromium-hidden]`,
  the city fill and three option names map to the submitted DOM values and
  the exact ordered option click sequence. The one submit and absence of a
  confirmation action map to the exact browser click log with the confirmation
  dialog still visible.

All existing cases are retained. Owner review is pending for any future
retirement.

## T2b · Warning modals

The pilot commit was `7782b09`. The warning batch uses its shared fixture.
Replay the commands above with prefix `warning` and the focused path
`tests/unit/test_simple_warning_modal.py`.

The focused run passed 74 cases. The full run passed 1,547 cases. The six
warning cases and the two pilot cases were the only additions. No failures,
skips or vanished IDs were reported. Ruff format (300 files), Ruff lint, mypy
(297 files) and Markdown lint passed.

The new IDs in `tests/unit/test_simple_warning_modal.py` use
`test_browser_warning_reads_closes_and_resets_once` with these suffixes:

- `[chromium-standard-cannot_transact_at_base]`
- `[chromium-standard-invalid_registered_nik]`
- `[chromium-standard-unusual_transaction]`
- `[chromium-title-or-reason-fallback-cannot_transact_at_base]`
- `[chromium-title-or-reason-fallback-invalid_registered_nik]`
- `[chromium-title-or-reason-fallback-unusual_transaction]`

### Proposed warning retirements

For each original domain suffix `[kind]`, the related page case is
`test_browser_warning_reads_closes_and_resets_once[chromium-standard-kind]`.

- **Keep** `test_absent_returns_none_without_action[kind]` for the default
  6000 ms detection wait and absent-modal log. The related page case's repeat
  call checks the absent result and total action count.
- **Keep** `test_wrapper_read_dismiss_reset_and_repeated_invocation[kind]`
  for the reset action name and the reset and dashboard log arguments.
  The related page case asserts the returned reason, dismissed target,
  unchanged other dialogs, cleared input and exact click/reset order.
- **Keep** `test_message_timeout_falls_back_to_title[kind]` for its injected
  timeout and padded-title whitespace stripping assertions. The browser case
  exercises the missing message selector for invalid customer number and unusual
  transaction. The base restriction's page cases distinguish the lowercase
  title read from the canonical missing-title fallback and assert each log.

## T2b · Customer type

The warning commit was `90ce689`. Replay with prefix `customer-type` and
focused path `tests/unit/test_customer_type_modal.py`.

All 52 focused cases and 1,551 full-suite cases passed. The comparator listed
12 added IDs across the three batches and zero new failures, vanished IDs
or skips. Ruff format and lint, mypy and Markdown lint passed.

New suffixes for `test_browser_customer_type_selects_then_continues_once`:

- `[chromium-household-priority]`
- `[chromium-micro-portal]`
- `[chromium-generic-radio]`
- `[chromium-delayed-visual-selection]`

### Proposed customer type retirements

- **Keep** `test_selection_and_continue_success` for the selection log,
  diagnostics checkpoint, polling hook and transaction-ready follow-up.
  `[chromium-household-priority]` confirms the checked state and the exact
  action sequence with the micro option first in DOM order.
- `test_continue_button_portal_fallback` maps to `micro-portal`, with one live
  exact click outside the dialog in an aria-hidden wrapper.
- **Keep** `test_delayed_selection_and_continue_button` for the 700 ms
  simulated elapsed time and exact polling intervals. `[chromium-delayed-visual-selection]`
  verifies visible Terpilih while the native input stays unchecked, then waits
  for the button to render.
- **Keep** `test_continue_observes_transition_without_acting_on_other_domain[consent]`
  for the exact 500 ms delayed transition. In the four page cases the consent
  page appears while the existing modal remains visible, with zero consent
  clicks. `test_repeated_invocation_after_modal_disappears` maps to the second
  invocation after removal in each page case.

## T2b · NIB reminder

Commit `5ee768f`. The resumed batches use the copied runner in
`%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/tests-t2-f1626a3`.
Use that directory as `$r` in the replay commands, with the same T0/T1
reference. The runner confirmed the test cluster on `127.0.0.1:55432`
and created an allow-listed fixture database for each command.

Run `nib-focus` against `tests/unit/test_dashboard_nib.py`, then `nib-full`
against the full suite. All 32 focused and 1,555 full cases passed. The
comparator listed 16 additions including the 12 earlier T2 cases. It found
zero new failures, vanished IDs, changed outcomes or skips. Ruff format
(300 files), Ruff lint and mypy (297 files) passed.

Added IDs for `test_browser_nib_resolves_only_the_live_exact_reminder`:

- `[chromium-absent]`
- `[chromium-continued]`
- `[chromium-initial-close]`
- `[chromium-delayed-close]`

The shared browser fixture renders a hidden exact reminder, a visible
inexact reminder and an independent customer-data dialog. The handler
records zero, one or two exact clicks, waits for the delayed transition,
and leaves the unrelated dialogs visible.

### Proposed NIB retirements

- **Keep** `test_nib_not_present_does_not_click` for the 6000 ms default
  detection wait. `[chromium-absent]` covers the `not_present` outcome and
  zero clicks.
- **Keep** `test_nib_delayed_success_uses_real_poll_loop` for the exact four
  250 ms waits. `[chromium-continued]` covers delayed dismissal, the final
  outcome and one click.
- `test_nib_tutup_outcome_is_confirmed[initial]` and
  `test_nib_tutup_outcome_is_confirmed[delayed]` map to
  `[chromium-initial-close]` and `[chromium-delayed-close]` for the exact
  action order, close outcome and confirmed disappearance. The `[immediate]`
  case covers the click arguments and hidden wait. The separate retry-budget
  and injected-error cases stay in pytest.

## T2b · Customer-data close wrapper

Run `close-focus-final` against `tests/unit/test_customer_data_close_wrapper.py`,
then `close-full` against the full suite. All 24 focused and 1,559 full cases
passed. The comparator listed 20 cumulative additions and zero new failures,
vanished IDs, changed outcomes or skips. Ruff format and lint and mypy passed.

The case `test_browser_customer_close_wrapper_keeps_nib_independent` adds
`[chromium-absent]`, `[chromium-continue]`, `[chromium-reset]` and
`[chromium-home]`. Each checks the exact click and input events, including
whether the customer number is preserved, cleared or absent. The competing NIB dialog
remains visible throughout.

### Proposed close wrapper retirements

- **Keep** `test_no_customer_modal_does_not_touch_nib[None|continue|close]`
  for the 123 ms detection-timeout pass-through and all three NIB states.
  `[chromium-absent]` covers zero actions and preserved input with one
  synthetic NIB dialog.
- **Keep** `test_customer_continue_preserves_nik_and_allows_transaction` for
  the exact 2000 ms and 7000 ms waits and empty diagnostic sequence.
  `[chromium-continue]` verifies one continue click, confirmation by modal
  removal, the live order button and preserved input.
- **Keep** `test_customer_only_dismisses_and_resets_without_nib_detection`
  for the absence of NIB locator waits and the exact customer and input waits.
  **Keep** `test_both_modal_states_only_close_customer_data` for both
  independently modeled NIB states and the empty NIB diagnostic sequence.
  `[chromium-reset]` checks the close reason, one modal close, cleared input
  and an untouched NIB dialog.
- `test_reset_falls_back_to_dashboard_when_nik_input_is_absent` maps to
  `[chromium-home]` for one modal close, one return action and the visible
  dashboard tile. The injected timeout and exception cases remain in pytest.

## T2b · Page objects

The close-wrapper commit was `6f82e69`. Run `pages-focus-final` against
`tests/unit/test_page_objects.py`, then `pages-full` against the full suite.
All 30 focused and 1,565 full cases passed. The comparator listed 26
cumulative additions and zero new failures, vanished IDs, changed outcomes
or skips. Ruff format and lint and mypy passed.

Added IDs in `tests/unit/test_page_objects.py`:

- `test_browser_sale_entry_dismisses_autocomplete_before_continue[chromium]`
- `test_browser_registration_blocker_defers_sale_and_closes_exact_target[chromium]`
- `test_browser_customer_information_uses_only_the_visible_card[chromium-visible]`
- `test_browser_customer_information_uses_only_the_visible_card[chromium-missing]`
- `test_browser_customer_type_pause_observes_checked_radio_before_continue[chromium]`
- `test_browser_inline_blocker_precedes_visible_order_form[chromium]`

### Proposed page object retirements

- **Keep** `test_catat_penjualan_clicks_wait_for_ui_states_not_network_idle`
  for the `load_state=None` arguments on both clicks. The related
  `test_browser_sale_entry_dismisses_autocomplete_before_continue` verifies the
  delayed form, one tile click, entered value, Escape on a real overlay
  and one continue click.
- `test_catat_penjualan_defers_existing_registration_limit_without_clicking`
  and `test_registration_request_limit_beats_stale_customer_update_modal` map to
  `test_browser_registration_blocker_defers_sale_and_closes_exact_target`.
  The blocker wins with zero sale actions, the scoped exact close fires once,
  and the customer-data modal stays visible.
- **Keep** `test_registration_request_limit_close_uses_scoped_tutup_once`
  for the exact click arguments and 7000 ms hidden wait.
- **Keep** `test_penjualan_reads_customer_information_from_scoped_values`
  for the 750 ms waits on the heading and each field. **Keep**
  `test_penjualan_returns_empty_customer_information_when_section_is_missing`
  for the assertion that no field is read if the heading is missing.
  The page cases verify normalized card values, ignored decoys and the empty result.
- **Keep** `test_customer_type_pause_is_after_confirmed_selection_and_before_continue`
  for the exact checkpoint sequence.
  `test_browser_customer_type_pause_observes_checked_radio_before_continue`
  verifies the live radio state and the continue action count.
  The hook sees a checked radio with zero continue clicks, then one click
  closes the dialog.
- `test_inline_transaction_blocker_is_a_known_customer_entry_outcome` maps
  to `test_browser_inline_blocker_precedes_visible_order_form`. The real
  blocker wins over the visible order form, which becomes ready after hiding it.

## T2b · Sale signals

The page-object commit was `14822c7`. Run `sale-signals-focus` against
`tests/unit/test_success_detector.py` and
`tests/unit/test_transaction_outcome.py`, then `sale-signals-full`.
All 20 focused and 1,573 full cases passed. The comparator listed 34
cumulative additions and zero new failures, vanished IDs, changed outcomes
or skips. Ruff format and lint and mypy passed.

The stage tests use a running synthetic CAPTCHA with hidden selector and
text decoys. Each test observes exactly one stage event with
`transaction_confirmed=False`. The sale tests independently confirm the
explicit return-home marker and the precedence of visible rejection and
stock evidence. The outcome checks assert zero clicks.

Added IDs:

- `test_success_detector.py::test_browser_success_detector_observes_captcha_stage_only[chromium-selector]`
- `test_success_detector.py::test_browser_success_detector_observes_captcha_stage_only[chromium-text]`
- `test_success_detector.py::test_browser_success_detector_observes_captcha_stage_only[chromium-root_hidden]`
- `test_success_detector.py::test_browser_success_detector_observes_captcha_stage_only[chromium-detached]`
- `test_transaction_outcome.py::test_browser_sale_confirmation_requires_visible_return_home[chromium]`
- `test_transaction_outcome.py::test_browser_sale_blocker_takes_precedence_over_visible_stale_success[chromium-inline-stock]`
- `test_transaction_outcome.py::test_browser_sale_blocker_takes_precedence_over_visible_stale_success[chromium-inline-quota]`
- `test_transaction_outcome.py::test_browser_sale_blocker_takes_precedence_over_visible_stale_success[chromium-stock-dialog]`

### Proposed sale signal retirements

- **Keep** `test_success_detector_waits_once_for_competing_success_signals`
  for exactly one `wait_for_function` call with a 3500 ms timeout and 100 ms
  polling. The selector and text cases verify the visible browser signals
  while the root stays present.
- `test_root_disappearance_only_reports_captcha_stage_completion` maps to
  the hidden and detached cases for the stage-only evidence record.
- **Keep** `test_waits_for_explicit_success_after_captcha_finishes` for the
  two polling waits before confirmation. **Keep**
  `test_missing_success_times_out_instead_of_completing` for the exact total
  250 ms wait budget. `test_browser_sale_confirmation_requires_visible_return_home`
  verifies the timed-out hidden marker and delayed visible confirmation.
- The two `test_existing_business_rejections_keep_their_kind` parameters and
  `test_stock_empty_modal_is_a_stop_outcome` map to the matching inline and
  dialog cases of `test_browser_sale_blocker_takes_precedence_over_visible_stale_success`.
  The expected status, reason and evidence survive a visible stale success marker.
  Existing exception, clock and customer-update assertions stay in place.

## T2b · Interaction diagnostics

The sale-signal commit was `8ef3b44`. Run `diagnostics-focus` against
`tests/unit/test_interaction_diagnostics.py`, then `diagnostics-full`.
All 23 focused and 1,575 full cases passed. The comparator listed 36
cumulative additions and zero new failures, vanished IDs, changed outcomes
or skips. Ruff format and lint, mypy and Markdown lint passed.

Added IDs in `tests/unit/test_interaction_diagnostics.py`:

- `test_browser_network_diagnostics_sanitizes_loopback_fetch_events[chromium]`
- `test_browser_failed_click_trace_preserves_probes_and_finalizes[chromium]`

The `diagnostic_origin` fixture binds an ephemeral port on `127.0.0.1`
and asserts that its HTTP server thread stops. The network test permits
navigation to that origin's root and fetches to its `/event` endpoint.
The shared context blocks the failure request and all other network targets.
The observed request, response, finished and failed events retain correlation
IDs, statuses and timings. The diagnostic log records redact URL queries.
A fetch after diagnostics stops produces zero diagnostic records.

The failed-click case records the DOM, matching node, obscuring overlay and
click timeout. It verifies a black pixel at the masked field's center and
redaction of the synthetic label in the screenshot filename and diagnostic
logs. It reads the failed click from the ZIP, checks page detachment and
restarts tracing on the same context. Playwright traces contain raw DOM and network
data by design. The network trace ZIP contains the synthetic query values and
the failed-click trace ZIP contains the synthetic input value in DOM snapshots.
The standalone diagnostic screenshot masks the field. The tests use only
synthetic data and retain the ZIPs and screenshots in the local replay directory.
The focused artifact is in
`diagnostics-focus-tmp/test_browser_failed_click_trac0/artifacts/traces/synthetic/trace.zip`
under the resumed verification directory.

### Proposed diagnostics retirements

- **Keep** `test_dom_state_logs_every_required_control_without_raw_secrets`
  for redaction of the synthetic customer number and URL token in DOM-state records with
  ordinary customer number masking disabled.
- **Keep** `test_target_logging_captures_count_node_identity_and_center_hit_test`
  for the exact bounding box, center coordinates and redaction of the point-hit
  record. The related
  `test_browser_failed_click_trace_preserves_probes_and_finalizes[chromium]`
  asserts target count, attachment, visibility, node identity and center hit testing.
- **Keep** `test_network_diagnostics_log_only_sanitized_metadata_and_timing`
  for headers and post body exclusion, tracing start options and stop path,
  origin versus observed phase, and pending-request logging. The loopback
  page case asserts correlated browser events, redacted diagnostic URLs,
  status and timing.

## Independent review follow-up

The follow-up starts at `8d5b3b9` and addresses Agent C's round-one
F1, F4 and F5 and round-two F1, F3 and F4. The coordinator owns the plan's
merge conflict.

- `tests/unit/test_synthetic_page.py::test_synthetic_page_refuses_external_websocket`
  runs the fixture's page constructor in Chromium with DNS and proxy fallback
  disabled. The reserved external URL must fail with the fixture's
  `SecurityError`. A 20-second subprocess timeout bounds the entire probe,
  including browser teardown. A scratch export restored the old context
  WebSocket route. `mutation-websocket-final` failed with `TimeoutExpired` in 20.17 s.
- The base-warning standard case reads a lowercase title. With the title CSS
  classes missing, the fallback case must return the canonical reason and log
  the missing title. In the same scratch export, widening the production
  title locator to bare `h6` made `mutation-title` fail on the lowercase
  result in place of the canonical reason. The follow-up diff from `8d5b3b9`
  contains tests and documentation.
- The retirement mappings now mark cases with unique assertions **Keep**.
  Focused trace inspection confirmed a raw synthetic query in `trace.network`
  and the synthetic input value in a DOM snapshot. `git ls-files` found zero
  tracked ZIP, trace, network, stacks or screenshot/image artifacts.

The review runner is in
`%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/tests-t2-8d5b3b9`.
Use that directory as `$r` and the T0/T1 reference from the replay section.
Use fresh labels when rerunning.

```powershell
$focused = @(
    '-p','no:html',
    'tests/unit/test_synthetic_page.py',
    'tests/unit/test_customer_page_objects.py',
    'tests/unit/test_simple_warning_modal.py',
    'tests/unit/test_customer_type_modal.py',
    'tests/unit/test_dashboard_nib.py',
    'tests/unit/test_customer_data_close_wrapper.py',
    'tests/unit/test_page_objects.py',
    'tests/unit/test_success_detector.py',
    'tests/unit/test_transaction_outcome.py',
    'tests/unit/test_interaction_diagnostics.py'
)
& "$r/suite.ps1" -Stage current -Label review-final-focus -TestPaths $focused
& "$r/suite.ps1" -Stage current -Label review-final-full -TestPaths @('-p','no:html')
uv run --locked python scripts/compare_junit.py $baseline "$r/review-final-full-junit.xml"
```

The focused run passed all 263 cases. The full run passed all 1,576 cases.
The JUnit comparator found 37 passing additions against T0/T1 and one passing
addition against the `8d5b3b9` run. Both comparisons found zero failures,
vanished IDs, skips or changed outcomes. Ruff format and lint, mypy,
strict mypy for the fixture and probe, and Markdown lint passed.

## T2 handoff

The test modules retain every existing case and add 37 cases across the
Chromium batches and fixture follow-up. The diff against `4101e6a` contains
tests and documentation plus the existing `conftest` strict-module entry.
The retirement mappings remain open for owner review and the branch remains
available for independent replay.
