# Dashboard profile name during login

## F514 — VERIFIED — A late profile response could abort login

Forge `adb6477` read the first visible profile label and immediately asked
Playwright to match the same text. If the label changed from `-` to loaded
text between those operations, Playwright timed out waiting for `-`.
The [synthetic regression][profile-test] exercises the actual login path
and reproduces this assertion failure on Forge with a 1.5-second profile delay.

## F515 — VERIFIED — Login and export wait for loaded profile text

Implementation revision `42ed49b` allows up to 15 seconds for the first
visible text containing a character other than whitespace or a dash.
[Dashboard][dashboard] reads the accepted value in the same browser
evaluation and logs only its length. A timeout logs the warning
`operator.profile_name.unavailable`. Both [login][login] and
[session export][export] skip the stability check when the first read
times out. Export keeps the existing string field and uses `-` when the
name is unavailable. The stability check still fails if it reads a different
loaded value and omits both values from the exception.

## F516 — VERIFIED — Dashboard stock is informational

[Dashboard.get_current_stock][dashboard] logs and returns the visible text.
Login and the [transaction return path][processor] discard the value.
Session export records it in the summary. The stock stop comes from the
zero-stock dialog or the [sales alerts][blockers]. Quota decisions use the
sales alerts and their own state. A dashboard stock placeholder cannot
drive those decisions, so this change leaves the dashboard stock read as-is.

## F517 — VERIFIED — The default suite gained eight passing test IDs

Run from the isolated worktree with `PYTHON_DOTENV_DISABLED=1`, scratch
`LOCALAPPDATA`, and `PLAYWRIGHT_BROWSERS_PATH` pointing at the installed
browser cache. Leave the PostgreSQL opt-in variables unset for pytest.
Use separate scratch locations for the Forge and implementation runs.

- Regression command on Forge with the new test copied in:
  `uv run --locked python -m pytest tests/integration/test_profile_name_login.py -k delayed_profile`.
  The original assertion expected `-` after the profile had loaded.
- Focused command:
  `uv run --locked python -m pytest tests/integration/test_profile_name_login.py tests/unit/test_playwright_session.py tests/unit/test_remaining_owned_cleanup.py`.
  All 131 cases passed, including a persistent placeholder, a sanitized
  failure on two different real values, parallel slow-profile login, and
  export with an unavailable profile.
- `uv run --locked ruff format --check .`, `uv run --locked ruff check .`,
  and `uv run --locked mypy .` passed.
- Run the default suites serially with
  `uv run --locked python -m pytest --basetemp <scratch-dir> --junitxml <result.xml> -q`.
  Forge `adb6477` had 1,764 passed, 108 skipped, and one failure.
  Revision `42ed49b` had 1,773 passed and 108 skipped.
- `uv run --locked python scripts/compare_junit.py <forge.xml> <fixed.xml>`
  reported eight added passing IDs, no missing IDs, no new skips or failures,
  and one pre-existing failed ID now passing. The exit status was 1 because
  the two runs differ. The baseline-only failure was
  `test_capture_navigation_network_dom_measurements_and_hidden_search`,
  whose login-stage host set included an unexpected loopback host. The fix
  preserves the profile locator used by that capture.

## F518 — VERIFIED — Both concurrent CLI accounts completed their sale

The existing two-account dummy-shop harness passed for `42ed49b`.
It verified overlapping account threads, a separate browser isolation
probe and receipt for each account, and agreement between the reports
and the database. One account also exercised the synthetic quota skip.
The slow-profile timing itself is covered by the focused browser tests.

With the coordinator's cluster turn, run
`tests/harness/run.ps1 -Case operator_01_first -Artifact <verification-dir>`.
Use scratch `LOCALAPPDATA` with a junction to the approved test cluster
at `TaskBot/phase1-pg18`. The harness checks loopback
`127.0.0.1:55432`, cluster identity, and its disposable database allow-list
before loading fixtures. The wrapper logs the tested commit in
`%TEMP%/taskbot-profile-4952fc14/concurrent-<revision>.log`.

[profile-test]: ../../tests/integration/test_profile_name_login.py
[dashboard]: ../../src/web_automation/pages/dashboard_page.py
[login]: ../../src/web_automation/browser_session/playwright_session.py
[export]: ../../src/infrastructure/sessions/export_service.py
[processor]: ../../src/business_workflow/customer_transaction/transaction_processor.py
[blockers]: ../../src/business_workflow/customer_transaction/transaction_blocker_checks.py
