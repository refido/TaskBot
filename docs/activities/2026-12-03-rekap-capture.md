# Owner-run Rekap Penjualan capture

Implementation tested on `745db8f`, based on `forge` at `5dc7067`. The
[owner guide](../guides/how-to-use-taskbot.md#capture-rekap-penjualan-for-review)
has the command and output review steps.
[DEC-051](../plans/2026-11-23-decisions.md) records the scope of the owner's
approval.

## F494 · VERIFIED · Synthetic capture

- The Firefox session uses the normal login and a fresh browser context. The
  loopback merchant received the login POST and the allowed document GETs. The
  later POSTs were recorded and blocked. A redirect to the forbidden sale
  route was also blocked before that route received a request.
- The dashboard request and frame-navigation callbacks switch to read-only
  early as defense in depth. The explicit switch follows the dashboard wait.
  Agent C's loopback probes still blocked write attempts with both early
  switches removed, so those fixtures do not establish that either early
  switch is necessary.
- The synthetic run captured both tabs, two detail views and the return to
  customer history. The recap rendered one row initially and two after the
  page-2 request. The report summary displayed three cylinders. The first
  customer history contained one ID whose epoch matched both the selected
  date and the displayed WIB minute.
- The tests verified query and header names, response field shapes, pagination
  hints, redacted DOM attributes, and optional hidden-input
  search. An injected name and an injected 16-digit attribute value each
  prevented creation of the output directory. Separate fixtures exercised a
  blocked POST needed to populate the list and a detail destination outside the
  document allowlist.
- Shared-session and capture checks passed in the focused run (59 passed).
  Ruff format and lint passed for the repository. Mypy passed with the three
  capture modules in the strict list (346 source files).

The first full run at `a91af6d` had 1,706 passes, 108 skips and five setup
errors in the new browser fixtures. Pytest's session-scoped Playwright loop
was already active when the capture fixture started another sync session
on the same thread. The fixture now runs the standalone capture on a separate
thread. The ordered check that opens a pytest-managed page before the standalone
capture passed both tests. No existing test ID changed outcome in the first
comparison.

The final default suite passed 1,711 tests with 108 skipped. Forge passed
1,705 with the same 108 skipped IDs. The JUnit comparator found six added
passing IDs in `test_rekap_capture.py`, zero vanished IDs, zero new failures,
zero now-passing IDs, and zero changes to existing statuses or failure
messages. The comparator returned 1 because the six new cases changed the ID
set.

### Reproduce the checks

From a checkout where operational dotenv files are unreachable, set
`PYTHON_DOTENV_DISABLED=1`, clear `TASKBOT_QUOTA_TEST_DB`, and point
`LOCALAPPDATA` to a fresh scratch directory. For Playwright, set
`PLAYWRIGHT_BROWSERS_PATH` to the installed browser binaries before replacing
`LOCALAPPDATA`. Use `uv sync --locked` to install dependencies. Run the
default suite serially in each revision with its own temporary directory and
JUnit file. The baseline here used an archive of `5dc7067`.

```powershell
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked python -m pytest -q tests/integration/test_rekap_capture.py tests/unit/test_playwright_session.py --basetemp $focusedTemp
uv run --locked python -m pytest -q tests/integration/test_nik_mismatch.py::test_mismatch_exact_title_and_visible_modal_scope tests/integration/test_rekap_capture.py::test_capture_navigation_network_dom_measurements_and_hidden_search --basetemp $fixtureTemp
uv run --locked python -m pytest -q --basetemp $suiteTemp --junitxml $suiteXml
uv run --locked python -m scripts.compare_junit $forgeXml $captureXml
```

## F495 · UNVERIFIED · Real shop behavior

The owner performs the live capture. The developer used no real shop, live
configuration, test cluster, or operational journal. The supplied screenshots
showed the first detail path but did not identify the further detail path,
the chevron's DOM semantics, or the date-picker controls. The capture stops
and records the relevant stage when a link or control cannot be resolved
inside the allowlist. The synthetic fixtures use links on the known detail
path and a labeled native date control.

The local fixture demonstrates the epoch comparison and the second-origin
request policy. The live API hostname, whether recap loads require POST, how
the production list paginates, and whether live IDs consistently encode sale
time remain open until the owner reviews and shares a sanitized capture.

## F496 · VERIFIED · Leak scan vocabulary and diagnostics

The raw scan excludes canonical allowlisted output vocabulary and its whole
words. The private-value scan and digit-pattern checks continue to run.
The loopback snapshot with `Vary: Accept-Encoding`, a lone `Tabung` text node,
and a lone `Pelanggan` text node publishes with zero hits. Injection tests
still prevent publication and check counts grouped by observation source and
affected output section.

## F497 · VERIFIED · Cross-origin login and read-only capture

The second loopback origin received its login POST and the later API GET.
It received no post-login POST. The capture recorded the blocked methods
and sanitized paths, plus query keys and response schema for the API GET.
It reports hostnames and method counts for other shop-domain origins.
Third-party hosts are counted without publishing their names. F500 records
the changes to domain matching and the distinct-hostname fixture. The
document and redirect guards remain in place. The owner command uses the
normal settings loader.

## F498 · VERIFIED · Callback handling, context options, and cylinder counts

Callback failures set a capture error and abort or close the request or
socket where possible. The tests cover quiet route error handling, the
WebSocket read-only switch, and the context options that block service
workers and disable downloads. The rendered rows in the loopback recap
contained one and two cylinders, which produced a sum of three alongside
the row count of two. The second-origin response exercised the new
`skip`, `take` and `pageIndex` hints.

At `f14c216`, Ruff formatting and lint, mypy, and 64 focused tests passed.
The serial default suite finished with 1,716 passed and 108 skipped in
279.66 seconds. Compared with the saved `5dc7067` JUnit baseline, all 11
added IDs passed. No existing ID changed status or vanished, and there were
no new failures, changed failure messages, now-passing IDs, or new skips.
The comparison returned 1 because the ID set grew.

```powershell
uv run --locked python -m pytest -q tests/unit/test_rekap_capture_boundaries.py tests/unit/test_playwright_session.py tests/integration/test_rekap_capture.py --basetemp $focusedTemp
```

## F499 · VERIFIED · Debug options cleared after settings load

The owner command clears `DEBUG`, `DEBUG_FILE`, and `PWDEBUG` after the
normal settings loader has returned and before creating a browser session.
The regression runs `main()` with a synthetic settings-loader stand-in that
exports all three variables. It checks their absence before capture starts
and after `main()` returns. The test never reads a dotenv file.

## F500 · VERIFIED · Host header, shop domains, and distinct loopback hostnames

The default-port fixture publishes `api.example.id` for a shop on
`shop.example.id` with zero leak hits. It preserves the `host` header name
and treats the structural header value separately from observed raw values.
Supported two-level Indonesian public suffixes require the last three
labels to match. In the `co.id` fixture, the shop's sibling API hostname is
published and the unrelated provider contributes only to third-party counts.

The browser fixture now serves the shop on `127.0.0.1` and calls the second
origin through `localhost`. The second server receives its authentication
POST and later GETs. It receives no POST after login. The capture counts
that origin as third-party and publishes no hostname for it.
A mutation in a separate archive copy limited the non-GET block to the
shop hostname. The integration test failed as intended after the
`localhost` server received two post-login POSTs.

On `f2696da`, Ruff format and lint, mypy, and all 67 focused tests passed.
The serial default suite recorded 1,719 passed and 108 skipped. Comparison
with the saved forge `5dc7067` baseline found 14 added passing IDs and no
new failures, now-passing IDs, vanished IDs, new skips, or changed outcomes.
The comparator returned 1 because the ID set grew.

## F501 · VERIFIED · Owner's first real-shop capture

The owner ran the first version under DEC-051. The sanitized result shared
with the coordinator showed `stage=report incomplete=1 pages=2 requests=0
blocked_non_get=2`. The report snapshot still contained the dashboard DOM.
The owner's recording showed a button with the accessible name
`icon-saleReport Laporan` and client-side routing. The capture's link selector
could neither operate that button nor reach the report.

The result had no shop-domain hosts and counted 32 requests across nine
third-party hosts. Both blocked POSTs were attributed to those hosts during
login. The first capture did not record fetch and XHR schemas for those hosts.
That output cannot identify which host supplies the sales list or whether any
blocked request was needed. Test IDs and classes were both tokenized, limiting
selector analysis. The coordinator inspected the sanitized result and the
implementation worker used the supplied observations.

## F502 · VERIFIED · Loopback coverage for the recorded controls

The synthetic merchant serves the shop on `127.0.0.1` and its API on
`localhost`. Report and detail views change through browser history, and the
recap GET response supplies the rendered rows. The fixture uses the report
button's recorded accessible name, the recap and search test IDs, and a
customer test ID with a synthetic 96-hex suffix. Its transaction view stays
on the known detail path and shows the recorded return-to-home marker.
The capture waits for that marker and returns using `backBtn`.

When the list uses a POST, the API receives only its login POST. The capture
records the blocked list request, its initiating stage and the missing recap
content. A transient unknown SPA path remains a stop even after the fixture
replaces it with a known path. An unknown document destination is rejected
before it reaches the fixture. The redirect guard still rejects the redirect
to the sale route. Both document and SPA transitions activate read-only mode
when sign-in reaches the dashboard path with an unexpected query, then stop
on the route guard. A later POST is blocked in both cases.

The owner supplied no additional exact transaction path. If the real shop
uses a different path, the capture stops with `unexpected_route` and retains
the history measurements. Live navigation and the sales API remain
**UNVERIFIED** for this revision.

### Changed and added tests

- `test_capture_navigation_network_dom_measurements_and_hidden_search`
  covers SPA navigation, the multi-view calendar, cross-host schemas and
  initiator stages, selector tokens, summaries, scrolling, and the forbidden
  sale, return-to-home and logout controls.
- `test_capture_reports_safe_stop_and_preserves_search[blocked-list]`
  now blocks the list POST on the API host and checks the missing-content flag.
  It also checks that the capture stops before prompting for search.
- `test_capture_reports_safe_stop_and_preserves_search[unknown-detail]`
  now checks the sanitized path and fixed stop reason for an unexpected SPA
  route. It verifies that search is skipped after this boundary.
- `test_capture_fails_closed_when_private_value_reaches_output` keeps the
  original name and digit injections and adds `opaque-test-id` for the
  original ID and its suffix.
- `test_capture_reports_fixed_stop_reason` adds cases for a missing tile,
  a tile that leaves the dashboard in place, a missing report marker,
  an unverified date range, and a blocked document navigation.
- `test_capture_leaves_default_range` exercises the omitted date flag.
- `test_other_host_reports_hide_third_party_names_and_include_shop_siblings`
  and `test_two_level_id_suffix_keeps_unrelated_domains_private` retain their
  IDs and verify the new explicit hostname summaries. The shop-domain
  classification still applies to the per-host counts.
- `test_unexpected_dashboard_query_enables_read_only_during_login` covers
  the read-only switch and subsequent POST interception for document and
  SPA navigation to a dashboard with an unexpected query.

### Reproduce the v2 comparison

The 74 focused tests passed before the additional dashboard-query guard.
On `56f805c`, the final targeted recheck passed 10 tests, including the two
new dashboard-query cases and the successful browser path. Ruff format and
lint, mypy, and Markdown lint passed.

The serial default suite on `56f805c` passed 1,728 tests with 108 skipped in
373.90 seconds. The fresh `00f782c` archive passed 1,719 tests with 108 skipped
in 288.50 seconds. The JUnit comparison found nine added passing IDs, zero
vanished IDs, zero new failures or skips, and zero changes to existing statuses
or failure messages. The comparator returned 1 for the added IDs. The agent
used only loopback fixtures and scratch app data for the capture runs.

Use the isolation described under F494. Run the default command first on a
fresh archive of `00f782c` with its own scratch app data, pytest directory and
JUnit file. Run the branch suite serially with separate scratch paths.

```powershell
uv run --locked python -m pytest -xq tests/unit/test_rekap_capture_boundaries.py tests/unit/test_playwright_session.py tests/integration/test_rekap_capture.py --basetemp $focusedTemp
uv run --locked python -m pytest -q --basetemp $suiteTemp --junitxml $suiteXml
uv run --locked python -m scripts.compare_junit $forgeXml $suiteXml
```

## F503 · VERIFIED · Rekap review fixes

Agent C's synthetic review of `f249ed0` found that short, name-like and
segmented numeric test IDs could pass the original pattern. The revised
capture keeps an ID verbatim only if its length, digit and hex checks pass
and every word belongs to the structural vocabulary. Other IDs keep a
qualifying prefix and a length token. The full original is private for the
pre-publication scan. The tests cover all seven review probes, a separated
four-digit example, and the 41-character boundary.

The click guard rejects Catat Penjualan when the report selector matches
either the plain or icon-prefixed name. The synthetic echo endpoint confirms
the control received no click. Login entries contain method, host, sanitized
path and status with the initiator stage. The delayed-response test checks
that login bodies and headers are never read by the schema capture.

The transaction fixture splits the timestamp across nested text elements and
gives the row button a name longer than that timestamp. The capture opens
the button in the first timestamped row and preserves the epoch measurements.
A row with zero or multiple buttons stops with
`selector_not_found`, even with a later actionable row present. The exact
live transaction path remains **UNVERIFIED**.

### Test ID renames

- `test_capture_reports_safe_stop_and_preserves_search` became
  `test_capture_stops_before_search_on_blocked_list_or_unknown_route`.
  The blocked-list and unknown-route cases still assert their stop reasons
  and that search did not run.
- `test_other_host_reports_hide_third_party_names_and_include_shop_siblings`
  became `test_other_host_reports_name_third_parties_and_shop_siblings`.
- `test_two_level_id_suffix_keeps_unrelated_domains_private` became
  `test_two_level_id_suffix_classifies_named_unrelated_domains_as_third_party`.
  Both host tests keep their hostname and grouping assertions.

### Verification

On `3ee433f`, Ruff format and lint, mypy and Markdown lint passed. The
focused command from F502 passed all 90 tests in 239.18 seconds. The serial
default suite passed 1,742 tests with 108 skipped in 477.19 seconds.

The raw JUnit comparison with the isolated `00f782c` run showed 27 added
IDs and four vanished IDs. Applying the three renames above to the baseline,
with each parameter suffix intact, mapped four IDs and left 23 added passing
IDs. No baseline outcome, skip status or failure message changed. The repo
comparator returned 1 for the added IDs. All capture verification used
synthetic loopback pages and scratch app data.

Mutation checks used an archive of `3ee433f`. Raising the test-ID cap from
41 to 200 made the boundary test fail (T4). Removing the accessible-name
guard made both Catat probes fail (C2), and the synthetic server received
both echo requests. The archive sources were restored after the checks.
