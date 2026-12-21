# Rekap capture: leave the receipt through KEMBALI KE HALAMAN UTAMA

Branch `refido/capture-return-home`, started from `forge` at `9be3361`.

## F535 — VERIFIED — The receipt has no back control

The owner ran the capture twice on `9be3361`, with `--date 2026-12-04` and
`--date 2026-12-05`. Both runs printed the same summary apart from the
request count (28 and 23):

```text
pages=9 requests=28 blocked_non_get=2 incomplete=1 stopped_reason=selector_not_found click_failure_detail=not_visible
```

The sanitized `capture.json` of each run records `stage=return_to_customer`
and `failed_selector=transaction_back`. Both runs passed the dashboard, the
report, the recap tabs, the customer detail and the receipt. The report tile
click raised no error, so the slow-click recovery from `eb7f753` was not
exercised.

On the receipt, `visible_controls` lists the single approved button
`KEMBALI KE HALAMAN UTAMA`, no test IDs and four withheld controls. The
receipt DOM contains neither `backBtn` nor `btnBack`. The customer detail
DOM does contain `backBtn`. The owner's screenshot of the stopped page shows
the receipt on the detail path with `receipt=true` and a transaction ID in
the query, and two buttons, KIRIM STRUK KE PELANGGAN and KEMBALI KE HALAMAN
UTAMA. The capture had expected a Back control on the receipt. That
expectation came from the synthetic fixture, not from a real recording.

### Change

The owner asked for the capture to leave the receipt with KEMBALI KE HALAMAN
UTAMA. The `return_to_customer` stage is replaced:

- **`return_home`** presses KEMBALI KE HALAMAN UTAMA and waits for the
  dashboard path without a query and the report tile. The click guard still
  forbids that button everywhere else. The exception applies only to the
  `return_home` selector step while the page is on the detail route. Catat
  Penjualan and KELUAR stay forbidden at every step. The read-only mode still
  blocks every non-GET request, and a route outside the allowlist stops the
  capture with `unexpected_route`.
- Without `--search` (the owner's command), the capture completes on the
  dashboard after `return_home`.
- With `--search`, **`return_to_report`** and **`return_to_recap`** open the
  report tile and the recap card again. The search then runs as before.
- The selector steps `transaction_back` and `customer_back` are removed.

Code: `Capture.click`, `Capture.details` and the new `Capture.reopen_recap` in
`scripts/rekap_capture_browser.py`.

### Tests

The synthetic receipt in `tests/integration/test_rekap_capture.py` now matches
the owner's screenshot. It has no Back control, a KIRIM STRUK KE PELANGGAN
button that is never pressed, and a home button that returns to the
dashboard. Before the code change, the main capture test stopped at
`return_to_customer`, which reproduced the owner's stop.

New tests:

- `test_capture_without_search_returns_home_from_the_receipt_and_completes`
  runs the owner's command shape. It expects `complete`, the last two pages
  `transaction_detail` and `return_home`, and no sale, logout or extra POST.
- `test_capture_stops_when_the_receipt_home_button_leaves_known_routes`
  sends the home button to an unknown route (`home-elsewhere` variant). It
  expects `unexpected_route` at `return_home` and no later stage.
- `tests/unit/test_rekap_capture_return_home.py` checks the forbidden-name
  pattern. Only `return_home` on the detail route may press the home button.
  The same step off the detail route, and other steps on and off it, still
  forbid it. Catat Penjualan and KELUAR stay forbidden in all four cases.

Two mutations were killed. Always forbidding the home button failed the unit
test and the no-search test. Granting the exception to every step except
`return_home` failed both unit tests that cover the exception.

### Existing test changes (DEC-058)

AGENTS.md allows changes to an existing test only through a mapping the owner
approves. DEC-057 is the precedent. The owner approved these as DEC-058:

| Test | Before | After | Reason |
| --- | --- | --- | --- |
| Fixture `transaction()` in `test_rekap_capture.py` | Back control `backBtn`; home button calls `forbidden('return-home')` | No Back control; KIRIM STRUK button; home button returns to the dashboard; `home-elsewhere` variant | Matches the real receipt (F535) |
| `test_capture_navigation_network_dom_measurements_and_hidden_search` | `third_party_aborted_count == 4` | `== 6` | Returning home renders the dashboard again and repeats its two blocked analytics POSTs |
| Same test | Calendar clicks `[…] * 2` | `[…] * 3` | Reopening the recap from the dashboard resets its range, so the search range is selected again |
| `test_capture_requires_exactly_one_button_in_the_first_history_row` | No page with stage `return_to_customer` | No page with stage `return_home` | The old stage no longer exists, so the old assertion could never fail |

The main test keeps its check that no request contains `mode=return-home`.
The fixture no longer sends it, so that part of the check is now always true.

### Verification

Focused capture and route tests: 115 passed and 1 failed in the first run.
The failure was
`test_rekap_capture_slow_click.py::test_report_click_timeout_recovers_after_delayed_render`.
It stops at `report_range`, before any changed code, and it passed when run
on its own. The full-suite comparison is below. Ruff format, Ruff lint and
mypy passed.

Both default suites ran serially with `PYTHON_DOTENV_DISABLED=1`, scratch
`LOCALAPPDATA` and pytest base directories, and no PostgreSQL cluster.

- Forge `9be3361` passed 1,933 tests and skipped 108.
- The branch passed 1,938 tests, skipped the same 108 and had one setup
  error.
- `python -m scripts.compare_junit baseline.xml candidate.xml` reported no
  vanished IDs, no new skips and six added IDs, all from this branch. The
  slow-click test passed in this run.
- The setup error was
  `test_capture_reports_fixed_stop_reason[missing-recap-report-expected_page_not_reached]`.
  The fixture's guard `handler.server_port != 8765` failed because the
  operating system happened to assign port 8765 to one of its loopback
  servers. The guard keeps the fixture off the live API port. The case
  passed when rerun, along with the other four cases of that test.

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $env:LOCALAPPDATA 'ms-playwright'
uv run --locked python -m pytest tests/unit/test_rekap_capture_return_home.py tests/integration/test_rekap_capture.py -q
```

### Real-shop verification on `b4aa4f7`

The owner was away from the PC and asked the agent to run both capture
commands (DEC-059). Before the runs, no TaskBot process was running, port
8765 was not listening and the main folder was clean on `forge` at
`b4aa4f7`. The agent read only the console summary and the sanitized
`capture.json`.

| Command | Console summary |
| --- | --- |
| `--date 2026-12-04` | `pages=9 requests=31 blocked_non_get=2 incomplete=0 stopped_reason=none` |
| `--date 2026-12-05` | `pages=9 requests=27 blocked_non_get=2 incomplete=0 stopped_reason=none` |

Both runs ended with `stage=complete` and no failed selector, click failure,
unexpected path, route stop, rejected document or redirect, unread response
or possible blocked dependency. The page list ends with `transaction_detail`
and `return_home`. The dashboard appeared within 150 to 200 ms after the home
button was pressed. The two blocked non-GET requests went to third-party
analytics hosts on the dashboard. No shop request was blocked.

The route diagnostics add one fact. For 2026-12-04, a past date, the report
and recap routes carried `startDate` and `endDate` query keys after the range
was picked. For 2026-12-05, the current date, they did not. Both carried
`mode=saleRecap` and the seven-character key from F524 after the tab click.
The `--search` path, which reopens the recap from the dashboard, did not run.

## F536 — UNVERIFIED — The real recap list yields no tabung chip count

Both owner runs report `summary_total_tabung=100`, `recap_rows_after_scroll=100`,
`recap_rows_with_tabung=0` and `recap_tabung_after_scroll=0`. The sanitized
recap DOM shows each row's quantity as a one-digit text node followed by a
separate `Tabung LPG 3 Kg` text node in the same element. The fixture renders
`N Tabung LPG 3 Kg` as one text node, and `TABUNG_CHIP` matches it there.
The text that `ROW_SCRIPT` reads on the real page was not observed, so the
cause is **UNVERIFIED**. Possible causes include no whitespace between the
two nodes. This affects only a capture measurement. The shadow check reads
the report API, not these chips. Both runs also counted exactly 100 rows,
which matches the summary total. It may also be a page-size limit.
