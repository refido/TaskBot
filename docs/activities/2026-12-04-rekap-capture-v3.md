# Rekap Penjualan capture follow-up

## F504 — VERIFIED — Owner's second real-shop capture

The owner supplied sanitized results from three runs of Forge `f295151`.
Each run reached the dashboard after login and stopped with
`pages=1 requests=12 blocked_non_get=2 stopped_reason=selector_not_found`.
The two blocked POSTs targeted analytics and survey hosts. Their timing had
set `possible_blocked_load_dependency` even though the report tile selector
could never match the recorded accessible name.

The owner-provided element structure showed that the outer tile's accessible
name includes the image alternative text and full label,
`icon-saleReport Laporan Penjualan`. The old selector ended at `Laporan`.
The card uses `data-testid="btnSaleRecap"`. Customer rows use a
`btnDetail` test-ID prefix and a nested chevron button. The owner also
identified the API host, which sits on a registrable domain of its own. This
evidence applies to the owner runs on Forge `f295151`. Since 2026-12-22 the
public tree names no host of the shop
([publication sanitization](2026-12-22-publication-sanitize.md)); the API
origin is configured with `TASKBOT_REKAP_API_ORIGIN`.

## F505 — VERIFIED — Recorded controls and stop diagnostics

The browser capture uses the full tile name, the card test ID and the single
button in the first visible `btnDetail` row. If the first row has two buttons,
capture stops before clicking. The click guard still rejects an icon-prefixed
forbidden tile whose outer button contains an unnamed chevron. The existing
transaction history selector still requires a single button in the first
history row.

On an allowed read-only page, a stop can include `failed_selector` and
`visible_controls`. The selector key comes from a fixed enum. The control list
uses Playwright's accessible-name matching with the existing label allowlist.
The report drops the leading icon name, applies the existing test-ID rule and
counts withheld control names and IDs. The final leak scan includes these
diagnostics.

## F506 — VERIFIED — Shop domains and path redaction

The host summary recognized the shop's two registrable domains, its own and
the API's, including their subdomains. Since 2026-12-22 the public tree counts
the shop's own domain and only the exact configured API host instead. Blocked
shop requests can contribute to suspected load
dependencies. Blocked non-GET requests to other domains appear in
`blocked_third_party`. The synthetic dashboard reproduces the stop with two
blocked analytics requests and checks that the dependency flag stays false.

The initial implementation preserved lowercase segments up to 24 characters and
suppressed exact matches with remembered private values. The review identified a
gap in that path rule, documented and addressed in [F507](#f507--verified--path-allowlist-and-separator-normalization).

## Test changes

All existing test IDs and safety cases were retained. These tests changed or
were added.

- `test_capture_navigation_network_dom_measurements_and_hidden_search` checks
  the all-at-once list and the separate blocked-request groups, including the
  third loopback host. The shared fixture uses the recorded DOM structure.
- `test_capture_measures_rows_loaded_on_scroll` retains the previous
  pagination and scroll-request assertions with the incremental fixture.
- `test_capture_stops_before_search_on_blocked_list_or_unknown_route` uses a
  same-origin shop POST for the load dependency and checks the newly visible
  path word on the unexpected route.
- `test_capture_click_guard_rejects_a_misdirected_report_tile` retains the
  two existing names and adds the nested icon-prefixed tile. The stage
  assertion proves the locator matched before the guard rejected the click.
- `test_capture_requires_exactly_one_button_in_the_first_history_row` checks
  the history-row failure key on its existing missing and ambiguous cases.
- `test_capture_reports_fixed_stop_reason` adds the stop diagnostics and
  privacy assertions and checks that blocked analytics do not count as a
  load dependency. It also checks the newly visible unexpected path segment.
- `test_capture_stops_when_first_visible_customer_row_has_two_buttons` checks
  strict customer row selection and the sanitized test-ID inventory.
- `test_configured_api_host_is_shop_owned_across_registrable_domains`
  (renamed on 2026-12-22) checks the shop domain, the exact API host, deceptive
  suffixes and blocked-request assignment.
- `test_default_port_shop_api_host_header_allows_publication` verifies
  schema capture and safe publication on the observed cross-domain API host.
- `test_path_preserves_lowercase_words_and_versions_but_redacts_private_values`
  covers the path grammar, remembered private words and the publication scan.

## Verification

Use a separate checkout or tracked snapshot for Forge `f295151` and for
the revision under test. Set `PYTHON_DOTENV_DISABLED=1` and a separate scratch
`LOCALAPPDATA` in each process. Run the full default suites serially, without
the optional PostgreSQL configuration and with distinct `--basetemp` paths.

```powershell
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked python -m pytest -x -vv tests/unit/test_rekap_capture_boundaries.py tests/integration/test_rekap_capture.py --basetemp $focusTmp --junitxml $focusXml
uv run --locked python -m pytest --basetemp $suiteTmp --junitxml $suiteXml
uv run --locked python -m scripts.compare_junit $forgeXml $suiteXml
```

Ruff format, Ruff lint and mypy passed on implementation commit `dd4a1db`.
The focused loopback run passed 42 tests in 266.46 seconds.

The clean Forge `f295151` snapshot had 1,741 passed, 108 skipped and one
failure in 448.33 seconds. The failing ID was
`test_capture_requires_exactly_one_button_in_the_first_history_row[None-ambiguous-history-button]`.
The capture stopped at `login` after the synthetic server received only
`GET /merchant-login`. The case passed on the implementation in both the focused
and default runs. It also passed in 14.33 seconds when rerun alone on the Forge
snapshot with a fresh `--basetemp`. The comparison below retains the original
full baseline result.

The serial default suite on `dd4a1db` finished with 1,748 passed and 108
skipped in 471.27 seconds. The JUnit comparison against `f295151` retained
every baseline ID and added six passing IDs. The only status change was the
baseline login failure passing on `dd4a1db`. The skip set was identical, and
there were no new failures or errors. The comparator returned 1 for the
added IDs and the status change. The verification artifacts are in
`%TEMP%\taskbot-rekap-v3-proof`.

The implementation was exercised against synthetic loopback only. Owner
verification on the real shop after this change remains open under DEC-051.

## F507 — VERIFIED — Path allowlist and separator normalization

The independent review of `f406b6d` found that the original path rule published
synthetic person and merchant slugs verbatim. The leak scan missed the same
spelling when the remembered value contained spaces.

Path segments now retain only lowercase structural API or test-ID words and
one- or two-digit version words. Hyphens and underscores can separate those
words. An unapproved part or a segment matching a remembered private value
makes the whole segment a shape. Private path checks fold case and treat
whitespace, hyphens, underscores and dots as equivalent separators. The
publication scan applies that equivalence to remembered private and observed
values across the output and retains the original exact checks.

- `test_path_discloses_only_structural_words_and_checks_private_names` adds
  both synthetic review probes, the known profile endpoint, an approved
  compound path, and private equivalents built from approved path words.
- `test_capture_fails_closed_for_alternate_separators_in_private_names` injects
  a case and separator variant outside the path and verifies that publication
  writes nothing and counts the matching source and section.

The focused regression command used the unit file above with
`-k 'discloses_only_structural or alternate_separators'`. On `f406b6d` with
the regression tests added, seven cases failed. The updated privacy unit file
passed all 33 cases. The loopback navigation test also confirms that separator
normalization preserves leading identifier punctuation. The framework's
`__next` DOM ID stays distinct from the `next_stage_failed` output key.

Ruff format and lint and mypy passed on `7903af9`. The focused loopback run
passed all 53 tests in 262.79 seconds. The full default run uses the same
isolation and comparison commands above and compares with the preserved
full-suite report from Forge `f295151`.

The serial default suite on `7903af9` passed 1,759 tests with 108 skipped in
461.84 seconds. The comparison retained every Forge test ID and added 17
passing IDs, including 11 for this review fix. The skip set was identical.
The earlier Forge login failure was the only status change and passed on
`7903af9`. The comparator returned 1 for the added IDs and that status change.
The focused and full JUnit files and the comparison log use the `p1-` prefix
in `%TEMP%\taskbot-rekap-v3-proof`. Verification used synthetic loopback.

## F508 — VERIFIED — Structural phrases in the raw leak scan

The review of `7fa7d2a` confirmed that F507 redacted private names in paths.
It found a publication stop when an ordinary observed phrase happened to match
an approved API path after separator normalization. The four synthetic probes
were `Sale Recap`, `daily summary`, `merchant products` and `Transaction Status`.

The raw scan now exempts an observed phrase when every normalized word belongs
to the path, test-ID or label vocabulary. The private scan continues matching
remembered private values, including phrases made entirely of structural words.

- `test_capture_publishes_structural_paths_with_matching_observed_words` checks
  that all four review probes publish their approved paths with zero hits.
- `test_capture_fails_closed_when_structural_phrase_is_remembered_as_private`
  checks that a late private observation blocks publication of a path already
  in the capture.
- `test_capture_fails_closed_when_observed_phrase_contains_a_nonstructural_word`
  checks the complete-word requirement for the raw exemption.

Run the privacy unit file with
`-k 'matching_observed_words or structural_phrase or nonstructural_word'` to
repeat the regression check. With those tests applied to `7fa7d2a`, all four
publication probes failed and both blocking tests passed. The updated privacy
unit file passed all 39 tests. Ruff format and lint and mypy passed on `91b8293`.
The focused loopback run passed all 59 tests in 265.24 seconds.

The serial default suite on `91b8293` passed 1,765 tests with 108 skipped in
466.86 seconds. Comparison with the preserved full run of Forge `f295151`
retained all baseline IDs and added 23 passing IDs, including six for N1.
There were no new failures, errors or skips. The earlier Forge login failure
passed on this revision and was the only status change. The comparator
returned 1 for that change and the added IDs. The JUnit reports and comparison
log for this follow-up use the `n1-` prefix in `%TEMP%\taskbot-rekap-v3-proof`.
Verification used synthetic loopback.

## F509 — VERIFIED — Structural HTTP header values can collide with the published host

The owner supplied the sanitized failure counts from Forge `adb6477`.
The scan reported `private_values=0 raw_values=2 source_header_value=1
section_network=1` and created no files. Those counts establish that a header
value contributed to the block, but do not identify the header or output path.

The loopback merchant now returns `Server-Timing: localhost` from its API.
The same hostname appears in `network` and `other_hosts`. Applying the updated
fixture to a snapshot of `adb6477` reproduced the block at the zero-hits
assertion with `raw_values=1`, `source_header_value=1`, `section_network=1`
and `section_blocked=1`. The capture keeps the header-name shape and
publishes with zero hits on `35e525c`. The header policy
excludes standard structural values from raw observations, keeps unknown
values in the raw scan and checks credential and identifier values as private.
An `X-User-Id` header with the same loopback value still blocks publication.

## F510 — VERIFIED — Fail-closed diagnostics identify safe output locations

On exit 3, the CLI prints `leak_match` lines after the existing counts.
The tests cover an allowed header name, `<other-header>`, list indexes reduced
to `[]`, and hostname and unknown keys replaced by `<host>` and `<key>`.
Pattern-only hits also report their output paths. The publication and CLI
tests verify that a blocked capture leaves no output folder. The
[owner guide](../guides/how-to-use-taskbot.md#capture-rekap-penjualan-for-review)
describes the diagnostic format.

### V4 verification

The baseline was a clean archive of Forge `adb6477`. It passed 1,765 tests
with 108 skipped in 475.29 seconds. After the baseline finished, the isolated
archive received only the updated integration test file for the regression
probe. Run the probe with `-k navigation_network_dom` against
`tests/integration/test_rekap_capture.py`.

The baseline, focused run and full branch run used scratch `LOCALAPPDATA`,
distinct `--basetemp` directories, `PYTHON_DOTENV_DISABLED=1` and the existing
Playwright browser installation. The default suites ran serially without
`TASKBOT_QUOTA_TEST_DB`. Use the verification commands above with the V4
scratch paths. The JUnit reports and comparison are stored under
`%TEMP%\taskbot-rekap-v4-45382db5`.

The first focused run failed because the new user-ID test expected only the
network and host-map paths. The fixture also includes the same host under
`blocked_third_party[].host`. The corrected test on `171aed7` checks all three
locations and both section counts.

All 63 focused tests passed on `171aed7` in 304.30 seconds. Its default suite
passed 1,768 tests with 108 skipped and one failure. The newly added user-ID
case received zero requests at the loopback server, so it never observed a
header. The `1ef2c2a` regression feeds the header directly through
`Capture.header_names` and exercises the same `Capture.publish` checks.
The positive structural-header test still runs through the loopback shop.

All 63 focused tests passed on `1ef2c2a` in 286.42 seconds. Its full default
suite passed 1,768 tests with 108 skipped and one failure. The main loopback
test published with zero hits, then failed with `KeyError: 'response_header_names'`
when the profile request started during the login stage. Login only records
the request envelope. The `d847840` test keeps the profile assertion and
checks the header shape on the post-login search response.

Ruff format, Ruff lint and mypy passed on `d847840`. The focused rerun passed
60 cases before the existing `unknown-document` stop-reason case returned
`login / browser_error` with zero requests received. The case and the two
remaining cases passed in a fresh replay in 32.72 seconds, covering all 63
focused IDs across the two runs. Real-shop verification remains with the
owner under DEC-051.

The final default suite on `d847840` finished with 1,768 passed, 108 skipped
and one failure in 545.89 seconds. The JUnit comparison against `adb6477`
retained every baseline ID, added four passing IDs and kept the same skip
set. The only changed status was
`test_capture_navigation_network_dom_measurements_and_hidden_search`.
Its capture completed with zero hits and the expected header shape on the
search response. The existing assertion about hosts in the login envelope
failed because the IPv6 analytics requests were classified during login.
The capture still blocked those requests.

Isolated replays on `d847840` and on the restored, unmodified `adb6477`
fixture both failed at that same assertion with the same extra loopback
host. The baseline full run had passed the case. The implementation does
not change stage classification, and the existing assertions were retained.
The clean full-suite gate remains open. See `post-login-suite.xml`,
`post-login-comparison.log`, `post-login-single.xml` and `forge-single.xml`
in the V4 scratch directory.

## F511 — VERIFIED — Capture output vocabulary is excluded from the raw scan

The review at `d7628a1` reproduced raw false positives from API JSON keys
`pages`, `method` and `scrolls`. They collided with the capture envelope
and network keys. The owner counts do not identify the second raw value in
the real run.

On `b43b3a8`, the raw vocabulary includes all static capture JSON keys and
their component words. The private matcher still blocks those strings when
the capture observes them as private. The regression probes pass through
`Capture.body_schema` and `Capture.publish`. The diagnostics now include
`source=` for observations and pattern hits. Tests exercise JSON and query
keys, query values, header names, path segments, and non-JSON body text.

## F512 — VERIFIED — Short marker-only header values use the raw scan

The review reproduced private matches from `X-Auth-Type: text` and
`X-Token-Kind: digits` against shape labels. On `b43b3a8`, both are raw
observations and publish with zero hits. A marker-only value of exactly
eight characters still blocks as private when it appears in the output.
Tests also cover a shorter explicitly private token and a short cookie value.

## F513 — VERIFIED — Dashboard requests enter read-only capture with schemas

Previously the request route enabled read-only before `Capture.run` set
the dashboard stage. Dashboard fetches could therefore be recorded as
login and omit their schemas. The early transition in `b43b3a8` sets the
dashboard stage at the same time as the read-only guard. The main-frame
navigation fallback makes the same transition once. The loopback regression
requires the dashboard profile response schema and retains the earlier
login-envelope and blocked-request checks.

The named navigation test passed five consecutive standalone runs in
18.48, 18.03, 17.04, 16.97 and 17.00 seconds, each with a fresh
`LOCALAPPDATA` and `--basetemp`. Use
`tests/integration/test_rekap_capture.py -k navigation_network_dom` to
repeat it. Ruff format, Ruff lint, and mypy passed on `b43b3a8`.

The two Rekap test files passed all 79 focused cases in 259.90 seconds.
The review-fix runs used `PYTHON_DOTENV_DISABLED=1`, scratch
`LOCALAPPDATA` and the installed Playwright browser binaries. The focused
and default runs used distinct `--basetemp` paths and ran serially.
Their JUnit reports are under `%TEMP%\taskbot-rekap-v4-review-fixes`.

The serial default suite passed 1,785 tests with 108 skipped in 505.02 seconds
on `b43b3a8`. The test-ID comparison with the preserved clean `adb6477` run
retained all 1,873 baseline IDs and all their outcomes. It added 20 passing
IDs with no new skips, failures or errors. The comparator returned 1 for the
added IDs. See `suite.xml` and `comparison.log` in the review-fix scratch
directory and `forge-browser.xml` in the V4 scratch directory. This closes
the clean default-suite gate above. Real-shop verification remains with the
owner under DEC-051.
