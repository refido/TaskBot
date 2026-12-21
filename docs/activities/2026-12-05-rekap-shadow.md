# Rekap Penjualan shadow reconciliation

Owner authorization is recorded in [DEC-056](../plans/2026-11-23-decisions.md).
Phase 1 reads Rekap in the existing operator session and writes a comparison.
It performs no settlement or customer retry.

## Supervised pilot

Set `TASKBOT_REKAP_SHADOW=1` in the CLI or backend worker's environment
before starting it. Use one operator with a small queue. Keep
`TASKBOT_INTERACTION_DEBUG`, `DEBUG` and `PWDEBUG` off. The switch defaults
to `0`.

**With the switch on, the sale itself runs in a different browser
environment.** Only the account run asks for it; the owner capture tool and
other users of the browser session are unaffected even when the variable
is set. For the whole operator session, from login through every sale:

- service workers are blocked, so they cannot bypass the read guard;
- every WebSocket the shop opens is proxied through Playwright to the shop.

The owner's captures showed that login and the dashboard work with service
workers blocked. The real sale flow has not yet run in this environment, so
the pilot is its first exposure. Watch the first pilot run's sales as
closely as the comparison. When the read starts, existing sockets are
closed from outside the socket handlers, and new sockets are left
unconnected.

A graceful stop (`stopped_by_owner`) skips the comparison entirely with that
reason code: no reads and no re-reads. The GUI force-kills the backend 180
seconds after a stop request, and the stopped run is left for a later
reconcile-only command. A `dashboard_unusable` stop is skipped the same way.

See [the example configuration](../../.env.example) for limits. The
defaults are a 120-second deadline, 40 data GETs, and at least 500 ms
between serialized data GETs. The request cap and pacing cover data GETs
only. Document navigations and `/_next/static/` assets are not counted or
paced and are bounded only by the deadline. Each snapshot navigates to the
dashboard twice. Missing confirmed sales can trigger two
complete re-reads at 30-second intervals. The default window starts five
seconds before the attempt and ends five seconds after its measured
boundary, with a five-minute maximum attempt duration. Clock skew before
the sale click gives an ambiguous result. The local reporter records
completion at second precision. The shop receipt has an independent UTC
epoch and the detail timestamp ending in `Z` is interpreted as WIB.

The comparison sits beside the operator's item reports as
`rekap-shadow.json`. Keep it private. Each attempt shows a masked number,
an event ID when available, a verdict and a reason. `match` is a shadow
attribution. `no_match_yet` means the expected row was unavailable in the
observed reads and is never a no-sale decision. `ambiguous` calls for review
of identity, boundaries or detail evidence. `error` indicates an unavailable
check. The day records show earlier explained sales, unmatched rows and
re-read counts. `visible_after_seconds` measures the elapsed time from the
shop timestamp to the first re-read that matched, an upper bound on the
observed lag. Existing run status and delivery continue independently.

The six local customer labels map by case and whitespace normalization to
`Rumah Tangga`, `Usaha Mikro`, `Petani Sasaran`, `Nelayan Sasaran`,
`Pengecer` and `Subpangkalan` in the wire response. An unmapped local
label yields `unmapped_customer_type`. The full number is only held in
memory for the exact search and never written in the comparison.

## Progress

- The capture guard rejected same-origin report routes when the query
  differed from the literal `mode=saleRecap` or a fragment was present.
  Agent A confirmed the owner captures retained only the path and stage.
  The owner's triggering URL state is **UNVERIFIED**. The shared route check
  now allows query and fragment state on the exact report path. The capture
  records structural route diagnostics for the next owner run.
- Agent A supplied the six wire categories and the single observed detail
  response shape. The detail cursor semantics are unverified. Phase 1
  treats multi-row or unfamiliar cursor shapes as ambiguous and sends no
  next-page request.
- Wire validation, matching and lag observation are committed with
  focused unit tests. The independent per-operator dummy Rekap ledger
  includes an explicitly synthetic tab query mutation and cursor pages.
- A Codex implementer built the work up to this point. After its usage
  limit, a Claude Sonnet 5.5 implementer continued the same branch and
  worktree without restarting.
- The account hook, reader, sale-path callback and dummy-shop browser matrix
  are committed. The pre-click callback is a class default of `None`, and
  any error it raises is discarded before the sale click (F526).
- The baseline comparison is committed evidence (F527). The switch-off
  golden master is F528.
- Agent C reviewed `a0e84dc` with the verdict "fix first". F529 to F533
  record the fixes for the WebSocket hang (B1), the graceful stop (B2),
  `BaseException` containment (B3), the review's test gaps and notes, and
  the re-run evidence.
- Known pre-existing, unchanged: `tests/harness/entry.py` and
  `tests/harness/replay_external.py` still call `close()` inside a
  `route_web_socket` handler in their browser isolation. They are harness
  code for the archived golden master and dummy shop, which open no
  WebSocket. They are left as they are so that the golden master is not
  altered.
- Not done in Phase 1: aggregate fields in the run summary. They are
  optional and were left out so that the API contract is unchanged.
  Settlement (Phase 2) and continuing after an unconfirmed sale (Phase 3)
  stay out of scope.

## F524 — VERIFIED — Rekap route stop came from a literal query check

The owner's four capture runs stopped with `unexpected_route` at stage
`rincian_penjualan` on `/merchant/app/transaction-report`. The capture
guard compared the query string with the literal `mode=saleRecap` and
rejected a fragment. Any tab-driven query or fragment change on the same
path therefore stopped the capture. The shared check
`is_report_route` in `src/web_automation/pages/rekap_navigation.py` now
accepts that exact path with any query or fragment. Safety comes from the
non-GET block and the host and path allowlists. The dummy shop's tab
mutates the query synthetically and reproduces the old stop
(`tests/unit/test_rekap_route_shape.py`). The real URL state after the
RINCIAN PENJUALAN click was never observed, so the cause on the real shop
is **UNVERIFIED**. The capture now records structural route diagnostics
for the next owner run: query key names, `mode` only when it is a known
word, and the fragment and trailing-slash flags.

The owner's two capture runs on `9be3361` verified the cause. After the
RINCIAN PENJUALAN click, the recorded route kept `mode=saleRecap` and added a
second query key of seven characters, with no fragment and no trailing slash.
The old literal check would have rejected that query. Both runs passed the
recap tabs and the customer detail without a route stop. They stopped later,
on the receipt, as described in
[F535](2026-12-05-capture-return-home.md#f535--verified--the-receipt-has-no-back-control).

Commit `2aa226e` moved the route constants into the shared module, which
left `scripts/rekap_capture.py` importing `DASHBOARD` through
`rekap_capture_browser` and failing mypy. Commit `73c76d8` imports it from
`rekap_navigation`.

## F525 — VERIFIED — The shadow comparison runs in the operator session

`tests/integration/test_rekap_shadow.py` runs the real `AccountRunner`,
`TransactionProcessor` and `PlaywrightSession` against the loopback dummy
shop and its independent per-operator Rekap ledger. All nine cases pass:

| Case | Run status (unchanged) | First attempt verdict |
| --- | --- | --- |
| `normal` | `completed` | `match` |
| `unconfirmed_present` | `needs_review` | `match` (exact search and detail) |
| `unconfirmed_absent` | `needs_review` | `no_match_yet` |
| `duplicate_mask` | `completed` | `match`; the decoy is excluded |
| `lag` (7 s visibility) | `completed` | `match`, `visible_after_seconds` ≥ 7 |
| `broken` | `completed` | `error` |
| `pagination` | `needs_review` | `ambiguous` (`detail_pagination_unverified`) |
| `stopped_by_owner` | `completed_with_errors` | `match` |
| `switch_off` | `completed` | no artifact, no Rekap request |

Each case submits exactly one sale and makes no forbidden request. The
artifact and the single `account.rekap_shadow` log line contain no full
number, customer name or token. Earlier same-day sales count as explained.

The cases first failed inside the full default suite. An earlier test
leaves a running asyncio loop on the main thread, and sync Playwright
refuses to start there. Commit `5a4feb2` runs the account run in a
one-worker executor inside the test. Production code is unchanged.

## F526 — VERIFIED — The sale path cannot be affected by the shadow

Two edits touch the sale path:

- `TransactionProcessor.rekap_pre_click` is a class attribute defaulting
  to `None`. The Codex draft set it only in `__init__`. Contract tests
  build processors with `__new__`, and in that case the sale path raised
  `AttributeError` before the click. The callback runs through
  `_record_rekap_pre_click`, which discards every `Exception` before
  `proses_penjualan()`. `ShadowRun.pre_click` only stores an in-memory
  record.
- `DatabaseReportSyncer.shadow_active_event_id()` reads the in-memory
  journal ID and does not open the journal.

`AccountRunner` sets the callback only when `TASKBOT_REKAP_SHADOW=1`.
`ShadowRun.run` and `skip` suppress every error. Tests:

- `test_rekap_pre_click_is_off_by_default`.
- `test_failing_rekap_pre_click_never_changes_the_sale`, for
  `RuntimeError`, `SessionExpiredError` and `KeyError`. The callback runs
  before the submit, and the submits, completions, errors, retries,
  limiter calls, confirmed and unconfirmed sets and recoveries equal those
  of a run without the callback.
- `tests/unit/test_rekap_shadow_hook.py`. With the switch unset or set to
  `0`, empty, `true` or `yes`, no shadow is created, no callback is set and
  no file is written. A failing shadow leaves the result, outcome and
  existing log events unchanged. The file also covers the request
  allowlist, the request and time budget, and log privacy.

## F527 — VERIFIED — No test ID vanished, failed or changed against forge

Both runs used `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA` and
separate `--basetemp` paths. The baseline ran from a temporary
`git worktree add --detach` of `e1ceb92`, which was removed afterwards.
The test cluster was stopped during both runs.

| Run | Result |
| --- | --- |
| Default suite, `forge` `e1ceb92` | 1,800 passed, 108 skipped |
| Default suite, `5a4feb2` | 1,852 passed, 108 skipped |
| `scripts/compare_junit.py` | 52 added, 0 vanished, 0 new failures, 0 changed status or message, identical skips |

Ruff format, Ruff lint and mypy (361 source files) pass.

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked python -m pytest --basetemp <scratch> --junitxml <xml> -q   # e1ceb92 worktree, then this branch
uv run --locked python scripts/compare_junit.py <base.xml> <candidate.xml>
```

Playwright needs `PLAYWRIGHT_BROWSERS_PATH` set to the real
`%LOCALAPPDATA%\ms-playwright` when `LOCALAPPDATA` points at a scratch
folder.

## F528 — VERIFIED — With the switch off, the golden master is byte-identical

The external golden master ran on `5a4feb2`. The harness clears the
environment, so `TASKBOT_REKAP_SHADOW` held its default of off. It passed
seven pairs, 56 business-file comparisons, both operator tables and the
diagnostic signatures. All seven raw checks passed, and the database
failure-and-recovery drain was identical. No `rekap-shadow*` file and no
`rekap_shadow` log entry appeared in the evidence folder.

The cluster turn used `127.0.0.1:55432`. Before any run I checked the
cluster name `taskbot_phase1`, PostgreSQL 18, the port and the data
directory. The previous worker had left a stale postmaster PID file without
a running server. The detached start therefore spent several minutes in
crash-recovery fsync before accepting connections. The harness created and
dropped 14 disposable `taskbot_quota_test_<hex>` databases. The 31
`taskbot` databases were identical by name and OID before and after the
turn, and the databases of unverified ownership were left alone. Fast
shutdown exited 0, `pg_ctl status` returned 3, `pg_isready` returned 2, and
no PID file or listener remained. The evidence is under
`%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/rekap-shadow-claude-5a4feb2-20261205-030957`,
with the console output in `golden-console.out`.

```powershell
New-Item -ItemType Directory -Force $evidence
& ./tests/harness/replay_external.ps1 -Mode golden -Output "$evidence/golden"
```

## F529 — VERIFIED — Read-only WebSocket handlers no longer hang

Agent C showed that calling `WebSocketRoute.close()` inside a
`route_web_socket` handler, on a socket that was never connected, blocks
the sync Playwright thread indefinitely. Both the session's read-only
branch and the reader's handler did this, and so did the capture tool.
None of the read-only handlers now calls `close()` or
`connect_to_server()`: `leave_unconnected` in `rekap_reader.py`,
`PlaywrightSession._route_shop_socket` and `Capture.on_websocket`. A
socket that is never connected never reaches the server. The proxy path
used during the sale is wrapped, so no handler error escapes or is
printed. Existing sockets are still closed from outside the handlers when
the read starts.

The dummy shop can now open a same-origin WebSocket on every page load
(`RekapLedger(websocket=True)`). The new `websocket` integration case runs
the account in a daemon thread with a 150-second deadline. It asserts that
the reader left at least one socket unconnected and that every handshake
reaching the shop happened before the first Rekap read.

| Revision | `websocket` case |
| --- | --- |
| `a0e84dc` (same test and fixture copied into a temporary worktree) | failed after 205 s: "account run exceeded its deadline" |
| `75d04fd` | passed in 9.4 s |

The capture change needed one existing test change. The owner approved it
on 2026-12-05 as [DEC-057](../plans/2026-11-23-decisions.md). In
`tests/unit/test_rekap_capture_boundaries.py::test_read_only_closes_login_sockets_and_blocks_new_ones`,
`late.close.assert_called_once_with()` became
`late.close.assert_not_called()`. The name and every other assertion are
unchanged. The new test
`test_read_only_websocket_handler_returns_without_close_or_connect` pins
the handler to make no call on a late socket.

## F530 — VERIFIED — A graceful stop skips the comparison

`ShadowRun.after_return` skips with reason `stopped_by_owner`, as Agent A
decided, and with `dashboard_unusable` as before. It makes no Rekap read
and no re-read, so the GUI's 180-second force-kill after a stop cannot land
inside the shadow. The `stopped_by_owner` integration case now asserts
`reasons == ["stopped_by_owner"]`, no attempts or days, and no request to
the Rekap ledger. `test_early_stops_skip_the_shadow_without_reading` checks
both stops, with `prepare_rekap_shadow` never called and the run outcome
equal to the outcome with the switch off.

## F531 — VERIFIED — No shadow failure can replace the run outcome

The runner enters the shadow only through `rekap_run.start`,
`ShadowRun.after_return`, `after_review`, `after_crash` and `skip`. All of
them run inside `contained()`. It re-raises `KeyboardInterrupt` and
`SystemExit` and records every other `BaseException` as `shadow_failed`,
including a failure while that record is written. This covers
`session_expired()`, whose cause-chain walk now has a cycle guard (N8). The
pre-click callback and `_record_rekap_pre_click` catch `BaseException` the
same way.

A first draft still escaped: the failure handler ran under
`suppress(Exception)`, so a `CancelledError` raised while writing went
through. `test_base_exception_while_writing_never_escapes` caught this.
The unit cases use `asyncio.CancelledError`, a `GreenletExit`-like
`BaseException` and `GeneratorExit`, and each run outcome equals the
outcome with the switch off.

## F532 — VERIFIED — Every review mutation is killed

Agent C's `mutate.py` ran on a clean worktree copy of `75d04fd`. Its
anchors were updated for the moved code (M1, M15), and ten mutations were
added for the fixes. Each mutation ran the hook, matching, route-shape and
capture-boundary unit tests and the transaction-processor contract tests,
plus the integration cases listed in the script.

| Mutation | Result | Killing test |
| --- | --- | --- |
| M1 no guard around the callback | killed | `test_failing_rekap_pre_click_never_changes_the_sale[RuntimeError]` |
| M2a callback set when off | killed | `test_switch_off_creates_no_shadow_and_no_callback` |
| M2b class default not `None` | killed | `test_rekap_pre_click_is_off_by_default` |
| M3 non-GET allowed | killed | `test_non_get_to_allowlisted_paths_is_aborted` (T1) |
| M4 mask alone | killed | `test_category_must_match_the_customer_type` |
| M5 detail `Z` as UTC | killed | `test_fraction_precision_and_wib_zone` |
| M6a one re-read fewer | killed | `test_row_visible_only_on_the_second_reread_is_measured` (T2) |
| M6b no re-read wait | killed | `test_only_missing_confirmed_sales_trigger_visibility_rereads` |
| M7 receipt epoch as WIB | killed | `test_detail_uses_receipt_epoch_and_fails_closed_on_pagination` |
| M8 no pre-click band | killed | `test_row_before_the_sale_click_is_ambiguous` |
| M9 no redirect reject | killed after `00ab373` | `test_redirected_request_to_allowlisted_path_is_aborted` |
| M10 no request cap | killed | `test_budget_caps_requests_and_time` |
| M11 no one-owner rule | killed | `test_one_row_cannot_confirm_overlapping_attempts` |
| M12 category ignored | killed | `test_category_must_match_the_customer_type` |
| M13 no `endCursor` check | killed | `test_detail_uses_receipt_epoch_and_fails_closed_on_pagination` |
| M14 no completeness count | killed | `test_stable_snapshot_enforces_report_and_summary_counts` |
| M15 shadow after `dashboard_unusable` | killed | `test_early_stops_skip_the_shadow_without_reading[dashboard_unusable]` |
| M16 window without skew | killed | `test_window_end_includes_the_skew` |
| M17 unmapped category accepted | killed | `test_unmapped_customer_type_is_ambiguous` |
| B1 reader closes in handler | killed | `test_websocket_handlers_never_close_or_connect_while_reading` |
| B1 session closes in handler | killed | `test_websocket_handlers_never_close_or_connect_while_reading` |
| B1 capture closes in handler | killed | `test_read_only_closes_login_sockets_and_blocks_new_ones` |
| B2 shadow after `stopped_by_owner` | killed | `test_early_stops_skip_the_shadow_without_reading[stopped_by_owner]` |
| B3 `contained` catches `Exception` only | killed | `test_base_exception_while_writing_never_escapes` |
| B3 pre-click catches `Exception` only | killed | `test_failing_rekap_pre_click_never_changes_the_sale[CancelledError]` |
| N4 arrival accepts any query | killed | `test_recap_arrival_needs_sale_recap_but_tabs_may_change_it_later` |
| N6 session reads the environment switch | killed | `test_session_ignores_the_environment_switch` |
| N8 no cycle guard | killed: the test looped until the script's 300-second limit | `test_cause_chain_walk_survives_a_cycle` |

New tests also cover both window edges with and without skew, the window
length limit, a run across midnight that reads both WIB days, and an
`https` shop origin whose data reads are allowed only from the API host
(N5). For N4, the capture now requires `mode=saleRecap` to arrive at the
recap stage and still accepts tab-driven query changes after arrival.

## F533 — VERIFIED — Re-run evidence after the review fixes

Ruff format, Ruff lint and mypy (361 source files) pass. The focused files
and the default suite ran with `PYTHON_DOTENV_DISABLED=1`, a scratch
`LOCALAPPDATA`, `PLAYWRIGHT_BROWSERS_PATH` set to the real browser folder,
and the test cluster stopped. The `forge` `e1ceb92` baseline is the run
from F527.

| Run | Result |
| --- | --- |
| Default suite, `forge` `e1ceb92` | 1,800 passed, 108 skipped |
| Default suite, `00ab373` | 1,906 passed, 108 skipped |
| `scripts/compare_junit.py` | 106 added, 0 vanished, 0 new failures, 0 changed status or message, identical skips |
| Rekap integration matrix | 10 passed, including `websocket` and the `stopped_by_owner` skip |

The switch-off golden master ran on `00ab373` under the same conditions as
F528. I checked the cluster name, PostgreSQL 18, the port and the data
directory first. The cluster had been stopped cleanly and was ready at the
first poll. Results:

- 7 pairs, 56 business-file comparisons, both operator tables and the
  diagnostic signatures passed.
- All seven raw checks passed, and the database failure-and-recovery drain
  was identical.
- No `rekap-shadow*` file and no `rekap_shadow` log entry appeared.
- The harness created and dropped 14 disposable databases. The 31
  `taskbot` databases were identical by name and OID before and after.
- Fast shutdown exited 0, `pg_ctl status` returned 3 and `pg_isready`
  returned 2. No PID file or listener remained.

The evidence is under
`%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/rekap-shadow-claude-00ab373-20261205-041334`.

## Reading `rekap-shadow.json`

- `reasons` lists run-level reason codes. Examples are `session_lost`,
  `run_crashed`, `dashboard_unusable`, `stopped_by_owner`, `no_session`,
  `diagnostics_or_guard_unavailable`, `time_budget_exhausted`,
  `request_budget_exhausted`, `unexpected_route`, `shadow_failed` and
  `shadow_artifact_write_failed`. A reason code never changes the run's
  status.
- `counts` holds the number of attempts per verdict (`match`,
  `no_match_yet`, `ambiguous`, `error`). The log line repeats only
  `counts` and `reasons`.
- `attempts` has one entry per confirmed sale or unconfirmed attempt in
  this run. Each entry has `masked_number`, `event_id` when one was open,
  `confirmed`, `verdict`, a single `reason` and `visible_after_seconds` when
  a re-read found the row.
- `days` has one entry per WIB date touched by the run. Each entry has
  `day`, `rekap_rows`, `matched`, `earlier_explained`, `unexplained` and
  `rereads`.

Treat a `no_match_yet` verdict as "not seen yet", never as "no sale".
Check an `ambiguous` verdict by hand in Rekap.
