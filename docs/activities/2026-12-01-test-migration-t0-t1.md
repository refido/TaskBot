# Test migration T0–T1 verification

Baseline source revision `a32cf91` on `refido/tests-t0t1`. T0 reporting is `c3f97d6`, with comparator handling for multiple pytest outcomes per ID in `3887269`. Owner decisions DEC-036–DEC-039 start T0–T3, defer the AST import check, keep the Swagger CDN and keep the GUI on hold. [Approved plan](../plans/2026-11-29-plan-playwright-test-migration.md) · [Decision register](../plans/2026-11-23-decisions.md)

## Reproduce the suite

Use a worktree with no real dotenv in its root or ancestors. The local evidence directory is `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/tests-t0t1-a32cf91`. Its `suite.ps1` is a copy of `api-run-all-93237e7/suite.ps1` pointing to this worktree and its locked environment. It checks for operational dotenv files by path, verifies the local Phase 1 PostgreSQL cluster identity and checks that the fixture target is `127.0.0.1:55432` with a database matching `^taskbot_quota_test_[0-9a-f]{8,12}$` before creating it. Each run has a fresh fixture database and `--basetemp`. The runner sets `PYTHON_DOTENV_DISABLED=1`, `PYTHONUTF8=1` and `PGPORT=1` during pytest so only fixtures with explicit loopback configuration reach the test database. [Prior isolation run](2026-11-30-api-run-all-and-database-switch.md#empty-map-verification)

The following commands are the effective pytest arguments after the runner prepares the environment. The runner supplies `--basetemp` and `--junitxml` through `PYTEST_ADDOPTS`. `--junit-xml` is the equivalent spelling shown here.

```powershell
uv sync --locked
$r = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification/tests-t0t1-a32cf91"
uv run --locked python -m pytest --basetemp="$r/collect-tmp" --junit-xml="$r/collect-junit.xml" -p no:html --collect-only -q
uv run --locked python -m pytest --basetemp="$r/baseline-off-tmp" --junit-xml="$r/baseline-off-junit.xml" -p no:html
uv run --locked python -m pytest --basetemp="$r/baseline-on-tmp" --junit-xml="$r/baseline-on-junit.xml" --html="$r/report.html" --self-contained-html
uv run --locked python scripts/compare_junit.py "$r/baseline-off-junit.xml" "$r/baseline-on-junit.xml"
```

Replay through the copied runner with a fresh label, passing flags as an array to avoid Windows PowerShell treating `-p` as a common parameter alias.

```powershell
& "$r/suite.ps1" -Stage current -Label replay-off -TestPaths @('-p','no:html')
```

The tracked comparator checks JUnit status and failure message attributes by classname and parametrized test name. It retains both outcomes when pytest writes separate call-failure and teardown-error entries for one ID. Synthetic XML confirmed that reversing those entries keeps parity and removing one changes the comparison. It normalizes pytest temp and verification snapshot roots, Python object addresses and pytest's extra string set items within each side of a diff. It preserves exception text, path suffixes, source line numbers and other display order. The exit codes are 0 for parity, 1 for a comparison with differences and 2 for an invalid report. [Comparator](../../scripts/compare_junit.py)

## T0 results

- **VERIFIED.** `uv add --dev pytest-html` resolved 4.2.0 with the manifest's existing lower-bound convention. The lock adds the reporter and its three transitive dependencies. All previous locked package versions stayed fixed.
- **VERIFIED.** Collection and both full runs contained the same 1,534 IDs. Each full run had 1,479 passes, 55 failures, zero errors and zero skips, with pytest exit 1. The comparator found zero differences after normalization. In raw output, the network diagnostics error listed the same set items in a different order.
- **VERIFIED.** The saved November 30 run had 1,529 cases. The fresh run added five passing cases and reproduced all 55 failing IDs. Against `api-a0a4-a632230/full-final-junit.xml` (1,521 cases), the fresh run added 13 passing cases and again reproduced all 55 failing IDs. Both historical comparisons showed zero vanished cases or skips. The private registration error displays a snapshot path in the older report and a worktree path in the fresh report. Both say the old module lacks `register_private_values`.
- **VERIFIED.** Opened `report.html` in Orca and checked the 1,534 result rows and representative plain pytest, HTTP and Chromium page IDs. The page case `test_cannot_transact_reads_reason_and_closes_only_visible_exact_modal` passed for both parameters with `--tracing=on --output=<verification-dir>/trace-artifacts`. Opened one capture in the bundled Playwright Trace Viewer on loopback and verified the test name and action timeline.

The verification directory holds `collected-ids.txt`, `baseline-failing-ids.txt`, `historical-compare.txt`, `recent-historical-compare.txt`, `reporter-compare.txt`, the JUnit XML, HTML and trace files.

## T1 patch map and reach

The group comparisons use the T0 reporter-off XML as the reference. For the focused reach runs, the local `t1_patch_reach.py` plugin traces actual `LOAD_GLOBAL` instructions in the affected modules during each test call. It records the pytest case ID, global name and executing function when the global namespace and current value match the test's `monkeypatch` replacement. The historical R8 inventory recorded executing functions that contain a relevant global reference, including branches the test never took. This run checks reads on the path the test actually took and uses positive call or record assertions where noted.

### Database · `d2f9ff4`

- `test_database_setup_lifecycle.py` (9 failures, 24 passing), `test_monthly_quota_lifecycle.py` (1 passing) and `test_remaining_owned_cleanup.py` (21 passing) now observe `operator_table_setup.logger` for inherited setup and database creation. The monthly quota fixture retains its existing `operator_store.logger` patch for reset.
- `test_operator_database.py` (2 failures) observes `operator_targets.register_private_values` for configuration and both setup and reset loggers for its telemetry check.
- **Reach.** `database-final-patch-reach.jsonl` and the existing registration and telemetry assertions cover all 57 affected IDs. The setup/syncer and full-setup cases also require the captured setup start, database check, table setup or quota reset events their paths exercise. [Original R8 inventory](2026-11-27-structure-r8-split-operator-store.md#f242--verified--11-new-failures-and-46-weaker-passes-all-from-moved-patch-targets)

### Dashboard · `78c79fd`

- `test_customer_type_modal.py` (19 failures, 3 passing) patches `dashboard_customer_type.expect` and `log_print`, including the dependencies supplied to the modal component.
- `test_dashboard_nib.py` (19 failures, 9 passing) patches `dashboard_customer_data_prompts.expect` and `log_print` for detection, continue/retry and Tutup paths.
- `test_page_objects.py` (2 failures) patches the specific `expect` binding for customer entry and customer type.
- `test_customer_data_close_wrapper.py` (20 passing) adds the moved prompt logging binding and retains the dashboard reset and base-page stand-ins.
- **Reach.** `dashboard-final-patch-reach.jsonl` records reads across all 72 IDs. The successful customer type case asserts the captured selection log. The unexpected detector exception case checks no log on the error path, then clears the injected error and checks the absent-modal log from the same wrapper. [Original R8 inventory](2026-11-27-structure-r8-dashboard-by-job.md#f230--partial--deferred-test-work-for-the-test-plan)

### Diagnostics · `0471919`

- `test_interaction_diagnostics.py` (4 failures, 1 passing) supplies the recording logger to `interaction_page_probing` and `interaction_network_recording`, retaining the binding for the facade's own lifecycle and error logging.
- **Reach.** The four original failures now assert captured DOM, locator, polling and network records emitted by those modules. The passing repeated-probe-failure case now requires the poll start and finish records as well as the one deduplicated error. [Original R8 inventory](2026-11-27-structure-r8-split-interaction-diagnostics.md#f248--verified--4-new-failures-and-1-weaker-pass-all-from-the-moved-logger-patch-target)

### Reporter · `5810fc1`

- `test_reporter_aggregation.py::test_event_indexing_is_incremental` retains its JSONL-write counter on the coordinator and adds a distinct counter on `transaction_report_queries.asdict`.
- **Reach.** The compact path must leave the query counter at zero. The full query must call it once per retry event. The test retains the visit/read counts and compact/full output comparison, so a misplaced patch or eager compact serialization fails an assertion. [Original R8 inventory](2026-11-27-structure-r8-split-reporter.md#f238--verified--no-new-test-failure-one-test-lost-a-stand-in-while-passing)

### Group replay

Pass each group's named files from the patch map to the copied runner with a fresh focused label. The recorded instrumented runs also supplied `-p t1_patch_reach` and a per-run JSONL path in `TASKBOT_PATCH_REACH_OUT`. Run the full reporter-off suite after each group and compare that XML with the T0 baseline.

```powershell
& "$r/suite.ps1" -Stage current -Label replay-reporter-focus -TestPaths @('tests/contract/test_reporter_aggregation.py')
& "$r/suite.ps1" -Stage current -Label replay-reporter-full -TestPaths @('-p','no:html')
uv run --locked python scripts/compare_junit.py "$r/baseline-off-junit.xml" "$r/replay-reporter-full-junit.xml"
```

- Database (`database-final-focus`, `database-final-full`): 168 focused passes. Full suite 1,490 passed and 44 failed with exit 1, up 11 passes from T0.
- Dashboard (`dashboard-final-focus`, `dashboard-final-full`): 120 focused passes. Full suite 1,530 passed and 4 failed with exit 1, up 51 passes from T0.
- Diagnostics (`diagnostics-focus`, `diagnostics-full`): 21 focused passes. Full suite 1,534 passed with exit 0, up 55 passes from T0.
- Reporter (`reporter-focus`, `reporter-full`): 42 focused passes. Final full suite 1,534 passed with exit 0. All 55 baseline failures passed. The full comparisons after each group had zero new failures, errors, vanished IDs, added IDs or skips. The repaired coverage includes 80 previously passing IDs.

### Quality checks

```powershell
uv sync --locked
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm exec --offline -- markdownlint-cli2 AGENTS.md docs/plans/2026-11-23-decisions.md docs/plans/2026-11-26-plan-owner-questions-and-answers.md docs/plans/2026-11-29-plan-playwright-test-migration.md docs/activities/2026-12-01-test-migration-t0-t1.md
git diff --check
```

All checks passed. Mypy checked 295 source files with the updated strict list. Markdown lint checked the five edited Markdown files. The isolated cluster was stopped with `pg_ctl -m fast -w stop`, and `pg_isready -h 127.0.0.1 -p 55432` confirmed it no longer responded.

## Product diff and remaining work

```powershell
git diff --stat forge -- . ':!tests' ':!scripts/compare_junit.py' ':!pyproject.toml' ':!uv.lock' ':!docs'
git diff --stat forge -- . ':!tests' ':!scripts/compare_junit.py' ':!pyproject.toml' ':!uv.lock' ':!docs' ':!AGENTS.md'
```

The first command shows the requested two-line diff in the `AGENTS.md` Test policy paragraph. The second is empty and confirms no product changes. The external golden master was not run. The coordinator can review the documentation-only exception to the requested path filter before merge.

T2 and T3 are pending independent review and a separate assignment. Offline Swagger assets, the deferred AST import check and the Q19 contract additions remain open. The GUI plan stays on hold.

## Independent review follow-up

Agent C approved with fixes on `0cbe93a`. The follow-up restores the explicit golden-master and test-preservation rules in the `AGENTS.md` Test policy paragraph.

- **Database (`29968a9`).** The setup lifecycle fixture supplies the same stand-in to `operator_table_setup.logger` and `operator_store.logger`. Inherited setup methods use the first binding and `OperatorDatabaseManager._connect` uses the second. The setup/syncer test now requires the captured `database.connection.opening` event.
- **Database reach.** The local `t1_review_raising_logger.py` plugin replaces one selected module's logger in `pytest_configure` with a stand-in whose `bind` raises `AssertionError`. Before the fix, guarding `operator_store.logger` gave 33 failures and one pass in the setup lifecycle file. After the fix, 90 cases passed with the guard on `operator_store.logger`, and the same 90 passed with the guard on `operator_table_setup.logger`. This covers the setup and monthly quota files, the operator setup/reset logging case and the 21 cleanup fixture cases. Monthly quota and operator setup/reset already supplied both bindings. The cleanup fixture replaces `_connect` itself, so that path uses the table-setup logger and bypasses the store logger. Private-value registration still has its own direct capture assertion.
- **Comparator (`008a7ec`).** Temp-path matching starts at a token boundary and stops at whitespace. The five new CLI regression cases cover a vanished ID, a new failure, a new skip, preservation of surrounding failure text and embedded path text, and exit 2 for malformed XML. The existing T0 reporter-on/off XML still compares equal with the revised comparator.

Follow-up outputs are in `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/tests-t0t1-0cbe93a`. The copied runner uses the same test database allow-list and dotenv checks. Run with fresh labels to replay the checks.

```powershell
$review = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification/tests-t0t1-0cbe93a"
& "$review/suite.ps1" -Stage current -Label review-focused -TestPaths @('-p','no:html','tests/contract/test_database_setup_lifecycle.py','tests/unit/test_compare_junit.py')
$guarded = @(
    '-p','t1_review_raising_logger',
    'tests/contract/test_database_setup_lifecycle.py',
    'tests/contract/test_monthly_quota_lifecycle.py',
    'tests/unit/test_operator_database.py::test_manager_uses_configured_dynamic_tables_for_setup_reset_and_logging',
    'tests/unit/test_remaining_owned_cleanup.py::test_database_creation_precedence',
    'tests/unit/test_remaining_owned_cleanup.py::test_database_connect_failure_has_no_owned_connection'
)
foreach ($module in @('operator_store','operator_table_setup')) {
    $env:TASKBOT_REVIEW_POISON_MODULE = $module
    & "$review/suite.ps1" -Stage current -Label "review-guard-$module" -TestPaths $guarded
}
Remove-Item Env:TASKBOT_REVIEW_POISON_MODULE
& "$review/suite.ps1" -Stage current -Label review-full -TestPaths @('-p','no:html')
uv run --locked python scripts/compare_junit.py "$r/baseline-off-junit.xml" "$review/review-full-junit.xml"
```

The focused run passed all 39 cases. The full run passed all 1,539 cases with exit 0. Compared with T0, all 55 baseline failures now pass. The five comparator cases were the only added IDs, with zero new failures, vanished IDs or skips. The exact added IDs and now-passing IDs are in `review-full-compare.txt`.

Locked sync, Ruff format (299 files), Ruff lint, mypy (296 files) and Markdown lint passed. The product-only diff is empty. The external golden master was not run for this test and documentation follow-up. The worker stopped the local test cluster and confirmed that `pg_isready -h 127.0.0.1 -p 55432` returned no response.

## Baseline failure IDs

```text
tests.contract.test_database_setup_lifecycle::test_close_failure_precedence_and_observability[KeyboardInterrupt-commit]
tests.contract.test_database_setup_lifecycle::test_close_failure_precedence_and_observability[KeyboardInterrupt-fetch]
tests.contract.test_database_setup_lifecycle::test_close_failure_precedence_and_observability[KeyboardInterrupt-rollback]
tests.contract.test_database_setup_lifecycle::test_close_failure_precedence_and_observability[KeyboardInterrupt-sql]
tests.contract.test_database_setup_lifecycle::test_close_failure_precedence_and_observability[RuntimeError-None]
tests.contract.test_database_setup_lifecycle::test_close_failure_precedence_and_observability[RuntimeError-commit]
tests.contract.test_database_setup_lifecycle::test_close_failure_precedence_and_observability[RuntimeError-fetch]
tests.contract.test_database_setup_lifecycle::test_close_failure_precedence_and_observability[RuntimeError-rollback]
tests.contract.test_database_setup_lifecycle::test_close_failure_precedence_and_observability[RuntimeError-sql]
tests.unit.test_customer_type_modal::test_continue_button_portal_fallback
tests.unit.test_customer_type_modal::test_continue_click_timeout_retry_bound
tests.unit.test_customer_type_modal::test_continue_observes_transition_without_acting_on_other_domain[consent]
tests.unit.test_customer_type_modal::test_continue_observes_transition_without_acting_on_other_domain[disappeared]
tests.unit.test_customer_type_modal::test_continue_observes_transition_without_acting_on_other_domain[invalid_registered_nik]
tests.unit.test_customer_type_modal::test_continue_observes_transition_without_acting_on_other_domain[nib_reminder]
tests.unit.test_customer_type_modal::test_continue_observes_transition_without_acting_on_other_domain[transaction_ready]
tests.unit.test_customer_type_modal::test_continue_observes_transition_without_acting_on_other_domain[update_required]
tests.unit.test_customer_type_modal::test_continue_reselects_lost_selection
tests.unit.test_customer_type_modal::test_delayed_selection_and_continue_button
tests.unit.test_customer_type_modal::test_option_priority_and_generic_fallback[options0-Usaha Mikro]
tests.unit.test_customer_type_modal::test_option_priority_and_generic_fallback[options1-Other]
tests.unit.test_customer_type_modal::test_option_priority_and_generic_fallback[options2-None]
tests.unit.test_customer_type_modal::test_repeated_invocation_after_modal_disappears
tests.unit.test_customer_type_modal::test_selection_and_continue_success
tests.unit.test_customer_type_modal::test_unexpected_or_session_error_preserves_identity_and_finally_diagnostics[button-error0]
tests.unit.test_customer_type_modal::test_unexpected_or_session_error_preserves_identity_and_finally_diagnostics[button-error1]
tests.unit.test_customer_type_modal::test_unexpected_or_session_error_preserves_identity_and_finally_diagnostics[label-error0]
tests.unit.test_customer_type_modal::test_unexpected_or_session_error_preserves_identity_and_finally_diagnostics[label-error1]
tests.unit.test_dashboard_nib::test_initial_tutup_is_bounded_to_three_attempts[False]
tests.unit.test_dashboard_nib::test_initial_tutup_is_bounded_to_three_attempts[True]
tests.unit.test_dashboard_nib::test_nib_tutup_outcome_is_confirmed[delayed]
tests.unit.test_dashboard_nib::test_nib_tutup_outcome_is_confirmed[immediate]
tests.unit.test_dashboard_nib::test_nib_tutup_outcome_is_confirmed[initial]
tests.unit.test_dashboard_nib::test_post_click_tutup_total_attempt_bound
tests.unit.test_dashboard_nib::test_recoverable_tutup_click_error_consumes_attempt_and_observes_ui[False-AssertionError]
tests.unit.test_dashboard_nib::test_recoverable_tutup_click_error_consumes_attempt_and_observes_ui[False-Error]
tests.unit.test_dashboard_nib::test_recoverable_tutup_click_error_consumes_attempt_and_observes_ui[False-TimeoutError]
tests.unit.test_dashboard_nib::test_recoverable_tutup_click_error_consumes_attempt_and_observes_ui[True-AssertionError]
tests.unit.test_dashboard_nib::test_recoverable_tutup_click_error_consumes_attempt_and_observes_ui[True-Error]
tests.unit.test_dashboard_nib::test_recoverable_tutup_click_error_consumes_attempt_and_observes_ui[True-TimeoutError]
tests.unit.test_dashboard_nib::test_reentered_tutup_helper_uses_only_remaining_attempts[False]
tests.unit.test_dashboard_nib::test_reentered_tutup_helper_uses_only_remaining_attempts[True]
tests.unit.test_dashboard_nib::test_tutup_after_second_continue_shares_budget_with_final_check[False]
tests.unit.test_dashboard_nib::test_tutup_after_second_continue_shares_budget_with_final_check[True]
tests.unit.test_dashboard_nib::test_tutup_budget_is_fresh_for_each_invocation_on_same_dashboard
tests.unit.test_dashboard_nib::test_tutup_while_continue_button_is_rendering_uses_invocation_budget
tests.unit.test_dashboard_nib::test_unexpected_tutup_click_error_propagates_after_diagnostics
tests.unit.test_interaction_diagnostics::test_dom_state_logs_every_required_control_without_raw_secrets
tests.unit.test_interaction_diagnostics::test_network_diagnostics_log_only_sanitized_metadata_and_timing
tests.unit.test_interaction_diagnostics::test_polling_observes_full_twenty_seconds_and_logs_only_transitions
tests.unit.test_interaction_diagnostics::test_target_logging_captures_count_node_identity_and_center_hit_test
tests.unit.test_operator_database::test_database_config_registers_password_as_private
tests.unit.test_operator_database::test_manager_uses_configured_dynamic_tables_for_setup_reset_and_logging
tests.unit.test_page_objects::test_catat_penjualan_clicks_wait_for_ui_states_not_network_idle
tests.unit.test_page_objects::test_customer_type_pause_is_after_confirmed_selection_and_before_continue
```
