# Rekap shadow fixes after pilot 1 (RS1)

Branch `refido/rekap-rs1-shadow-fix`, based on local `forge` at `579e4a5`.
Agent D (Opus, high effort). Everything stays under `TASKBOT_REKAP_SHADOW`; no
new switch.

Pilot 1 produced no Rekap evidence for two reasons
([pilot 1 note](2026-12-07-rekap-shadow-pilot-1.md)):

- F650: the reader blocked the dashboard's own GET requests and then never saw
  the **Laporan Penjualan** tile.
- F651: the receipt observer watched the wrong route.

This branch fixes both in the loopback shop and in the shadow code. Nothing
here contacted the real shop.

The tiers of F650 (PARTIAL) and F651 (VERIFIED) do not change. F650 stays
PARTIAL because the real dashboard still has not been seen to wait for its
GET requests; the second pilot will show it through `failed_step`.

## F656 · VERIFIED · The reader passes the shop UI's own GET requests

`BrowserReader.ui_read` in
`src/business_workflow/operator_run/rekap_reader.py` decides which requests
`_route` sends on. While the reader is installed, a main-frame, non-navigation
GET on the shop origin or the shop API origin is sent on. This is the same
rule as `route_request` in `scripts/rekap_capture_browser.py`.

- **How it is sent:** with `route.fetch(max_redirects=0, max_retries=0)` and
  `route.fulfill`.
- **What it does not do:** it never reads the body, never queues the request
  and never counts it against the request budget.

What is unchanged:

- Non-GET requests, redirected requests, other frames and every other host are
  aborted.
- Document navigations are still checked by `document_allowed`.
- Rekap data reads are still queued, budgeted and parsed by `read_key`.
- A request on a Rekap data path that `read_key` does not accept is never sent
  on, on either origin. `rekap_data_path` decides what counts as one, in any
  spelling (review RRS1 findings 1 and 2):
  - it drops `;` path parameters from every segment, before and after
    percent-decoding;
  - it percent-decodes until the path is stable (at most four rounds);
  - it collapses repeated slashes, drops a trailing slash and ignores case.

  The normalized path is a Rekap data path when it equals one of the three
  data paths, continues one with `.`, or ends with one (any prefix). The report
  and summary paths also count when continued with `/`.

  The detail path `/general/v1/transactions` does not take the `/` rule. The
  real dashboard reads `/general/v1/transactions/manual/status`, and the
  detail page reads `/general/v1/transactions/<id>`; both stay UI reads. The
  reader does not widen what counts as a Rekap read.

  A spelling that normalization cannot settle fails closed and also counts
  (`_ambiguous`, review RRS1b finding 1):

  - a `%` is still left after the decode rounds;
  - after decoding, a segment is `.` or `..`, with or without `;` parameters;
  - decoding added a `/` or a `;`, so an encoded one changes the segments.

  An encoded character that changes no segment, such as `%5B` in a Next.js
  chunk name, is still a UI read.
- A GET that carries `X-HTTP-Method-Override`, `X-HTTP-Method` or
  `X-Method-Override` (any case) is aborted with the non-GET requests, before
  the navigation check and before `read_key`. A qualified Rekap read that
  carries one is never queued (review RRS1 finding 6, RRS1b finding 2).
- A redirect or 429 on a sent-on GET still stops the reader, with
  `redirect_blocked` or `shop_throttled`. A 401 or 403 stops it only on a
  navigation or a Rekap read; see F659.

One status changed. A 304 on a request that is not a Rekap read is now
delivered instead of raising `redirect_blocked`, as the capture does. The
browser revalidates cached dashboard reads.

The old `/_next/static/` rule is no longer needed: static files are GETs on
the shop origin.

**Fake shop.** In `tests/harness/worker_shop.py`, `/merchant/app` is now the
reader's dashboard. Its tile is hidden until three GETs succeed: profile,
notifications and manual-transaction status. All three are defined in
`tests/harness/rekap_fixture.py`:

- profile and notifications use fixture-only paths;
- manual-transaction status uses the real path,
  `/general/v1/transactions/manual/status`, from the owner's capture.

The report page also hides **Rekap Penjualan** until a merchant GET succeeds.
`RekapLedger.dashboard_reads` records which of these GETs reached the server,
and `RekapLedger(broken_read=<path>)` makes one of them answer 503.

The operator's own home page (`/`) is unchanged. It still has the visible
tile and the products script. The reader's dashboard does not fetch products;
see Limitations.

## F657 · VERIFIED · The shadow names the reader step that failed

Each reader action in `BrowserReader` runs inside `_step(<name>)`. If an
exception leaves the step, the reader keeps the first step that failed, as
`failed_step`.

`ShadowRun._run` copies it to `self.failed_step`, but only if the value is in
`FAILED_STEPS`. `_write` then adds it:

- to `rekap-shadow.json` as a top-level `failed_step`;
- to the `account.rekap_shadow` log event as `failed_step=`.

The value is `null` when no step failed or no comparison ran. It is never page
text.

The vocabulary is the `Step` literal, also exposed as `FAILED_STEPS`:

| Step | Reader action |
| --- | --- |
| `dashboard` | open `/merchant/app` |
| `report_tile` | wait for and click **Laporan Penjualan** |
| `summary_read` | wait for the summary read |
| `recap_button` | wait for and click **Rekap Penjualan** (`btnSaleRecap`) |
| `day_range` | open the date range field |
| `month` | read or open the month header |
| `year` | open the year list and pick the year |
| `month_short` | pick the short month |
| `day` | pick the day twice (range start and end) |
| `range_shown` | wait until the chosen range is shown |
| `detail_tab` | select **RINCIAN PENJUALAN** and stay on the report route |
| `report_read` | wait for the Rekap list read |
| `search_field` | type the customer number into the search |
| `search_read` | wait for the search read |
| `detail_row` | wait for and click the row's detail button |
| `detail_read` | wait for the detail read |
| `reread_wait` | wait between re-reads |

Parsing errors after a read arrives, such as `invalid_shape`, are not steps.
The step records where the reader stopped; the reason code still records why.

A search failure for one attempt is caught and the comparison goes on. The
first step is kept, so a later failure does not hide it.

The published reason codes in `src/shared/rekap_shadow_summary.py` are
unchanged. The summary projection ignores the new key (see Registration
request).

## F658 · VERIFIED · The observer counts the sale receipt route by kind

`receipt_kind(url, origin)` in
`src/business_workflow/operator_run/rekap_run.py` returns one of two kinds, or
nothing:

- `sale_struk`: path exactly `/merchant/app/sale/struk`, with a
  `transactionId` query key;
- `detail_receipt`: path `/merchant/app/transaction-detail` with
  `receipt=true` and a `transactionId` query key (the old rule).

Both require the exact shop origin and a main-frame navigation.
`PilotObserver._navigation` counts both in `receipts.by_attempt`, so
`receipts.matches_confirmed` and `receipt_attempts` use both.

The kinds are kept apart in a new `pilot_evidence.receipt_kinds`:

```json
"receipt_kinds": {
  "sale_struk": {"attempts": 1, "navigations": 2},
  "detail_receipt": {"attempts": 0, "navigations": 0}
}
```

`attempts` counts attempt positions with at least one navigation of that kind.
The output holds counts only. No transaction ID is kept or written.

**Where the kinds are written.** The task asked for the kinds inside
`pilot_evidence.receipts`. Two existing integration assertions compare that
object exactly:

- `test_pilot_stock_distinguishes_unconfirmed_sale_outcomes`;
- `test_pilot_counts_pre_submit_skip_at_separate_attempt_position`.

So the kinds are a sibling key, next to the existing `receipt_attempts`, and
no existing test changes. Review RRS1 (finding 4) and the coordinator agreed
to keep the sibling for pilot 2. At the P2 merge, which rewrites this area
anyway, `receipt_kinds` folds into `receipts.by_kind`. That merge needs an
owner-approved mapping for these two edits:

- before: `{"by_attempt": {...}, "matches_confirmed": ...}`;
- after: the same object plus `"by_kind": {...}`.

**Fake shop.** A sale with a Rekap ledger now redirects to
`/merchant/app/sale/struk?transactionId=<id>`. That route serves the receipt
page only for one `transactionId` key that matches a ledger sale. The old
detail receipt route is still served.

`RekapLedger(receipt_route="detail")` sends the sale to the old detail receipt
route instead. `test_detail_receipt_route_is_still_counted_by_kind` checks
that route end to end (review RRS1 finding 5). It counts as `detail_receipt`,
and `matches_confirmed` is true.

## F659 · VERIFIED · A refused UI read is delivered and counted, not fatal

The first RS1 revision (`f3a4171`) sent the dashboard's GETs on through
`_send`, the path that documents and static files also use. A 401 or 403 on
any of them set `session_lost` and ended the comparison. Review RRS1 (finding
3) showed the risk: a peripheral read, such as notifications, that answers 403
for this account would make every pilot 2 comparison fail at `report_tile`.

**Resolution (coordinator decision, 2026-12-08).** `_send` takes `ui=True` only
for a non-navigation pass-through GET:

| Answer | Navigation or Rekap read | Pass-through UI read |
| --- | --- | --- |
| 304 | delivered for a navigation; `redirect_blocked` for a Rekap read | delivered |
| other 3xx | `redirect_blocked`, stop | `redirect_blocked`, stop |
| 401 or 403 | `session_lost`, stop | delivered to the page, counted |
| 429 | `shop_throttled`, stop | `shop_throttled`, stop |

The count is `ui_reads_refused`: a run-level integer in `rekap-shadow.json` and
a field of the `account.rekap_shadow` log event. It holds no path, query or
body.

A real session loss is still caught in three ways:

- the UI's login redirect is a navigation that `document_allowed` refuses;
- `_pump` checks for the login page on every step;
- the Rekap data reads stay fail-closed.

**The reason code can differ (review RRS1b finding 3).** A real session loss
may now first show as `unexpected_route` instead of `session_lost`. A
peripheral read that answers 401 or 403 is delivered to the page, so the SPA
sees it before any Rekap read does. If the SPA reacts with a hard navigation
to its login page, that navigation is a document `document_allowed` refuses,
and `_route` records `unexpected_route` before `_pump` can see a login URL. If
the SPA routes on the client instead, `_pump` sees the login page and records
`session_lost`. Either way the comparison stops and nothing is settled; only
the code differs. Pilot 2 triage should therefore read `unexpected_route`
together with `ui_reads_refused > 0` as a possible session loss.

A delivered 401 may also start the SPA's own logout handling, for example by
clearing its stored token. A logout POST is still aborted. The operator's
browser does the same outside the shadow, so a logout after a refused read in
pilot 2 is not a shadow bug (review RRS1b observation 4).

Evidence:

- `test_refused_ui_get_is_delivered_and_counted`;
- `test_throttled_ui_get_still_stops_the_reader`;
- `test_refused_navigation_still_means_session_lost`;
- `test_refused_rekap_read_still_means_session_lost`;
- `test_refused_ui_reads_reach_the_artifact_and_the_log`;
- mutations N10 to N15 (see Review RRS1 fixes).

Whether the real dashboard refuses any read is still unknown. Pilot 2 shows it
as `ui_reads_refused`.

## Red and green runs

Every run used these settings:

- `PYTHON_DOTENV_DISABLED=1`;
- `PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`;
- a scratch `LOCALAPPDATA` and a scratch `--basetemp` under the session
  scratch folder;
- `uv run --locked python -m pytest`.

**Red (`4b542ea`).** At this commit the tests and harness are new and `src`
equals `forge`.

- `tests/unit/test_rekap_rs1_shadow_fix.py`: **31 failed, 42 passed**. The
  pass-through cases were aborted. `failed_step`, `FAILED_STEPS`,
  `receipt_kind` and `receipt_kinds` did not exist. The 42 that passed check
  blocks that already held on `forge`.
- `tests/integration/test_rekap_shadow.py`: **17 failed, 8 passed** in 7 min 33
  s.
  - Every existing case that reaches Rekap through the new fake failed with
    `assert 'error' == 'match'`: the tile never appeared. The fake reproduces
    pilot 1.
  - `test_pilot_counts_pre_submit_skip_at_separate_attempt_position` and
    `test_sale_receipt_route_is_counted_by_kind` failed on
    `matches_confirmed: False`: 0 struk receipts counted.
  - `test_failed_dashboard_read_names_the_missing_control` failed on
    `KeyError: 'failed_step'`.

**Green.**

- At `7d082cb`, the unit file and the other Rekap unit files passed: 176
  passed. Those files are `test_rekap_pilot_observer.py`,
  `test_rekap_shadow_hook.py`, `test_rekap_shadow_matching.py`,
  `test_rekap_reason_vocabulary.py` and
  `test_rekap_shadow_earlier_boundary.py`.
- `tests/integration/test_rekap_shadow.py` passed **25 of 25** in 5 min 59 s.
  No existing test changed. The `run_pilot` fixture gained an optional
  `broken_read` argument with a default of `None`.

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
$env:PLAYWRIGHT_BROWSERS_PATH = 'C:\Users\user\AppData\Local\ms-playwright'
$env:LOCALAPPDATA = '<scratch>\localappdata'
uv run --locked python -m pytest --basetemp <scratch>\bt\red_unit -q tests/unit/test_rekap_rs1_shadow_fix.py
uv run --locked python -m pytest --basetemp <scratch>\bt\red_int -q tests/integration/test_rekap_shadow.py
```

## Mutations

The script applied each mutation to one source file, ran the named tests with
`python -m pytest -q -x`, and restored the file. `git status` was clean after
each batch. All 13 unit-level mutations were killed. M9 survived its first run;
`test_first_failed_step_is_kept_and_success_records_none` was added in
`3536108` and kills it.

| ID | Mutation | Killed by |
| --- | --- | --- |
| M1 | re-abort the dashboard GETs (`ui_read` branch disabled) | `test_shop_ui_get_passes_untouched_and_unbudgeted`, and in integration `test_reader_reaches_rekap_after_the_dashboard_reads` (`'error' == 'match'`) |
| M2 | drop the struk rule | `test_receipt_kind_accepts_the_sale_and_history_routes_only`, and in integration `test_sale_receipt_route_is_counted_by_kind` |
| M3 | allow a non-GET (method check removed) | `test_non_get_to_the_shop_or_api_is_still_aborted`, and in integration `test_reader_reaches_rekap_after_the_dashboard_reads`: the report page's POST reached the shop, got 403 and stopped the reader |
| M4 | send unqualified Rekap data paths on | `test_rekap_data_paths_are_never_passed_through` |
| M5 | send every host on | `test_third_party_and_lookalike_hosts_are_still_aborted` |
| M6 | send other frames on | `test_other_frames_and_redirected_gets_are_still_aborted` |
| M7 | deliver redirects on UI GETs | `test_redirect_on_a_shop_ui_get_is_blocked` |
| M8 | never record `failed_step` | `test_missing_report_tile_records_its_step` |
| M9 | last failed step wins | `test_first_failed_step_is_kept_and_success_records_none` |
| M10 | struk counted on any origin | `test_receipt_kind_accepts_the_sale_and_history_routes_only` |
| M11 | struk counted without `transactionId` | `test_receipt_kind_accepts_the_sale_and_history_routes_only` |
| M12 | both kinds counted as `sale_struk` | `test_sale_receipt_route_counts_and_kinds_are_kept_apart` |
| M13 | `failed_step` dropped from the log event | `test_failed_step_reaches_the_artifact_and_the_log` |

## Review RRS1 fixes

Review RRS1 (Agent C) approved `f3a4171` with should-fix items. The fixes are
in `68afaac` (tests, red), `28eb5be` (fix) and `7583ae1` (coordinator
correction to the prefix rule). They are listed in the review's order.

1. **Data path spellings (finding 1).** `rekap_data_path` replaces the
   exact-match check in `ui_read`; F656 describes the rule.

   Before the fix, 20 of the 26 spelling cases in
   `test_rekap_data_path_spellings_are_never_passed_through` passed through.
   Those cases are 13 spellings, on both the API origin and the shop origin.
   They include `report;x=1`, `report%3Bx=1`, `report.json`,
   `/api/general/v3/transactions/report` and double-encoded `%2572eport`.

   **Coordinator correction (2026-12-08).** A `/` prefix rule on the detail
   path would abort the real dashboard read
   `/general/v1/transactions/manual/status` and hide the tile again. Only the
   report and summary paths take the `/` rule. To guard against this:

   - the fake dashboard now needs that real path before it shows the tile;
   - `test_shop_ui_get_passes_untouched_and_unbudgeted` and
     `test_other_paths_are_not_rekap_data_paths` hold manual-status and
     `/<id>` rows.

   At `28eb5be`, which still used the `/` rule for every data path, six of
   these cases failed. They pass at `7583ae1`.

   The normalization is a strict superset of the coordinator's
   unreserved-only decoding. Parameters are stripped before decoding as well,
   so every path that rule catches is caught here too. Full decoding also
   catches `%3B` and `%25` forms, which the review asked for.
2. **Normalization tests (finding 2).** The uppercase, `//` and `%72eport`
   cases are in the same tests. The reviewer's M3 (`path.rstrip("/")`) is
   mutation N1 below and is killed.
3. **F659 (finding 3).** The coordinator chose the reviewer's rule; F659
   records the resolution.
4. **Receipt kinds (finding 4).** They stay a sibling for pilot 2 and fold into
   `receipts.by_kind` at the P2 merge (F658).
5. **Detail receipt route (finding 5).** Covered by the integration test
   `test_detail_receipt_route_is_still_counted_by_kind`, using
   `RekapLedger(receipt_route="detail")`.
6. **Method override headers (finding 6).** Covered by
   `test_method_override_header_on_a_ui_get_is_aborted`.
7. **Exact struk match (finding 7).** Left as it is, as instructed.

**Mutations.** They were run with
`<scratch>/mutate2.py`, one at a time, each restored afterwards. Unit-level
runs used `tests/unit/test_rekap_rs1_shadow_fix.py`. All 16 were killed.

| ID | Mutation | Killed by |
| --- | --- | --- |
| N1 | normalization is `path.rstrip("/")` only (reviewer M3) | `test_rekap_data_path_spellings_are_recognized[/GENERAL/V3/TRANSACTIONS/REPORT]` |
| N2 | keep `;` path parameters | `...recognized[/general/v3/transactions/report;x=1]` |
| N3 | no `/` rule for report and summary | `...recognized[/general/v3/transactions/report/export]` |
| N4 | no ends-with rule | `...recognized[/api/general/v3/transactions/report]` |
| N5 | decode once | `...recognized[/general/v3/transactions/%2572eport]` |
| N6 | case-sensitive | `...recognized[/GENERAL/V3/TRANSACTIONS/REPORT]` |
| N7 | `/` rule for the detail path too (the rule before the correction) | `test_shop_ui_get_passes_untouched_and_unbudgeted[.../general/v1/transactions/manual/status]` |
| N8 | no `.` suffix rule | `...recognized[/general/v3/transactions/report.json]` |
| N9 | ignore method override headers | `test_method_override_header_on_a_ui_get_is_aborted[x-http-method-override]` |
| N10 | UI 401/403 fail closed (the old F659 behavior) | `test_refused_ui_get_is_delivered_and_counted[401]` |
| N11 | 401/403 delivered on every send | `test_refused_navigation_still_means_session_lost[401]` |
| N12 | UI 429 delivered too | `test_throttled_ui_get_still_stops_the_reader` |
| N13 | refused UI reads not counted | `test_refused_ui_get_is_delivered_and_counted[401]` |
| N14 | `ui_reads_refused` left out of the artifact | `test_refused_ui_reads_reach_the_artifact_and_the_log` |
| N15 | `ui_reads_refused` left out of the log | `test_refused_ui_reads_reach_the_artifact_and_the_log` |
| N16 | drop the detail receipt rule | `test_receipt_kind_accepts_the_sale_and_history_routes_only[...transaction-detail...]` |

**Integration-level mutations.** Each ran the single named test.

| ID | Mutation | Test | Result |
| --- | --- | --- | --- |
| N7 | detail `/` rule | `test_reader_reaches_rekap_after_the_dashboard_reads` | KILLED: the real manual-status read was aborted and the tile stayed hidden |
| N16 | drop the detail receipt rule | `test_detail_receipt_route_is_still_counted_by_kind` | KILLED |
| M1 | re-abort the dashboard GETs | `test_reader_reaches_rekap_after_the_dashboard_reads` | KILLED |
| M2 | drop the struk rule | `test_sale_receipt_route_is_counted_by_kind` | KILLED |
| M3 | allow a non-GET | `test_reader_reaches_rekap_after_the_dashboard_reads` | KILLED |

M1, M2 and M3 also stay killed at unit level against the hardened code.

**Focused runs at `7583ae1`.**

- `tests/unit -k rekap`: 332 passed.
- `tests/integration/test_rekap_shadow.py`: 26 passed in 5 min 26 s. That is
  the 25 earlier cases plus the detail receipt route.
- Ruff format and lint, `mypy .` (383 files) and scoped strict mypy on both
  modules: all passed.

An integration run at the intermediate `28eb5be` was stopped part-way, once
the correction superseded that commit, and its processes were ended. No result
from it is used.

**Full default suite at `7583ae1`.**

- **Setup.** Same environment as below, with a fresh `LOCALAPPDATA` and base
  directory. `PILOT_DB_PASSWORD` and `TASKBOT_QUOTA_TEST_DB` were unset, so the
  PostgreSQL cluster was not used.
- **Result.** 2,304 passed and 109 skipped in 15 min 27 s.
- **Comparison.** Compared with the same `forge` `579e4a5` baseline XML
  (`forge` has not moved), `compare_junit` reported:
  - 0 new failures, 0 vanished IDs, 0 new skips, 0 changed statuses and 0
    changed failure messages;
  - 155 added IDs.
- **Skips.** The skipped set is identical.

## Review RRS1b fixes

Review RRS1b (Agent C) approved `ae2b1d9` with three nits. Task NRS1 fixes
all three. The tests are in `7bc55fd` (red) and the fix is in `3fe4cff`.

1. **Exotic spellings fail closed (finding 1).** `_ambiguous` in
   `rekap_reader.py` adds the three rules listed under F656. Every spelling in
   the review's probe is now a data path, including five-times-encoded
   `%2525252572eport`, `/x;%2Fgeneral/...` and `x%2F..%2Freport`.
   - Tests: `test_ambiguous_spellings_fail_closed` (13 spellings) and
     `test_ambiguous_spellings_are_never_passed_through` (the same 13 on both
     origins).
   - Guard against over-blocking: `test_encoded_paths_that_change_no_segment_still_pass`
     covers `%5B...%5D` in a chunk name, `x..y.js` and a trailing `%20`.
   - The real dashboard reads still pass:
     `test_shop_ui_get_passes_untouched_and_unbudgeted` and
     `test_other_paths_are_not_rekap_data_paths` are unchanged and green.
2. **Method override on every GET (finding 2).** The header check moved into
   the first guard of `_route`, next to the method check. It runs before the
   navigation check and before `read_key`.
   - Tests: `test_method_override_header_on_a_qualified_rekap_read_is_aborted`
     (three headers) and `test_method_override_header_on_a_navigation_is_aborted`.
   - The header check follows the method check, so a non-GET is aborted
     before its headers are read.
3. **Session loss reason (finding 3).** The F659 section now says that a real
   session loss may first show as `unexpected_route`, and why.

**Red run at `7bc55fd`.** `tests/unit/test_rekap_rs1_shadow_fix.py`: 43 failed
and 153 passed. The 43 are the 26 pass-through cases, the 13 recognition
cases, the 3 qualified-read override cases and the navigation case. The 3
over-blocking guards passed before the fix, as they should.

**Mutations.** `<scratch>/mutate3.py` applied each mutation to
`rekap_reader.py`, ran `tests/unit/test_rekap_rs1_shadow_fix.py` and restored
the file. All 9 were killed.

| ID | Mutation | Killed by |
| --- | --- | --- |
| K1 | no `%` check | `test_ambiguous_spellings_fail_closed[/general/v3/transactions/%2525252572eport]` |
| K2 | no encoded `/` or `;` check | `...fail_closed[/x;%2Fgeneral/v3/transactions/report]` |
| K3 | no dot-segment check | `...fail_closed[/general/v3/transactions/../transactions/report]` |
| K4 | dot check without stripping `;` parameters | `...fail_closed[/general/v3/transactions/x/..;y/report]` |
| K5 | any `%` in the raw path fails closed | `test_encoded_paths_that_change_no_segment_still_pass[/_next/static/chunks/pages/merchant/%5Bid%5D-0a1b.js]` |
| K6 | override checked after `read_key` (the RRS1b state) | `test_method_override_header_on_a_qualified_rekap_read_is_aborted[x-http-method]` |
| K7 | override checked after navigations, before `read_key` | `test_method_override_header_on_a_navigation_is_aborted` |
| K8 | only `/` counted as an encoded mark | `...fail_closed[/general/v1/notifications%3Bx]` |
| K9 | `rekap_data_path` ignores `_ambiguous` | `...fail_closed[/general/v3/transactions/%2525252572eport]` |

**Not covered, by design.** An encoded backslash, space or NUL after a data
path (`/general/v1/transactions%5C`, `%20`, `%00`) decodes cleanly and changes
no `/` or `;` segment, so it is still a UI read. The review rated it as
needing a server that treats those characters as separators; the task did
not ask for it.

## Existing test change (owner approved 2026-12-08, DEC-066)

The coordinator approved this change on 2026-12-08, and the owner approved it
the same day; the coordinator records it as DEC-066. It is in its own commit,
`aca4196`, with no other change to the file.

| File | Before | After |
| --- | --- | --- |
| `tests/unit/test_rekap_shadow_hook.py`, `FakeRequest.__init__` | sets `url`, `method`, `redirected_from`, `frame`, `_navigation` | also sets `self.headers: dict[str, str] = {}` |

**Reason.** The reader now reads `request.headers` on every GET before
`read_key` (RRS1b finding 2). A real Playwright `Request` always has headers;
the empty dict means no override. Without the attribute, two existing tests
failed with `AttributeError`:
`test_get_to_allowlisted_data_path_is_queued_not_sent` and
`test_https_shop_reads_data_only_from_the_api_host`. No assertion, parameter
or test is changed, removed or skipped, and both pass unchanged after it. The
production code does not use `getattr` with a default, which would fail open.

## Verification

See [Full suite compared with forge](#full-suite-compared-with-forge) for the
default suite.

```powershell
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked mypy --strict --follow-imports=silent src/business_workflow/operator_run/rekap_run.py src/business_workflow/operator_run/rekap_reader.py
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-07-rekap-rs1-shadow-fix.md docs/plans/2026-11-23-findings.md
```

Results are in the Progress section.

**Switch off.** Every changed line in `rekap_reader.py` and `rekap_run.py`
runs only inside `ShadowRun`, which `AccountRunner` creates only with the
switch on. The harness changes run only when `WorkerShop` has a Rekap ledger.
`worker_runner.py`, which the external golden master uses, builds
`WorkerShop(port)` without one.

The switch-off cases still pass:

- `switch_off` in `test_shadow_uses_same_session_without_changing_outcome`
  (no artifact, no Rekap requests);
- `test_pilot_registers_no_observers_with_switch_off`;
- the switch-off comparisons in `test_rekap_shadow_hook.py`.

The external replay (`tests/harness/replay_external.ps1 -Mode golden`) needs
the PostgreSQL test cluster, which this task was not granted. It did not run.
F541's result applies to switch-off behavior, which this branch does not
change.

## Contract

**Receipt route rule, for P2 (`rekap_receipt.py` on `refido/rekap-p2-receipt`).**
A main-frame navigation is a receipt only if its scheme and host match the
shop origin exactly. Then the path decides:

- `/merchant/app/sale/struk`, exactly: no trailing slash and no deeper path.
  The query must have a `transactionId` key. Extra keys and a fragment are
  allowed. This is the page a sale opens (F651).
- `/merchant/app/transaction-detail`: as before, `receipt=true` (exactly one
  value) and a `transactionId` key. This is the customer-history receipt
  (F535).

P2's `parse_receipt_url` currently accepts only the detail route. At
integration it should accept the struk route under the same origin rule. The
struk route has no `receipt` key and, on the real shop, only the one
`transactionId` key.

P2's own checks on the ID value (UUID canonical form, known keys) are its own.
The shadow observer never reads the value.

Interface on this branch:

```python
ReceiptKind = Literal["sale_struk", "detail_receipt"]
def receipt_kind(url: str, origin: tuple[str, str]) -> ReceiptKind | None
```

**Reader guard.** A GET the shop UI makes for itself on
`shop_origins(shop_url)` is sent on unread and unbudgeted. A Rekap data path,
as `rekap_data_path(path: str) -> bool` decides, is never sent on that way; an
ambiguous spelling counts as one. A GET with a method-override header is
aborted, even a qualified Rekap read.

The three data paths are:

- `/general/v3/transactions/report`;
- `/general/transactions/v1/summary`;
- `/general/v1/transactions`.

A 401 or 403 on such a UI read is delivered to the page and counted in
`BrowserReader.ui_reads_refused`.

Phase 2 readers that reuse `BrowserReader` (P3 reconcile-only, P4 day total)
get this behavior and the `failed_step` and `ui_reads_refused` attributes.

## Registration request

- **Summary projection (P5/W3).** If the run summary should show
  `failed_step`, project `artifact["failed_step"]` only when it is in
  `rekap_reader.FAILED_STEPS`, for example as `failed_step: str | None` in
  `RekapShadowSummary`. That needs `src/shared/rekap_shadow_summary.py`, the
  API model and the GUI projection, which P5 owns. This branch does not edit
  them. The same applies to `ui_reads_refused`, a non-negative integer that
  can be projected as a count.
- **Receipt kinds.** `receipt_kinds` stays a sibling for pilot 2. It folds
  into `receipts.by_kind` at the P2 merge, with the owner-approved mapping of
  the two test edits listed under F658.
- **Strict modules.** No new `src` module was added. `rekap_reader.py` and
  `rekap_run.py` pass scoped `mypy --strict`, so they can join the strict list
  whenever the coordinator edits `pyproject.toml`.

## Limitations

- **Products on the reader's dashboard.** The fake dashboard at
  `/merchant/app` does not fetch products. If it did, the reader's two
  dashboard loads per snapshot would reach the products endpoint. The existing
  assertion `run.ledger.product_reads == 2` in
  `test_pilot_compares_stock_and_receipt_with_confirmed_sale` would then
  become 4. The unit test `test_shop_ui_get_passes_untouched_and_unbudgeted`
  covers a products GET on both origins instead. Adding products to the fake
  needs that one assertion changed (owner review).
- **Fake paths.** The profile, notifications and merchant paths in the fake
  are stand-ins. The pilot captures recorded those reads only as categories.
  The manual-transaction status path is real: the coordinator reported it from
  the owner's capture.
- **Sale outcome detector.** `sales_check_page.py` (F652) is untouched, as
  asked; it waits for the owner (Rekap pilot Q1).
- **Q22.** Nothing here depends on Operator API Q22.

## Full suite compared with forge

Both runs used the worktree's `.venv` Python. The two runs ran one after the
other, each with its own scratch `LOCALAPPDATA` and base directory and with
`-p no:cacheprovider`.

- The baseline ran on a tracked-file archive of `forge` at `579e4a5`.
- The candidate ran on this branch at `3536108`.
- `TASKBOT_REKAP_SHADOW`, `PILOT_DB_PASSWORD` and `TASKBOT_QUOTA_TEST_DB` were
  unset, so the shadow stayed at its default (off) except where a test sets it,
  and the PostgreSQL cases skipped.

```bash
git archive --format=tar 579e4a5 | tar -xf - -C <scratch>/forge
(cd <scratch>/forge && LOCALAPPDATA=<scratch>/la-forge <worktree>/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp <scratch>/bt/forge --junitxml <scratch>/forge.xml)
LOCALAPPDATA=<scratch>/la-cand .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp <scratch>/bt/cand --junitxml <scratch>/cand.xml
uv run --locked python -m scripts.compare_junit <scratch>/forge.xml <scratch>/cand.xml
```

| Run | Passed | Skipped | Failed | Time |
| --- | --- | --- | --- | --- |
| `forge` `579e4a5` | 2,149 | 109 | 0 | 14 min 38 s |
| branch `3536108` | 2,227 | 109 | 0 | 17 min 37 s |

`compare_junit` reported:

- 0 new failures, 0 vanished IDs, 0 new skips, 0 changed statuses and 0 changed
  failure messages;
- 78 added IDs: the 4 new integration cases and 74 new unit cases in
  `tests/unit/test_rekap_rs1_shadow_fix.py`.

The 109 skipped IDs are the same set in both runs. No load-sensitive failure
appeared, so nothing was rerun.

## Progress

- [x] Read the pilot 1 note, the reader, the observer, the harness and the
  existing shadow tests.
- [x] Harness and new tests, red against `forge` source (`4b542ea`).
- [x] Reader guard, `failed_step`, receipt kinds (`7d082cb`). Unit and
  integration tests green.
- [x] Mutations M1–M13 killed (`3536108` added the M9 test).
- [x] Ruff format and lint, `mypy .`, scoped strict mypy: all passed at
  `3536108`.
- [x] Full default suite: `forge` archive of `579e4a5` against this branch,
  compared with `python -m scripts.compare_junit`: 0 new failures.
- [x] Findings F656–F659 added to the index.
- [x] Markdown lint of this note and the findings index.
- Not run: the external golden-master replay, which needs the PostgreSQL
  cluster (not granted).
- [x] Review RRS1 fixes 1–6 and the coordinator's prefix-rule correction:
  `68afaac` (tests, red), `28eb5be` (fix) and `7583ae1` (correction).
  Mutations N1–N16 and M1–M3 were killed; F659 is resolved.
- [x] Focused unit and integration runs green at `7583ae1`.
- [x] Full default suite at `7583ae1` against `forge` `579e4a5`: 2,304 passed
  and 109 skipped. There were 0 new failures, 0 vanished IDs and 155 added
  IDs.
- [x] Markdown lint after the review fixes: 0 issues.
- [x] Review RRS1b nits 1–3 (task NRS1): `7bc55fd` (tests, red: 43 failed),
  `3fe4cff` (fix), `aca4196` (fixture change, owner approved, DEC-066) and
  this note. Mutations K1–K9 were killed.
- [x] Focused runs at `aca4196`:
  - `tests/unit -k rekap`: 378 passed;
  - `tests/unit/test_rekap_rs1_shadow_fix.py` with
    `tests/integration/test_rekap_shadow.py`: 222 passed in 5 min 30 s.
- [x] Ruff format and lint, `mypy .` (383 files), scoped strict mypy on both
  modules and Markdown lint of this note and the findings index: all passed.
  The full suite was not rerun, because only the reader and its unit tests
  changed.
- Open for the coordinator:
  - folding `receipt_kinds` into `receipts.by_kind` at the P2 merge (owner
    mapping);
  - whether the fake dashboard should fetch products (one assertion, 2 → 4);
  - the P5 projection of `failed_step` and `ui_reads_refused`.
