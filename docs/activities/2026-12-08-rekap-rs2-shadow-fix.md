# Rekap shadow fixes after pilot 2 (RS2)

Branch `refido/rekap-rs2-shadow-fix`, based on local `forge` at `a1309ad`.
Agent D (Opus, high effort). Everything stays under `TASKBOT_REKAP_SHADOW`; no
new switch. Nothing here contacted the real shop.

Pilot 2 ([note](2026-12-08-rekap-shadow-pilot-2.md)) left two problems:

- F670: the Rekap comparison failed inside the `dashboard` step and recorded
  only `shadow_failed`;
- F671: five confirmed sales, all after a second puzzle attempt, never opened
  the receipt route, so `receipts.matches_confirmed` was false.

This branch:

- adds the diagnostics F670 needs;
- keeps a failed page GET from ending the comparison;
- counts confirmed sales without a receipt route by puzzle attempts;
- adds both pilot 2 situations to the fake shop.

**F670 stays PARTIAL.** The fake shop confirms the mechanism: a page GET whose
fetch fails stops the guard and ends the comparison. It refutes the trigger
the pilot note named: a GET cancelled by the goto does not make the fetch fail
(F673). What made a fetch fail on the real shop, if one did, is not verified.
The third pilot will show it through `failure_class` and the reader's failure
code.

## F673 · VERIFIED · A cancelled page GET alone does not stop the reader

The pilot note's likely cause was that the dashboard `goto` cancels a sale
page GET that is still in flight, and that the reader's `route.fetch` then
raises. This branch tested that on the fake shop with the locked Playwright
1.57 and Firefox.

**Probe.** The fake sale page polled a fixture path on two lanes, and the shop
answered each poll after 0.4 s. The probe wrapped `BrowserReader.route` and
`_send` to log each routed request and any exception. It was a scratch test,
not committed, and ran on the forge reader.

- Two sale-page GETs were routed after the reader installed its guard, while
  the dashboard `goto` started.
- Both fetches finished after the dashboard had loaded, and both
  `route.fulfill` calls returned without an error. The page that sent them was
  gone. Playwright's Firefox backend sends the fulfil with `sendMayFail`, so a
  cancelled request is dropped silently.
- No exception reached `route`, `failure` stayed unset, and the comparison
  returned `match`.

So Firefox's own cancellation of a GET in flight cannot, by itself, explain
pilot 2. Something must make the fetch itself fail, for example a dropped
connection, a timeout or a closed context.

## F674 · VERIFIED · A page GET whose fetch fails ends the comparison

**Fake shop.** `RekapLedger(busy_sale_page=True)` adds an out-of-stock customer
for operator_01, `STOCK_OUT` in `tests/harness/worker_shop.py`. This is the
pilot 2 order: a sale, then an out-of-stock customer, then the shadow.

- Its lookup redirects to `/merchant/app/sale`. That page shows the
  out-of-stock text and runs `rekap-sale.js`.
- The script polls `/general/fixture/v1/sale-status` on four lanes, 5 ms
  apart.
- The shop cuts every poll off: it closes the connection without an answer.
- So page GETs are always in flight when the reader's dashboard `goto` starts,
  and every one the reader lets through has a fetch that fails, with
  `Route.fetch: socket hang up`.

TaskBot records `skipped_out_of_stock` and stops the customer loop. The shadow
starts on that page.

**On `forge`** (the probe, run three times, and the committed test):

- Each time, sale-page fetches raised `playwright._impl._errors.Error`
  (`Route.fetch: socket hang up`).
- `route` set `failure = "guarded_request_failed"`. Every later request was
  aborted, including the dashboard's scripts and its reads.
- The artifact had verdict `error`, reasons
  `["guarded_request_failed", "not_checked"]`, `failed_step` `report_tile` and
  `ui_reads_refused` 0.

On the fake, the reader's own dashboard document was routed before the first
failure came back, so `goto` succeeded and the comparison stopped one step
later. Pilot 2 stopped inside `goto` with only `shadow_failed`. That is what
happens when the failure is set before the dashboard document is routed: the
document is aborted and `goto` raises a Playwright error, which `_run`
recorded only as `shadow_failed`.

`test_dashboard_navigation_after_a_failed_ui_get_is_still_sent` builds that
order with fakes. On `forge` the dashboard document is aborted.

**Fix.** In `BrowserReader._send`, a UI read (`ui=True`, a page GET let
through) whose `route.fetch` or `route.fulfill` raises a Playwright `Error`:

- is aborted alone (`_ui_read_failed`);
- is counted in `ui_reads_failed`;
- leaves `failure` unset.

The 401/403 delivery path uses the same rule, so a refused read whose delivery
fails is counted in both counts.

What does not change:

- **Navigations.** A navigation, including the reader's own dashboard
  document, still stops the reader when its fetch fails. `route` sets
  `guarded_request_failed` and now also records the exception class.
- **Rekap data reads.** A Rekap data read still fails closed: `_pump` aborts
  it and the error ends the comparison.
- **Budget.** An exhausted budget (`RekapError` from `budget.milliseconds()`)
  on a UI read still sets `guarded_request_failed`. Only a Playwright error
  from the fetch or the fulfil is a page-read failure.
- **RS1 guards.** Every RS1 guard is untouched: non-GET, method-override
  headers, redirects, other frames, other hosts, the 3xx and 429 rule, and the
  F659 401/403 rule. `test_rs1_status_rules_still_stop_on_a_ui_get` and the
  RS1 tests cover them.

## F675 · VERIFIED · A failed comparison records the reader's code and a safe class

`ShadowRun._run` now records two more things when the comparison fails:

- **Reader failure code.** `BrowserReader.failure` is added as a run reason
  when it is one of `READER_FAILURES`:
  - `guarded_request_failed`;
  - `unexpected_route`;
  - `redirect_blocked`;
  - `session_lost`;
  - `shop_throttled`.

  All five were already in `REASON_CODES`. Any other value is ignored, so
  page text can never become a reason. `src/shared/rekap_shadow_summary.py` is
  unchanged.
- **`failure_class`.** A run-level class name from the fixed `FailureClass`
  allowlist:

  | Value | Exception |
  | --- | --- |
  | `TargetClosedError` | Playwright's page, context or browser closed |
  | `TimeoutError` | Playwright's timeout |
  | `Error` | any other Playwright error |
  | `other` | anything else, including Python's own `TimeoutError` |

  It is taken from the first exception that stopped the guard in `route`
  (`BrowserReader.failure_class`), which caused what followed. Without one, it
  is taken from the non-`RekapError` exception that ended the comparison. A
  `RekapError` keeps recording only its code, and its class is `null`. The
  message, URLs and page text are never written.

Both fields and `ui_reads_failed` are written to `rekap-shadow.json` and to the
`account.rekap_shadow` log event.

For pilot 2, these fields would have told the causes apart:

| Cause | Reasons added | `failure_class` |
| --- | --- | --- |
| A page GET's fetch failed before the goto | none (now `ui_reads_failed` > 0, and the comparison goes on) | `null` |
| The dashboard document's fetch failed | `guarded_request_failed` | the fetch's class |
| The page navigated itself to a refused URL during the goto | `unexpected_route` | `Error` |
| The dashboard answered 3xx, 401/403 or 429 | `redirect_blocked`, `session_lost` or `shop_throttled` | `Error` |
| The goto failed for another reason | none | the goto's class |

## F676 · VERIFIED · Confirmed sales without a receipt route are counted by puzzle attempts

**Fake shop.** `RekapLedger(receipt_route="none")` redirects the sale to
`/merchant/app/sale`. That page shows **KEMBALI KE HALAMAN UTAMA**, and the
receipt route is never opened. The `run_pilot` fixture gains an optional
`puzzle_attempts` argument, with a default of 1, for the stubbed puzzle.

**On `forge`:**

- The sale is confirmed and matches Rekap.
- `receipts` is `{"by_attempt": {"1": 0}, "matches_confirmed": false}`.

That is the pilot 2 result for the five retry sales.

**Fix.** `ShadowRun._count_attempt` records the puzzle attempts of each
confirmed sale by attempt position. It reads them from the reporter row's
`puzzle_attempts`, which the sale path already writes. `_finish_pilot` then
counts the confirmed positions that saw no receipt navigation of either kind:

```json
"receipts_missing": {
  "by_puzzle_attempts": {"1": 0, "2": 1, "3+": 0, "unknown": 0},
  "missing_only_after_retry": true
}
```

- `"unknown"` holds a row whose attempt count is not a positive integer.
- `missing_only_after_retry` is true when no confirmed sale without a receipt
  route had one attempt or an unknown count. With no gaps, it is true.
- Like `matches_confirmed`, it is `null` when the observation is incomplete.
- `receipts.matches_confirmed` keeps its definition. The pilot 2 run would
  read `false` there and `true` here.

**Where the counts are written.** The task asked for the counts inside
`pilot_evidence.receipts`. Four existing integration assertions compare that
object exactly:

- `test_pilot_stock_distinguishes_unconfirmed_sale_outcomes`;
- `test_pilot_counts_pre_submit_skip_at_separate_attempt_position`;
- `test_detail_receipt_route_is_still_counted_by_kind`;
- `test_sale_receipt_route_is_counted_by_kind`.

As with RS1's `receipt_kinds`, the counts are a sibling,
`pilot_evidence.receipts_missing`, so no existing test changes. Folding it
into `receipts` needs the owner-approved mapping listed under Registration
request.

The sale path and `sales_check_page.py` are unchanged (DEC-067).

## F677 · UNVERIFIED · Other causes of the pilot 2 failure remain possible

Pilot 2 is consistent with more than the fetch failure in F674. These paths
also make the dashboard `goto` raise with only `shadow_failed` on `forge`:

- After the out-of-stock pop-up closes, the shop's page starts its own
  document navigation during the goto. A refused URL sets `unexpected_route`,
  and an interrupted goto raises a Playwright `Error`.
- The dashboard document answers 3xx, 401/403 or 429.
- The goto fails for a reason outside the guard.

None was reproduced, and nothing here changes them. The third pilot will tell
them apart through F675's fields; see its table.

## Red and green runs

Settings for every run:

- `PYTHON_DOTENV_DISABLED=1`;
- `PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`;
- a scratch `LOCALAPPDATA` and a scratch `--basetemp`;
- `-p no:cacheprovider`.

**Red.**

- At `69d4040` the tests and harness were new and `src` equalled `forge`:
  - `tests/unit/test_rekap_rs2_shadow_fix.py`: 51 failed;
  - the three new integration cases: 3 failed. The F670 case failed with
    `assert 'error' == 'match'`; the F671 cases failed with
    `KeyError: 'receipts_missing'`.
- The final test versions (`fd8c1a7`) were run again on a tracked-file copy of
  this branch with the two `src` files restored from `a1309ad`: 51 unit cases
  and 3 integration cases failed, and none passed.

**Green.**

- `tests/unit/test_rekap_rs2_shadow_fix.py`: 51 passed.
- `tests/unit -k rekap`: 429 passed.
- `tests/integration/test_rekap_shadow.py`: 29 passed in 6 min 30 s. That is
  the 26 RS1 cases unchanged plus the 3 new ones.
- The F670 integration case passed five times in a row, with
  `ui_reads_failed` 4 or 5 and reasons `["confirmed_matched"]`.

| Case | Verdict | Reasons | `failure_class` | `ui_reads_failed` | `receipts_missing` |
| --- | --- | --- | --- | --- | --- |
| Out-of-stock sale page (F670) | match | `confirmed_matched` | `null` | 5 | none missing |
| Retry sale, no receipt (F671) | match | `confirmed_matched` | `null` | 0 | `{"2": 1}`, `true` |
| First-attempt sale, no receipt | match | `confirmed_matched` | `null` | 0 | `{"1": 1}`, `false` |

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
$env:PLAYWRIGHT_BROWSERS_PATH = 'C:\Users\user\AppData\Local\ms-playwright'
$env:LOCALAPPDATA = '<scratch>\la'
uv run --locked python -m pytest -p no:cacheprovider --basetemp <scratch>\bt_unit -q tests/unit/test_rekap_rs2_shadow_fix.py
uv run --locked python -m pytest -p no:cacheprovider --basetemp <scratch>\bt_int -q tests/integration/test_rekap_shadow.py
```

## Mutations

`<scratch>/rs2/mutate.py` applied one mutation at a time, ran the named tests
with `pytest -q -x`, and restored the file. `git status` was clean after every
batch. All 23 mutations were killed.

| ID | Mutation | Killed by |
| --- | --- | --- |
| R1 | a failed page GET sets `failure` again (re-raise for UI reads) | `test_failed_ui_get_fetch_ends_only_that_request[Error]` |
| R1i | the same, integration | `test_failed_sale_page_reads_do_not_end_the_comparison` |
| R2 | drop the `failure_class` recording in `_run` | `test_comparison_exception_class_is_recorded_without_its_message[error0-Error]` |
| R2b | do not take the guard's class | `test_pilot_2_failure_records_reader_code_and_class` |
| R2c | `failure_class` left out of the log | `test_pilot_2_failure_records_reader_code_and_class` |
| R2d | `failure_class` left out of the artifact | `test_pilot_2_failure_records_reader_code_and_class` |
| R2e | the guard records no class | `test_failed_navigation_fetch_still_fails_closed_and_records_its_class[Error]` |
| R3 | count the receipt-less retry sale as a receipt | `test_missing_receipts_after_puzzle_retries_are_counted_by_attempts` |
| R3i | the same, integration | `test_sale_without_receipt_route_is_counted_by_puzzle_attempts[2-True]` |
| M4 | the reader's failure code is not a run reason | `test_pilot_2_failure_records_reader_code_and_class` |
| M5 | any reader failure text becomes a reason | `test_unknown_reader_failure_text_is_not_written` |
| M6 | `Error` checked before its subclasses | `test_failed_navigation_fetch_still_fails_closed_and_records_its_class[TimeoutError]` |
| M7 | `other` replaced by the class name | `test_failure_class_is_a_fixed_allowlist[error3-other]` |
| M8 | a failed fulfil on a UI read is not caught | `test_failed_ui_get_fulfill_ends_only_that_request` |
| M9 | a failed navigation fetch is treated as a UI read | `test_failed_navigation_fetch_still_fails_closed_and_records_its_class[Error]` |
| M10 | failed UI reads not counted | `test_failed_ui_get_fetch_ends_only_that_request[Error]` |
| M11 | `ui_reads_failed` left out of the artifact | `test_failed_ui_reads_reach_the_artifact_and_the_log` |
| M12 | `unknown` ignored by `missing_only_after_retry` | `test_unreadable_puzzle_attempts_count_as_unknown[None]` |
| M13 | 3 or more attempts counted as 2 | `test_missing_receipts_after_puzzle_retries_are_counted_by_attempts` |
| M14 | `isinstance` instead of an exact `int` check (`True` counts) | `test_unreadable_puzzle_attempts_count_as_unknown[True]` |
| M15 | unconfirmed sales counted as missing a receipt | `test_only_confirmed_sales_are_counted_as_missing_a_receipt` |
| M16 | every confirmed sale counted as missing a receipt | `test_missing_receipts_after_puzzle_retries_are_counted_by_attempts` |
| M17 | `missing_only_after_retry` given on an incomplete observation | `test_incomplete_observation_gives_no_receipt_gap_verdict` |

M5 first survived because its test passed on `forge` as well. `fd8c1a7` made
the test also require `failure_class`, so it fails on `forge`, and M5 is
killed.

## Verification

```powershell
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked mypy --strict --follow-imports=silent src/business_workflow/operator_run/rekap_run.py src/business_workflow/operator_run/rekap_reader.py
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-08-rekap-rs2-shadow-fix.md docs/plans/2026-11-23-findings.md
```

Results are in the Progress section.

**Switch off.** Every changed line in `rekap_reader.py` and `rekap_run.py` runs
only inside `ShadowRun` and `BrowserReader`. `AccountRunner` creates them only
with the switch on. The harness changes run only with a `RekapLedger` that
sets `busy_sale_page` or `receipt_route="none"`. `worker_runner.py`, which the
external golden master uses, builds `WorkerShop(port)` without a ledger. These
switch-off cases still pass:

- `switch_off` in `test_shadow_uses_same_session_without_changing_outcome`;
- `test_pilot_registers_no_observers_with_switch_off`;
- the switch-off comparisons in `test_rekap_shadow_hook.py`.

The external replay (`tests/harness/replay_external.ps1 -Mode golden`) needs
the PostgreSQL test cluster, which this task was not granted, so it did not
run.

## Contract

**New artifact fields** (`rekap-shadow.json`, top level):

| Field | Type | Meaning |
| --- | --- | --- |
| `failure_class` | `"TimeoutError" \| "TargetClosedError" \| "Error" \| "other" \| null` | the class of the exception that ended the comparison; `null` when none did or a `RekapError` did |
| `ui_reads_failed` | non-negative integer | page GETs let through whose fetch or delivery failed; each was ended alone |
| `ui_reads_failed_by_class` | object with keys `"TimeoutError"`, `"TargetClosedError"`, `"Error"` and `"other"`, each a non-negative integer | the same reads by exception class (F678) |
| `guard_failure_request` | `"navigation" \| "ui_read" \| "rekap_read" \| "other" \| null` | the kind of request that set the reader's failure code; `null` when no code was set (F678) |
| `step_failure_class` | the `failure_class` values or `null` | the class of the exception that ended the reader step, such as the dashboard `goto`; `null` when none did or a `RekapError` did (F678) |

`failure_class` prefers the guard's own exception class, because that failure
caused what followed. `step_failure_class` keeps the step's class apart, so a
goto that timed out is still visible when the guard failed first.

The run `reasons` may now also hold the reader's own failure code. That is one
of `READER_FAILURES`, all already in `REASON_CODES`.

**New pilot evidence** (`pilot_evidence.receipts_missing`):

| Field | Type | Meaning |
| --- | --- | --- |
| `by_puzzle_attempts` | object with keys `"1"`, `"2"`, `"3+"` and `"unknown"`, each a non-negative integer | confirmed sales whose attempt position had no receipt navigation, by puzzle attempts |
| `missing_only_after_retry` | boolean or `null` | true when every such sale had 2 or more attempts; `null` on an incomplete observation |

**Read `missing_only_after_retry` with the counts.** It is also `true` when
nothing is missing, because then no gap had fewer than 2 attempts. `true`
alone does not mean that retry gaps happened. P5 and P2 must read it together
with `by_puzzle_attempts`: retry gaps happened only when the `"2"` or `"3+"`
count is above zero (review RRS2 N2).

The `account.rekap_shadow` log event gains:

- `failure_class`;
- `step_failure_class`;
- `guard_failure_request`;
- `ui_reads_failed`;
- `ui_reads_failed_by_class`;
- `pilot.receipts_missing`, the `by_puzzle_attempts` counts;
- `pilot.receipt_missing_only_after_retry`.

**Reader interface:**

```python
FailureClass = Literal["TimeoutError", "TargetClosedError", "Error", "other"]
FAILURE_CLASS_NAMES: tuple[FailureClass, ...]
FAILURE_CLASSES: frozenset[str]
GuardRequest = Literal["navigation", "ui_read", "rekap_read", "other"]
GUARD_REQUESTS: frozenset[str]
READER_FAILURES: frozenset[str]
def failure_class(error: BaseException) -> FailureClass
BrowserReader.ui_reads_failed: int
BrowserReader.ui_reads_failed_by_class: dict[FailureClass, int]
BrowserReader.failure_class: FailureClass | None
BrowserReader.guard_failure_request: GuardRequest | None
```

Phase 2 readers that reuse `BrowserReader` (P3 reconcile-only, P4 day total)
get the same rule: a page GET that fails ends only itself.

**Rule for P2 (receipt recording), to apply at integration.** A missing
receipt route is no evidence against a confirmed sale (F671):

- A sale that the **KEMBALI KE HALAMAN UTAMA** button confirmed stays
  confirmed when no receipt route was seen for its attempt, whatever its
  puzzle attempts. The stock confirmed all five such sales in pilot 2 (F672).
- P2 records "no receipt evidence" for it. It never records a failed sale, a
  lower confidence that blocks settlement, or a retry.
- A receipt route, when seen, stays sale evidence for reconciliation and
  settlement (DEC-067). Only its presence adds evidence; its absence takes
  none away.

## Registration request

- **Summary projection (P5).** If the run summary, the API and the GUI should
  show the new fields:
  - `failure_class`: project `artifact["failure_class"]` only when it is in
    `rekap_reader.FAILURE_CLASSES`, for example as
    `failure_class: str | None` in `RekapShadowSummary`;
  - `ui_reads_failed`: a non-negative integer, projected as a count with the
    same `_count` bound as the other counts;
  - `pilot_evidence.receipts_missing`: the four `by_puzzle_attempts` counts
    and `missing_only_after_retry` (boolean or null), read together (see
    Contract);
  - `step_failure_class` and `guard_failure_request`: only values in
    `FAILURE_CLASSES` and `GUARD_REQUESTS`;
  - `ui_reads_failed_by_class`: the four allowlisted keys, each a bounded
    count.

  These need `src/shared/rekap_shadow_summary.py`, the API model and the GUI
  projection, which P5 owns. This branch does not edit them. No reason code
  was added, so `REASON_CODES` is unchanged.
- **Receipt gaps location.** `receipts_missing` is a sibling of `receipts`,
  like `receipt_kinds`. Folding both into `receipts`, as `by_kind` and
  `missing`, needs an owner-approved mapping for the four exact assertions
  listed under F676:
  - before: `{"by_attempt": {...}, "matches_confirmed": ...}`;
  - after: the same object plus the folded keys.
- **Strict modules.** No new `src` module. `rekap_reader.py` and
  `rekap_run.py` pass scoped `mypy --strict` and can join the strict list
  whenever the coordinator edits `pyproject.toml`.

## Limitations

- **F670 cause.** Only the mechanism is verified (F674). The trigger in pilot
  2 is not; see F673 and F677.
- **Fake sale reads.** The sale-page poll path is a fixture stand-in. The
  pilot evidence does not name the real sale page's reads.
- **Cut-off reads.** The fake cuts its poll off at the server, because a
  browser-side cancellation does not make the fetch fail (F673). A real fetch
  could also fail by timeout. That takes up to the request timeout, at most
  8 s, and is covered at unit level by the `TimeoutError` cases.
- **Puzzle attempts.** They come from the reporter row. A confirmed sale whose
  row has no positive integer count is `unknown`, which keeps
  `missing_only_after_retry` false.
- **Q22.** Nothing here depends on Operator API Q22.

## Review RRS2 fixes

Review RRS2 (Agent C) approved `3af163a` with nits. Its golden-master replay
at `3af163a` was byte-identical to `forge` with every switch off. The fixes
are in `9224d59` (tests, red), `1a6396b` (fix), `c958353` (one more case for
mutation G13) and `51b762c` (an unused type ignore).

## F678 · VERIFIED · Pilot 3 can name the request and the class behind a failure

Review RRS2 S2 found that pilot 3 might still not show the cause of F670:

- `ui_reads_failed` alone does not say why the page reads failed;
- `failure_class` hides the goto's own class when the guard failed first;
- `guarded_request_failed` does not say which request set it.

The reader and the run now record three more fields, all from fixed
allowlists (see Contract):

- `ui_reads_failed_by_class`: the failed page reads by exception class, so a
  timeout (a long poll or stream) is told apart from a dropped connection;
- `guard_failure_request`: `navigation`, `ui_read`, `rekap_read` or `other`.
  It is set wherever the reader sets its failure code:
  - `route` classifies the request with the guard's own rules (a navigation;
    else, for a GET only, a qualified Rekap read, then a UI read; else
    `other`);
  - `_send` names its own request for 3xx, 401/403 and 429;
  - an unexpected document is a `navigation`.
- `step_failure_class`: the class of the exception that ended the step,
  recorded apart from `failure_class`.

The run copies only allowlisted values: an unknown request kind becomes
`null`, and an unknown or non-integer class count is left at 0.
`test_values_outside_the_allowlists_are_not_written` checks this.

A Rekap data read whose fetch raises still ends the comparison through the
exception, not through the reader's failure code. So its class appears in
`step_failure_class`, and `guard_failure_request` stays `null`.

**N1.** Playwright does not export `TargetClosedError` publicly.
`failure_class` now matches it by class name, only inside Playwright's own
`Error`, and the reader no longer imports `playwright._impl`. A class with that
name outside `Error` is `other`. The unit tests still build the real class
from Playwright's private module, to prove that the match works on the locked
version.

**N2.** The Contract section now says how to read `missing_only_after_retry`.

N3 (`unknown` may mean "no puzzle shown") and the `receipts_missing` placement
are left as they are, as instructed.

## F679 · VERIFIED · A navigation whose delivery fails still stops the reader

Review RRS2 S1: the reviewer's mutation M1c, which handles a navigation's
failed fulfil as a UI read, survived `tests/unit -k rekap`. The behavior was
right, but untested.

`test_failed_navigation_fulfill_still_fails_closed` now covers it. It checks
that a navigation whose `route.fulfill` raises:

- sets `guarded_request_failed`, with class `Error` and request `navigation`;
- does not raise `ui_reads_failed`.

**Red at `9224d59`.** `tests/unit/test_rekap_rs2_shadow_fix.py`: 23 failed and
51 passed. The 23 are the new cases; the 51 RS2 cases still passed. The two
non-GET cases added in `c958353` would also fail there, because
`guard_failure_request` did not exist.

**Green.**

- `tests/unit/test_rekap_rs2_shadow_fix.py`: 76 passed.
- `tests/unit -k rekap`: 454 passed.
- `tests/integration/test_rekap_shadow.py`: 29 passed in 5 min 59 s at
  `1a6396b`. Only the unit test file changed after that.

**Mutations.** `<scratch>/rs2/mutate2.py` used the same method as before. All
14 were killed. G13 survived its first run, and `c958353` added the two
non-GET cases that kill it.

| ID | Mutation | Killed by |
| --- | --- | --- |
| S1 | the reviewer's M1c: a navigation's failed fulfil handled as a UI read | `test_failed_navigation_fulfill_still_fails_closed` |
| G1 | `route` records no request kind | `test_failed_navigation_fulfill_still_fails_closed` |
| G2 | `_send` always names a navigation | `test_guard_failure_request_names_the_request_kind[ui_redirect-...]` |
| G3 | failed UI reads not counted by class | `test_failed_ui_reads_are_counted_by_class` |
| G4 | no `step_failure_class` | `test_step_failure_class_is_kept_apart_from_the_guard_class` |
| G5 | `step_failure_class` left out of the log | `test_step_failure_class_is_kept_apart_from_the_guard_class` |
| G6 | any request kind copied | `test_values_outside_the_allowlists_are_not_written` |
| G7 | any class count copied | `test_values_outside_the_allowlists_are_not_written` |
| G8 | the class-name match outside Playwright's `Error` | `test_failure_class_is_a_fixed_allowlist[error3-other]` |
| G9 | an unexpected document names no request | `test_guard_failure_request_names_the_request_kind[navigation_refused-...]` |
| G10 | a Rekap read classed as a UI read | `test_guard_failure_request_names_the_request_kind[rekap_queue_full-...]` |
| G11 | the guard's class copied into `step_failure_class` | `test_step_failure_class_is_kept_apart_from_the_guard_class` |
| G12 | `guard_failure_request` left out of the artifact | `test_step_failure_class_is_kept_apart_from_the_guard_class` |
| G13 | a non-GET classed by its path | `test_guard_failure_request_names_the_request_kind[post_abort_fails-...]` |

The full default suite was not rerun for these fixes. They change only the two
shadow modules and their unit tests, and the focused runs above cover them.

## Full suite compared with forge

The two runs used the worktree's `.venv` Python, one after the other. Each had
its own scratch `LOCALAPPDATA` and base directory, and `-p no:cacheprovider`.

- The baseline ran on a tracked-file archive of `forge` at `a1309ad`.
- The candidate ran on this branch at `1023b35`.
- `TASKBOT_REKAP_SHADOW`, `PILOT_DB_PASSWORD` and `TASKBOT_QUOTA_TEST_DB` were
  unset, so the PostgreSQL cases skipped.

```bash
git archive --format=tar a1309ad | tar -xf - -C <scratch>/forge
(cd <scratch>/forge && LOCALAPPDATA=<scratch>/la-forge <worktree>/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp <scratch>/bt_forge --junitxml <scratch>/forge.xml)
LOCALAPPDATA=<scratch>/la-cand .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp <scratch>/bt_cand --junitxml <scratch>/cand.xml
uv run --locked python -m scripts.compare_junit <scratch>/forge.xml <scratch>/cand.xml
```

| Run | Passed | Skipped | Failed | Time |
| --- | --- | --- | --- | --- |
| `forge` `a1309ad` | 2,751 | 116 | 0 | 17 min 18 s |
| branch `1023b35` | 2,805 | 116 | 0 | 18 min 29 s |

`compare_junit` reported:

- 0 new failures, 0 vanished IDs, 0 new skips, 0 changed statuses and 0
  changed failure messages;
- 54 added IDs: the 51 cases in `tests/unit/test_rekap_rs2_shadow_fix.py` and
  the 3 new integration cases.

No load-sensitive failure appeared, so nothing was rerun.

## Progress

- [x] Read the pilot 1 and 2 notes, the RS1 note, the reader, the observer,
  the harness and the shadow tests.
- [x] Probe on the fake shop: a cancelled GET alone does not raise (F673); a
  failed fetch ends the comparison (F674).
- [x] Harness and new tests, red against `forge` source (`69d4040`).
- [x] Fix (`2b1cbfd`) and test tightening (`fd8c1a7`); unit, rekap unit and
  integration runs green.
- [x] Mutations R1–R3, R1i, R3i, R2b–R2e and M4–M17 killed.
- [x] Ruff format and lint, `mypy .` (404 files) and scoped strict mypy on both
  modules passed at `2b1cbfd`.
- [x] Full default suite at `1023b35` against `forge` `a1309ad`: 2,805
  passed and 116 skipped, with 0 new failures and 54 added IDs.
- [x] Markdown lint of this note and the findings index: 0 issues.
- Not run by me: the external golden-master replay (PostgreSQL cluster not
  granted). Review RRS2 ran it at `3af163a`: byte-identical to `forge`.
- [x] Review RRS2 S1, S2, N1 and N2: `9224d59` (red, 23 failed), `1a6396b`,
  `c958353` and `51b762c`. Mutations S1 and G1–G13 killed. F678 and F679
  added.
- [x] Focused runs after the review fixes: the RS2 unit file 76 passed,
  `tests/unit -k rekap` 454 passed, `test_rekap_shadow.py` 29 passed. Ruff
  format and lint, `mypy .` (404 files), scoped strict mypy and Markdown lint
  passed. The full suite was not rerun.
- Open for the coordinator:
  - the sibling location of `receipts_missing`;
  - the P2 rule under Contract;
  - the P5 projection under Registration request;
  - F677 for the third pilot.
