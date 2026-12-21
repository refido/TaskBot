# Rekap shadow RS3: why the reader's dashboard goto fails (DEC-074)

Branch `refido/rekap-shadow-rs3`, based on local `forge` at `4974a62`. Agent D
(Opus, high effort). Everything stays under `TASKBOT_REKAP_SHADOW`; no new
switch. Nothing here contacted the real shop. The fake shop, a loopback
probe and synthetic records were the only targets.

Pilot 3 ([note](2026-12-09-rekap-shadow-pilot-3.md), F693) narrowed the
failure: the dashboard `goto` raised a plain Playwright `Error`, and no guard
branch that records a failure ran. DEC-074 approved RS3: record which silent
abort branch fired and an allow-listed category of the goto error, never the
message.

This branch:

- counts every silent abort of the request guard by branch and request kind,
  and names how the first main-frame navigation the guard stopped was stopped
  (F711);
- records an allow-listed category of the goto error, and whether Playwright
  marked it as a cancelled pending document (F712);
- records the status class of the reader goto's dashboard document, whether it
  redirected, and which allowed documents were sent while the goto ran;
- waits up to 500 ms after a failed goto, so a navigation that interrupted it
  reaches the guard and is counted, and aborts every request routed in that
  wait, so nothing reaches the shop from it (F715, review RRS3);
- writes all of it to `rekap-shadow.json` and the `account.rekap_shadow` log
  event from allow-lists, and prints it in
  `scripts/rekap_shadow_evidence.py`;
- reproduces both leads on the fake shop (F713, F714).

**Result.** Lead (a), a redirected dashboard document, cannot be pilot 3: the
guard records it as `redirect_blocked` with `guard_failure_request:
navigation`, which pilot 3 did not show (F713). Lead (b), a navigation the page
starts while the goto runs, gives pilot 3's fields exactly on the `forge`
reader (F714). It is the remaining candidate, not a verified cause: pilot 4's
new fields decide it (see the checklist).

## Probe: Firefox goto errors under the guard

A scratch script (not committed) started a loopback HTTP server, installed
`BrowserReader.route` on a Firefox context (locked Playwright 1.57.0), and
called the reader's dashboard `goto` from a start page. The start page or the
dashboard answer varied per case. Only the first line of each error is
summarized here; it held no customer value.

| Case | Goto error, first line | `failure` | `guard_failure_request` | Requests the guard saw |
| --- | --- | --- | --- | --- |
| plain dashboard | none | none | none | the dashboard GET |
| dashboard answers 302 to the report page | `NS_ERROR_FAILURE` | `redirect_blocked` | `navigation` | the dashboard GET |
| dashboard answers 302 elsewhere | `NS_ERROR_FAILURE` | `redirect_blocked` | `navigation` | the dashboard GET |
| dashboard answers 304 | none | none | none | the dashboard GET |
| start page navigates to the report page while it unloads | `NS_BINDING_ABORTED` | none | none | the report GET only |
| start page navigates to an unlisted path | `NS_BINDING_ABORTED; maybe frame was detached?` | `unexpected_route` | `navigation` | dashboard GET, then the unlisted GET |
| start page submits a POST form to the dashboard path | `NS_BINDING_ABORTED; maybe frame was detached?` | none | none | dashboard GET, then the POST |
| dashboard script calls `location.replace` to the report page | none | none | none | dashboard GET, then the report GET |

Firefox never produced Chromium's `net::ERR_*` codes or Playwright's
"interrupted by another navigation" text in these cases. Playwright adds
`; maybe frame was detached?` when the browser cancels the frame's pending
document request (`frames.js` `requestFailed`).

## F711 · VERIFIED · The guard's silent aborts are counted by branch and kind

`BrowserReader._route` now tests its silent branches one by one, in the order
the old combined condition tested them, and counts each abort before it
aborts. The abort itself is unchanged.

| Branch | When the guard aborts silently |
| --- | --- |
| `blocked` | after `finish` |
| `after_failure` | `failure` is already set |
| `non_get` | the method is not GET |
| `method_override` | a GET carries a method-override header |
| `redirected` | the request has `redirected_from` |
| `subframe` | the request comes from another frame |
| `not_allowed` | a non-navigation request that is neither a queued Rekap read nor a UI read |

The request kind uses the guard's own `_request_kind` rules (`navigation`,
`ui_read`, `rekap_read`, `other`). No URL is kept.

`first_navigation_stop` names how the first **main-frame** navigation the guard
did not let through was stopped: a silent branch, or the failure code it set
(`guarded_request_failed`, `unexpected_route`, `redirect_blocked`,
`session_lost`, `shop_throttled`). A child frame's navigation cannot stop the
reader's goto, so it is counted under `subframe` but never named here.

The counts are copied after `finish`, so requests blocked while the reader
closes are counted too.

## F712 · VERIFIED · The goto error is named by fixed patterns, never by its message

`goto_error_category` reads only a Playwright `Error`, and only the first line
of its message; the call log below it holds URLs. `TimeoutError` gives
`timeout` and `TargetClosedError` gives `target_closed`, by class. Otherwise
Playwright's `X.goto:` prefix (`Page.goto:`, `Frame.goto:`) is dropped and
the first pattern that matches **at the start** of the rest wins:

| Pattern | Category |
| --- | --- |
| `Navigation to "…" is interrupted by another navigation to "` | `interrupted_by_navigation` |
| `net::ERR_ABORTED` | `net_aborted` |
| `net::ERR_FAILED` | `net_failed` |
| `net::ERR_BLOCKED_BY_CLIENT` | `net_blocked_by_client` |
| any other `net::ERR_*` | `net_other` |
| `NS_BINDING_ABORTED` | `ns_binding_aborted` |
| `NS_ERROR_FAILURE` | `ns_error_failure` |
| `NS_ERROR_ABORT` | `ns_error_abort` |
| any other `NS_ERROR_*` or `NS_BINDING_*` | `ns_other` |
| `Frame was detached`, `frame has been detached` or `Navigating frame was detached` | `frame_detached` |
| `Target … closed` | `target_closed` |
| nothing | `other` |

Playwright puts the browser's code first (`NS_BINDING_ABORTED`,
`net::ERR_ABORTED at <url>`), and the rest of the line can hold URLs, so a code
counts only at the start (review RRS3). `Page.goto: odd at
https://x.invalid/NS_BINDING_ABORTED` is `other`, and
`Page.goto: net::ERR_ABORTED at https://x.invalid/NS_ERROR_FAILURE` is
`net_aborted`. A code matches as a whole word, so `net::ERR_FAILED_X` is
`net_other`. TaskBot drives Firefox, which names its errors `NS_*`; the
`net::ERR_*` categories cover Chromium.

`goto_error_detach_hint` is true when Playwright's `; maybe frame was
detached?` follows the code directly at the start of the line (frames.js
`requestFailed` appends it to the browser's error text), so a URL ending in
that text does not set it. The category and hint come from the first goto that
failed, and later ones never replace them.

## F713 · VERIFIED · A redirected dashboard document is recorded, so it is not pilot 3's failure

Lead (a) said the dashboard document might answer a redirect that is fetched
with `max_redirects=0`, fulfilled as the redirect, and whose follow-up request
is aborted silently. Under the current guard that path does not exist:

- `_send` aborts every 3xx except a 304 to a navigation, and sets
  `redirect_blocked` and `guard_failure_request: navigation` first. So the
  browser never follows the redirect, and no follow-up request exists.
- A 304 is fulfilled, and in the probe the goto succeeded.
- Pilot 3 had no `guard_failure_request` and no reader failure code in its
  reasons, so its dashboard document did not answer 3xx.

**Fake shop.** `RekapLedger(dashboard_goto="redirect")` answers the dashboard
document with 302 to the report page. On this branch
`test_redirected_dashboard_document_is_named` shows:

- `failed_step: dashboard`, `step_failure_class: Error`, reasons include
  `redirect_blocked`, `guard_failure_request: navigation`;
- `first_navigation_stop: redirect_blocked`;
- `dashboard_status_class: 3xx`, `dashboard_redirect: true`;
- `goto_error_category: ns_error_failure`;
- `goto_navigations: {"dashboard": 1, "report": 0, "detail": 0}`.

The sale is unchanged: `completed`, one submit. Lead (a) as stated is
**CONTRADICTED** for pilot 3.

## F714 · PARTIAL · A navigation the page starts during the goto gives pilot 3's fields exactly

**Fake shop.** With `RekapLedger(dashboard_goto="interrupt_get")` or
`"interrupt_post"`, once the operator has a sale, the home page loads
`/_next/static/rekap-interrupt.js`. That script waits for `beforeunload` and,
20 ms later, starts its own navigation: a GET to the report page, which the
guard allows, or a POST form to the dashboard path, which the guard aborts as
`non_get`. The shadow starts on that home page.

**On `forge` source.** The committed probe
[`tests/integration/rekap_rs3_goto_probe.py`](../../tests/integration/rekap_rs3_goto_probe.py)
runs the three cases and asserts only what pilot 3 recorded.
[`tests/harness/rekap_rs3_forge_shape.py`](../../tests/harness/rekap_rs3_forge_shape.py)
runs it on a tracked-file copy of the branch, with the two reader modules
restored from a chosen revision (review RRS3):

```powershell
uv run --locked python tests/harness/rekap_rs3_forge_shape.py --scratch <scratch> --reader-from 4974a62
uv run --locked python tests/harness/rekap_rs3_forge_shape.py --scratch <scratch>
```

At `67c3e70` with the reader modules from `4974a62`, it printed `rs3_reader:
false` and passed 4 of 4. Both interrupt cases stopped exactly as pilot 3 did:

- verdict `error`, `failed_step: dashboard`, `step_failure_class` and
  `failure_class` `Error`;
- reasons `not_checked` and `shadow_failed` only, no `guard_failure_request`;
- `ui_reads_refused` and `ui_reads_failed` 0;
- the sale `completed` with one submit.

The redirect case on the same source gave reasons `not_checked`,
`redirect_blocked` and `shadow_failed` and `guard_failure_request:
navigation` (F713). The reviewer's manual run of RRS3 gave the same fields.

**On this branch** the same probe passed 4 of 4 with the same pilot 3 fields,
and the new fields name the cause:

| Case | `goto_error_category` | hint | `dashboard_status_class` | `goto_navigations` | `first_navigation_stop` | `guard_aborts` |
| --- | --- | --- | --- | --- | --- | --- |
| `interrupt_get` | `ns_binding_aborted` | true | `2xx` | dashboard 1, report ≥ 1 (17 in the probe) | none | all navigation counts 0 |
| `interrupt_post` | `ns_binding_aborted` | true | `2xx` | dashboard 1, report 0 | `non_get` | `non_get.navigation` ≥ 1 (5 in the probe) |

No report document and no POST reached the shop (`report_documents` and
`dashboard_posts` 0): the wait counts and then aborts them (F715). The fake
page starts its navigation again each time one is aborted, so the counts are
often above 1.

What is verified: an interrupting navigation reproduces pilot 3's shape, and
the new fields distinguish its two forms. What is not: that the real shop's
page did this in pilot 3. The probe also showed that a navigation started
before the dashboard request is routed leaves the dashboard request unseen
(`dashboard_status_class` none). Pilot 4 decides; see the checklist.

## F715 · VERIFIED · Without a wait the interrupting navigation never reaches the guard

The first `interrupt_get` and `interrupt_post` runs on this branch, before the
wait was added (`c181328`), recorded `goto_navigations.report` 0,
`first_navigation_stop` none and every abort count 0. The shop's request log
showed no report GET and no POST. Sync Playwright runs route callbacks only
while the Python side is inside a Playwright call. After the goto raised, the
reader made no more calls before the run closed the context, so the
interrupting request was never handed to the guard.

The reader now waits `GOTO_DRAIN_MS` (500 ms, capped by the time budget) after
a failed goto, then re-raises the same exception. A closed page or a spent
budget only skips the wait. With the wait the navigation is routed and
counted, as the table under F714 shows.

**Nothing reaches the shop from the wait.** While it waits the reader sets
`draining`. The guard tests and counts each routed request as before: silent
branches by branch and kind, allowed documents in `goto_navigations`, an
unlisted document as `unexpected_route`. Then it aborts the request. An
allowed document, a UI read or a Rekap read is never fetched or queued, so the
wait sends nothing to the shop and spends no request budget. Review RRS3 found
that the first version of the wait still fetched allowed documents and UI
GETs (the fake shop received 5 report documents in one `interrupt_get` run);
`test_drain_counts_every_request_and_sends_none_to_the_shop` and the
`report_documents == 0` check in the `interrupt_get` case were red on that
version. A drain abort is not a guard decision about the shop, so it sets no
`first_navigation_stop`. The flag is cleared when the goto call ends, and
later requests are guarded as before.

**Length.** The fake shop's interrupting navigation is routed in the first
callback pump, so its cases pass with a zero wait. 500 ms is an allowance for
real-shop latency that the fake shop does not justify;
`test_drain_waits_500_ms` pins it.

**Effect on recorded reasons.** An interrupting navigation to an unlisted URL
now sets `unexpected_route`, and its code joins the run reasons; before RS3 it
was never seen. If the goto's own dashboard document is routed only in the
wait, it is counted under `dashboard` and aborted, so `dashboard_status_class`
stays null. Both apply only after a goto has already failed, with the switch
on.

## F716 · VERIFIED · A dashboard document that answered 2xx can still fail the goto

In both interrupt cases the dashboard document usually reached the guard, was
fetched and answered 200 (`dashboard_status_class: 2xx`, the shop counted one
dashboard document), and the goto still failed with `NS_BINDING_ABORTED`.
Under load the page's navigation can start before that document is routed.
Then the wait counts and aborts it, the shop sees no dashboard document and
the status is null (F715); one of 15 probe runs on this branch did this, in
`interrupt_post` while the full suite ran alongside.
The pilot 3 note saw stock snapshots about 140 seconds after each operator's
last row and asked whether the dashboard loaded although the goto failed
(UNVERIFIED there). The fake shop shows that this combination is possible; it
does not show that it happened in pilot 3.

## Pilot 4 checklist: which field answers which lead

Run `uv run --locked python -m scripts.rekap_shadow_evidence --day <date>` and
read each operator's block.

| If pilot 4 shows | Then |
| --- | --- |
| `first_navigation_stop: redirect_blocked`, `dashboard_status_class: 3xx`, `dashboard_redirect: True`, `goto_error_category: ns_error_failure` | Lead (a): the dashboard document redirected. `guard_failure_request` is `navigation` too. |
| `dashboard_status_class: 3xx`, `dashboard_redirect: False` | A 304 or another non-redirect 3xx; look at `goto_error_category`. |
| `goto_error_category: ns_binding_aborted` and `goto_navigations` with `report` or `detail` ≥ 1, or `dashboard` ≥ 2 | Lead (b): the page navigated to an allowed document during the goto. |
| `goto_error_category: ns_binding_aborted` and `first_navigation_stop: non_get` (`guard_aborts.non_get.navigation` ≥ 1) | Lead (b) by a form POST, aborted silently. |
| `first_navigation_stop: unexpected_route` | Lead (b) to a URL the guard refuses; `unexpected_route` is in the reasons. |
| `first_navigation_stop: redirected`, `method_override` or `after_failure` | The dashboard navigation hit that silent branch; for `after_failure`, read `guard_failure_request` for what failed first. |
| `goto_error_category: ns_binding_aborted`, `goto_navigations` only `dashboard: 1` or all 0, nothing aborted | The interrupter was not seen within 500 ms, or the browser cancelled on its own. `dashboard_status_class` says whether the document answered. Next step: a longer wait or a navigation listener, decided after pilot 4. |
| `goto_error_category: timeout` | The goto ran out of time; `dashboard_status_class` says whether the document answered. |
| `goto_error_category: target_closed` or `frame_detached` | The page or frame closed under the goto. |
| `dashboard_status_class: 4xx` or `5xx` | The shop refused or failed the document; 401, 403 and 429 also set `session_lost` or `shop_throttled`. |
| `goto_error_category: other` | The message matched no pattern; the category list needs a new fixed pattern. |
| `guard_aborts.subframe`, `not_allowed` or `blocked` counts | Background requests the guard aborted; they cannot stop the main-frame goto on their own. |

Fields absent (`(not recorded)`) mean the run used a build from before RS3.

## Contract

**New artifact fields** (`rekap-shadow.json`, top level). The
`account.rekap_shadow` log event gains the same seven fields with the same
values.

| Field | Type | Allowed values |
| --- | --- | --- |
| `guard_aborts` | object: branch → object: kind → count | branches `blocked`, `after_failure`, `non_get`, `method_override`, `redirected`, `subframe`, `not_allowed`; kinds `navigation`, `ui_read`, `rekap_read`, `other`; non-negative integers |
| `first_navigation_stop` | string or null | the seven branches, or `guarded_request_failed`, `unexpected_route`, `redirect_blocked`, `session_lost`, `shop_throttled` |
| `goto_error_category` | string or null | `net_aborted`, `net_failed`, `net_blocked_by_client`, `net_other`, `ns_binding_aborted`, `ns_error_failure`, `ns_error_abort`, `ns_other`, `interrupted_by_navigation`, `frame_detached`, `target_closed`, `timeout`, `other` |
| `goto_error_detach_hint` | boolean or null | null when no goto failed |
| `dashboard_status_class` | string or null | `2xx`, `3xx`, `4xx`, `5xx`, `other`; null when the last goto's dashboard document got no response through the guard |
| `dashboard_redirect` | boolean or null | true for 301, 302, 303, 307 and 308 |
| `goto_navigations` | object: document → count | `dashboard`, `report`, `detail`; allowed main-frame documents routed while the last reader goto ran, including its wait, where they are counted and then aborted |

`ShadowRun` copies each value only when it is in its allow-list, or an exact
non-negative `int` or `bool`; anything else stays at the default (zeros or
null). A skipped comparison writes the defaults.

**Reader interface:**

```python
AbortBranch, ABORT_BRANCHES, NavigationStop, NAVIGATION_STOPS
GotoError, GOTO_ERRORS, GOTO_PREFIX, GOTO_PATTERNS, DETACH_HINT,
    DETACH_HINT_PATTERN, GOTO_DRAIN_MS
StatusClass, STATUS_CLASSES, REDIRECT_STATUSES
DocumentKind, DOCUMENT_KINDS, GUARD_REQUEST_NAMES, ReaderFailure
def goto_error_category(error: BaseException) -> GotoError
def goto_error_detach_hint(error: BaseException) -> bool
def status_class(status: int) -> StatusClass
BrowserReader.guard_aborts, .first_navigation_stop, .goto_error_category,
    .goto_error_detach_hint, .dashboard_status_class, .dashboard_redirect,
    .goto_navigations, .draining, ._goto(url)
```

**Evidence script.** `print_artifact` prints the seven fields after
`ui_reads_failed_by_class`. Its own allow-lists are kept in the script, and
`test_allowlists_match_the_reader` keeps them equal to the reader's. A count
in any count map prints only as a non-negative `int`; a bool, a float or text
prints as `None` (review RRS3). Scalar fields such as `ui_reads_failed` keep
the older non-negative number rule. No upper cap was added: the writer only
produces counts from the reader, and a cap would be a new policy.

**Registration request (P5).** Projecting these fields into the run summary,
the API and the GUI needs `src/shared/rekap_shadow_summary.py`, the API model
and the GUI, which this branch does not edit. No reason code was added, so
`REASON_CODES` is unchanged.

## What did not change

- **What the reader reads and its budget.** No read was added, and no read
  path, selector or request budget changed. The only new wait follows a goto
  that already failed.
- **Guard decisions.** Every request is aborted, sent or queued exactly as
  before; only counting was added. The one exception is the wait after a
  failed goto, where every request is aborted (F715). The reason-code scan in
  `test_rekap_reason_vocabulary.py` still finds every code.
- **Switch off.** Every changed line in `rekap_reader.py` and `rekap_run.py`
  runs only inside `BrowserReader` and `ShadowRun`, which `AccountRunner`
  creates only with the switch on. The harness changes run only with a
  `RekapLedger`, which counts report documents, or one that sets
  `dashboard_goto`; `see_other` sends the same bytes.
  `worker_runner.py`, which the golden master uses, builds `WorkerShop(port)`
  without a ledger.
- **Sale path.** Nothing on it was touched. Every new fake-shop case asserts
  `completed` and one submit.

## Red and green runs

Settings for every run: `PYTHON_DOTENV_DISABLED=1`,
`PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`, a scratch
`LOCALAPPDATA` and `--basetemp`, `-p no:cacheprovider`.

**Red.**

- `a324dc9` (new unit tests, `src` equal to `forge`):
  `tests/unit/test_rekap_rs3_goto_diagnostics.py` 76 failed.
- The evidence printer's five new cases failed before the printer changed
  (5 failed, 12 passed).
- The drain test `test_navigation_routed_after_a_failed_goto_is_still_counted`
  failed before `GOTO_DRAIN_MS` existed.
- At `79ade32` with both reader modules restored from `4974a62`: the three
  new integration cases and the two RS3 unit cases selected with them failed
  (5 failed). The integration cases failed only at the new fields; their
  `failed_step`, verdict and class assertions passed, which is F714's `forge`
  result.

**Green** (at `79ade32`):

- `tests/unit/test_rekap_rs3_goto_diagnostics.py`: 80 passed.
- `tests/unit/test_rekap_shadow_evidence.py`: 17 passed.
- `tests/unit -k rekap`: 542 passed at `c3cbf31`; the full suite below
  covers the later commits.
- The three new integration cases passed three times in a row.

## Mutations

`<scratch>/rs3/mutate.py` applied one mutation at a time, ran the named tests
with `pytest -q -x`, and restored the file. `git status` was clean after every
batch. All 20 were killed.

| ID | Mutation | Killed by |
| --- | --- | --- |
| M1 | a non-GET counted as `method_override` (wrong key) | `test_each_silent_abort_is_counted_under_its_branch_and_kind[non_get_navigation-…]` |
| M2 | a child-frame request counted as `not_allowed` (wrong key) | `test_each_silent_abort_is_counted_under_its_branch_and_kind[subframe_navigation-…]` |
| M3 | `blocked` and `after_failure` swapped | `test_each_silent_abort_is_counted_under_its_branch_and_kind[blocked_ui_read-…]` |
| M4 | matcher: `NS_BINDING_ABORTED` mapped to `ns_error_abort` | `test_goto_error_category_uses_fixed_patterns[error5-…]` |
| M5 | matcher reads the whole message, call log included | `test_goto_error_category_uses_fixed_patterns[error18-other-False]` |
| M6 | matcher: interruption pattern removed, so a URL's code wins | `test_goto_error_category_uses_fixed_patterns[error11-…]` |
| M7 | matcher: `net::ERR_FAILED` matched as a prefix | `test_goto_error_category_uses_fixed_patterns[error4-net_other-False]` |
| M8 | raw goto message leaks: `ShadowRun` copies any category | `test_new_values_outside_the_allowlists_are_not_written` |
| M9 | the reader stores `str(error)` as the category | `test_dashboard_goto_failure_records_category_and_reraises` |
| M10 | the evidence script prints `first_navigation_stop` unlisted | `test_rs3_values_outside_the_allowlists_print_as_other` |
| M11 | a 304 counted as a redirect | `test_dashboard_document_response_is_classed[304-3xx-False]` |
| M12 | later navigation stops overwrite the first | `test_recorded_navigation_stops_are_named[refused_document-…]` |
| M13 | no wait after a failed goto | `test_navigation_routed_after_a_failed_goto_is_still_counted` |
| M13i | the same, fake shop | `test_interrupting_get_navigation_gives_the_pilot_3_shape` |
| M14 | detach hint copied without the `bool` check | `test_new_values_outside_the_allowlists_are_not_written` |
| M15 | response facts kept for any navigation during the goto | `test_interrupting_navigation_is_counted_by_document_kind` |
| M16 | a report navigation counted as `dashboard` | `test_interrupting_navigation_is_counted_by_document_kind` |
| M17 | dashboard response not recorded, fake shop | `test_redirected_dashboard_document_is_named` |
| M18 | goto facts never copied to the run | `test_pilot_3_shape_names_the_interrupting_navigation` |
| M19 | goto facts copied before `finish`, so blocked aborts are lost | `test_aborts_after_the_reader_finishes_are_counted` |

## Test mapping

No test that exists on `forge` was removed, skipped or weakened. Existing
files gained cases; one fixture gained fields. For the review RRS3 changes to
this branch's own new tests, see [Review RRS3 fix-up](#review-rrs3-fix-up).

- `tests/unit/test_rekap_rs3_goto_diagnostics.py` (new, 80 cases): silent
  branches and kinds (F711), recorded navigation stops, the category matcher
  and hint (F712), response facts, document counts and the wait (F715), and
  the artifact and log fields with leak and allow-list cases.
- `tests/unit/test_rekap_shadow_evidence.py`: the shared `artifact()` fixture
  gained the RS3 fields, including keys holding a synthetic customer number,
  so the RS2 leak test `test_prints_rs2_fields_and_no_customer_values` now
  also covers them. Five cases added: RS3 fields printed, absent fields,
  values outside the allow-lists, nulls, and allow-lists equal to the reader's.
- `tests/integration/test_rekap_shadow.py`: `run_pilot` gained
  `dashboard_goto`; three cases added (F713, F714).
- `tests/harness/rekap_fixture.py` and `tests/harness/worker_shop.py`: the
  `dashboard_goto` option, the interrupt script, a 302 helper, and counters
  `dashboard_documents` and `dashboard_posts`.

## Verification

```powershell
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked mypy --strict --follow-imports=silent src/business_workflow/operator_run/rekap_run.py src/business_workflow/operator_run/rekap_reader.py
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-09-rekap-shadow-rs3.md docs/plans/2026-11-23-findings.md
uv run --locked python -m pytest -p no:cacheprovider --basetemp <scratch>\bt_full -q
```

**Results.**

- Ruff format and lint: clean (329 files formatted).
- `mypy .`: no issues in 321 source files. Scoped `mypy --strict` on
  `rekap_run.py` and `rekap_reader.py`: no issues.
- Markdown lint of this note and the findings index: 0 issues.
- Full suite, compared with `forge`. Both runs used the worktree's `.venv`
  Python, each with its own scratch `LOCALAPPDATA` and base directory, and
  `-p no:cacheprovider`. The baseline ran on a tracked-file archive of
  `forge` at `4974a62`. `TASKBOT_REKAP_SHADOW`, `PILOT_DB_PASSWORD` and
  `TASKBOT_QUOTA_TEST_DB` were unset, so the PostgreSQL cases skipped.

| Run | Passed | Skipped | Failed | Time |
| --- | --- | --- | --- | --- |
| `forge` `4974a62` | 2,835 | 116 | 0 | 20 min 53 s |
| branch `b6b4b3d` | 2,923 | 116 | 0 | 20 min 44 s |

`uv run --locked python -m scripts.compare_junit <forge.xml> <branch.xml>`
reported 0 new failures, 0 vanished IDs, 0 new skips, 0 changed statuses and
0 changed failure messages, and 88 added IDs: the 80 RS3 unit cases, the 5
evidence printer cases and the 3 integration cases.

**Golden master.** With the coordinator's cluster slot, after `pg_isready`
reported the cluster accepting connections:

```powershell
& ./tests/harness/replay_external.ps1 -Mode golden -Output "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification/rs3-golden-<stamp>"
```

At `b6b4b3d` it exited 0 in 377 s: PASS for 7 pairs, 56 business-file
comparisons, both operator tables and diagnostic signatures; RAW PASS for all
7 cases; the recovery second drain was identical. It dropped its 14 disposable
databases, and the output folder was deleted afterwards. The cluster was not
restarted.

## Review RRS3 fix-up

Review RRS3 (Agent C) approved RS3 with one should-fix and four nits. Agent D
fixed them on this branch at `67c3e70` and `df6cf89`. No new finding number:
the drain's traffic is recorded under F715.

| Item | Change |
| --- | --- |
| should-fix: the drain forwarded page GETs | `BrowserReader.draining` is set during the wait after a failed goto. `_route` counts each request as before, then aborts allowed documents, UI reads and Rekap reads instead of fetching or queueing them (F715). |
| nit: drain length untested | `test_drain_waits_500_ms` pins the wait at 500 ms; F715 says the fake shop does not justify the length. |
| nit: matcher not anchored | The `X.goto:` prefix is dropped and each pattern must match at the start of the rest; the detach hint must follow a code directly (F712). |
| nit: printer counts | `count()` prints a count only as a non-negative `int`; a bool, a float or text prints as `None`. The same rule now also applies to the older `pilot_evidence` count maps; real artifacts are unaffected because the writer emits only integers (RRS3b). |
| nit: F714 reproducibility | `tests/harness/rekap_rs3_forge_shape.py` runs the committed probe `tests/integration/rekap_rs3_goto_probe.py` on a chosen reader source (F714). |

The fake shop's `RekapLedger` also counts `report_documents`, so a case can
show that no report document reached the shop.

**Red, then green.** Settings as under [Red and green runs](#red-and-green-runs).

- `test_drain_counts_every_request_and_sends_none_to_the_shop` failed on
  `f1243d5`'s reader: the report document was fetched
  (`['fetch', 'fulfill'] == ['abort']`). The other four new drain cases
  passed there; they pin behaviour that did not change.
- `test_interrupting_get_navigation_gives_the_pilot_3_shape` with the new
  `report_documents == 0` check failed on `f1243d5`'s reader with
  `assert 5 == 0`: five report documents reached the fake shop.
- The 11 new matcher cases: 6 failed before the anchoring (each a URL that
  spelled a code, the interruption text, the hint, `Frame was detached` or
  `Target closed`).
- `test_counts_print_only_non_negative_integers` failed before `count()`.
- After the fixes: the RS3 unit file and the evidence tests 115 passed; the
  three dashboard-goto integration cases passed three times in a row at
  `67c3e70` and once more at `df6cf89`.

**Changed branch tests.** The two interrupt cases asserted
`dashboard_status_class == "2xx"`. With the drain aborting everything, a run
where the page's navigation starts before the dashboard document is routed
gives null, as one probe run did (F715). `_interrupted_dashboard_document` now
asserts `2xx` when the shop received the document and null when it did not,
and `goto_navigations.dashboard == 1` in both. These assertions were added on
this branch; no `forge` test changed. The unit case
`test_dashboard_document_routed_only_in_the_drain_has_no_status` covers the
null path.

**F714 on `forge` source.** See F714 for the commands and fields:
`4 passed` with the reader modules from `4974a62` and `4 passed` on the
branch, both at `67c3e70`.

**Mutations.** `<scratch>/rrs3fix/mutate.py` applied one mutation at a time,
ran the named tests with `pytest -q -x`, and restored the file; `git status`
was clean afterwards. All 12 were killed.

| ID | Mutation | Killed by |
| --- | --- | --- |
| D1 | the drain fetches allowed documents | `test_drain_counts_every_request_and_sends_none_to_the_shop` |
| D1i | the same, fake shop | `test_interrupting_get_navigation_gives_the_pilot_3_shape` |
| D2 | the drain fetches UI reads | `test_drain_counts_every_request_and_sends_none_to_the_shop` |
| D3 | the drain queues Rekap reads | `test_drain_counts_every_request_and_sends_none_to_the_shop` |
| D4 | `draining` is never cleared | `test_requests_after_the_drain_are_guarded_as_before[returns]` |
| D5 | the drain aborts documents before counting or refusing them | `test_navigation_routed_after_a_failed_goto_is_still_counted` |
| D6 | `GOTO_DRAIN_MS = 0` | `test_drain_waits_500_ms` |
| D7 | `GOTO_DRAIN_MS = 5000` | `test_drain_waits_500_ms` |
| D8 | patterns searched anywhere in the line | `test_goto_error_category_uses_fixed_patterns[error22-other-False]` |
| D9 | the `X.goto:` prefix kept | `test_goto_error_category_uses_fixed_patterns[error0-net_aborted-False]` |
| D10 | the hint matched anywhere in the line | `test_goto_error_category_uses_fixed_patterns[error27-other-False]` |
| D11 | the printer's counts accept floats again | `test_counts_print_only_non_negative_integers` |

**Test mapping.** Added, none removed or skipped:

- `tests/unit/test_rekap_rs3_goto_diagnostics.py`: 6 drain cases
  (`test_drain_counts_every_request_and_sends_none_to_the_shop`,
  `test_dashboard_document_routed_only_in_the_drain_has_no_status`,
  `test_unlisted_navigation_in_the_drain_is_still_refused`,
  `test_requests_after_the_drain_are_guarded_as_before[returns|raises]`,
  `test_drain_waits_500_ms`) and 11 matcher cases.
- `tests/unit/test_rekap_shadow_evidence.py`:
  `test_counts_print_only_non_negative_integers`.
- `tests/integration/test_rekap_shadow.py`: `report_documents == 0` in the
  `interrupt_get` case; the dashboard status check as described above.
- `tests/integration/rekap_rs3_goto_probe.py` (not collected by the suite)
  and `tests/harness/rekap_rs3_forge_shape.py`.

**Verification** at `df6cf89` unless named:

```powershell
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked mypy --strict --follow-imports=silent src/business_workflow/operator_run/rekap_run.py src/business_workflow/operator_run/rekap_reader.py scripts/rekap_shadow_evidence.py
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-09-rekap-shadow-rs3.md docs/plans/2026-11-23-findings.md
uv run --locked python -m pytest -p no:cacheprovider --basetemp <scratch>\bt\full -q
```

**Results.**

- Ruff format and lint: clean (331 files). `mypy .`: no issues in 323 source
  files. Scoped `mypy --strict` on the reader, the run and the evidence
  script: no issues.
- Markdown lint of this note and the findings index: 0 issues.
- Full suite at `67c3e70` (same settings as the earlier run; PostgreSQL cases
  skipped): 2,940 passed, 116 skipped, 0 failed in 20 min 59 s. That is the
  earlier 2,923 plus the 17 cases added in `67c3e70`. `df6cf89` changes only
  tests; it was checked with the focused run below.
- Focused RS3 run at the final head (`test_rekap_rs3_goto_diagnostics.py`,
  `test_rekap_shadow_evidence.py`, `tests/integration/test_rekap_shadow.py`):
  147 passed in 7 min 49 s at `05cb26f`.
- The findings count stays 533 (`grep -oE "^\| F[0-9]+ "` over the index,
  unique); no row changed.

The golden master was not rerun: every change is in the reader's failure path,
the evidence printer and the fake-shop ledger, which the golden master does not
reach (switch off, no ledger).

## Limitations

- **Real cause.** F714 shows that lead (b) fits pilot 3; it does not show the
  real shop did it. Pilot 4 decides.
- **Unseen interrupter.** A navigation that starts before the dashboard
  request is routed, or that the browser does not route within 500 ms, leaves
  only `goto_error_category` and the empty counts. The checklist names that
  case.
- **Drain length.** 500 ms is not derived from the fake shop, which needs one
  callback pump. Whether it is enough on the real shop is a pilot 4 question
  (the "not seen within 500 ms" checklist row).
- **Firefox wording.** The categories were checked against the messages the
  locked Playwright 1.57 and Firefox gave in the probe. Another version could
  word them differently; such a message becomes `other`, never text.
- **Last goto only.** `dashboard_status_class`, `dashboard_redirect` and
  `goto_navigations` describe the last reader goto, which is the failing one
  when the dashboard step fails. `goto_error_category` keeps the first.
- **Fake page.** The interrupt script is a stand-in. The real shop's page
  scripts were not read.

## Progress

- [x] Read `AGENTS.md`, the pilot 3 note, the RS2 note (F670, F673–F679),
  DEC-074, the reader, the run, the evidence script, the harness and the
  tests.
- [x] Probe: Firefox goto errors under the guard (table above).
- [x] Red unit tests (`a324dc9`), reader and run (`c3cbf31`), evidence
  printer (`c181328`), fake-shop cases and the wait (`79ade32`).
- [x] Red against `forge` source for the new integration cases.
- [x] Mutations M1–M19 and M13i killed.
- [x] Ruff format and lint, scoped strict mypy on both modules.
- [x] Full suite against `forge`: 0 new failures, 88 added IDs. `mypy .` and
  Markdown lint clean.
- [x] Golden master at `b6b4b3d`: PASS, 14 databases dropped.
- [x] Review RRS3 (approve with nits): the drain aborts everything, the drain
  length is pinned, the matcher is anchored, counts print only as `int`, and
  F714's `forge` run is a committed command
  ([fix-up](#review-rrs3-fix-up)).
- Open for the coordinator: the P5 projection of the new fields, and pilot 4
  with the checklist above.
