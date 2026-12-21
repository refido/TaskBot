# Rekap day-total and history check (P4)

Package P4 of the [settlement and continuation plan](../plans/2026-12-06-plan-rekap-settlement-continuation.md#p4--day-total-and-history-check).
Branch `refido/rekap-p2-day`, started from `forge` at `3adb8fc`; code
final at `599c5a7`. Findings
F588–F592.

The check decides, for each operator and WIB day, whether the shop's Rekap
for that day is complete and fully explained by TaskBot's own history. The
settlement engine (P1) and the reconcile-only command (P3) may act on an
attempt only when every day its window touches passes. The check only
reads. It has no switch of its own, so nothing calls it until the settlement
or recovery switch is integrated. Day completeness is mandatory with
settlement and has no bypass.

## Progress

- Done: `src/business_workflow/operator_run/rekap_day.py`, the
  `BrowserReader.day_payloads` seam, 58 unit tests, 4 dummy-ledger
  browser tests, 19 counted mutations (all killed), Ruff, mypy, Markdown
  lint and the full-suite comparison (see Verification).
- The route facts from the capture (no date keys on current-date routes,
  `startDate` and `endDate` on past dates) concern document routes, which
  `is_report_route` already accepts with any query. The data requests the
  check uses must still carry both date keys for exactly the requested day
  (`read_key`), and every report row must fall on that day
  (`report_date_mismatch`). Neither rule changed.
- RQ4 review follow-ups (`81bd1ed`, approve with nits): S1 failed wait
  holds, S2 named limit flag, S3 `DAY_REASON_CODES`, S4 pre-click order
  tests, S5 and S6 in the Contract and pilot items, and
  `fresh_day_complete` for P1. 72 unit tests; see RQ4 follow-ups below.
- Not done: wiring into P1, P3 or the in-run hook (integration owner), and
  the strict-module and configuration registration (see Registration
  request).

## What the check does

Code: `check_days`, `collect_history`, `LocalSale`, `DayGate` in
`rekap_day.py`.

1. **Days.** It expands the requested WIB days with every day touched by
   any local attempt window that touches them, until stable. Days come from
   nanosecond instants converted to WIB (`_wib_date`), never from the
   machine's local date.
2. **History.** A day whose local history is not complete is held without
   a read (`history_unknown`, `history_incomplete`, `history_unavailable`,
   `history_paging_invalid`, `history_conflict`). An attempt with an
   untrusted boundary, identity or category holds its days with the
   matching fixed code.
3. **Read.** `day_payloads` returns the same summary, report, summary
   triple that the shadow `snapshot` reads. The check rejects any key that
   looks like paging in either envelope or `data` object
   (`report_pagination_unverified`), then runs the existing `complete`
   parser: stable summaries, unique report IDs, one unit per row,
   `sum(total) == summaryReport.sold == totalQuantity`, and category
   totals. A day with more than `row_limit` (100, the operator's daily
   allocation) rows is held as `possible_truncation`; exactly 100 passes
   unless `hold_at_limit` is set (F591). Any reader error holds the day with its
   code; any other exception, or a code outside `DAY_REASON_CODES`, holds
   it as `read_failed`.
4. **Attribution.** Each confirmed local sale must own exactly one row with
   its masked number, normalized name and mapped category, inside its
   window (start and end widened by the skew, inclusive to the
   nanosecond), at or after its pre-click time. A row in an unconfirmed
   attempt's window with that customer's identity is reported as
   *pending* for P1. A row owned by two attempts is `attribution_overlap`.
   Any other row inside a TaskBot window is `unexplained_surplus`. Rows
   outside every TaskBot window are counted as `outside`: earlier or
   manual sales, explained because the day's history is complete.
5. **Late visibility.** A missing confirmed sale rereads only the affected
   days, up to `rereads` times, `reread_seconds` apart. Every row seen on
   an earlier read must reappear unchanged (`unstable_reread`). If the
   reader's wait fails (for example `time_budget_exhausted` or a lasting
   `shop_throttled`), every day still waiting is held with that code and
   no further reread runs; `check_days` does not raise.
6. **Linked days.** A hold on one day of an attempt that spans WIB
   midnight holds the other day as `linked_day_held`. `DayGate.hold_reason`
   reports the root cause for the attempt.

The two codes only the day check raises, `possible_truncation` and
`report_pagination_unverified`, use the `DayHold` subclass of
`RekapError`. `tests/unit/test_rekap_reason_vocabulary.py` scans every
`rekap_*.py` for `RekapError("...")` codes and requires each in the shadow
summary allow-list. The first candidate suite failed that test on these
two codes. The shadow runner never emits them, and the plan keeps
settlement reasons out of the shadow allow-list, so neither the test nor
W3's allow-list was changed.

`DAY_REASON_CODES` in `rekap_day.py` lists every reason a `DayResult` can
carry: the day check's own codes (including the `DayHold` and `history_*`
codes), and the parser and guarded-reader codes raised inside it. The
test `test_day_reason_codes_cover_every_code_the_check_can_emit` scans
`rekap_day.py`, `rekap_matching.py` and `rekap_reader.py` and requires the
set to equal what they can raise. A reader code outside the set becomes
`read_failed`. `test_shadow_modules_never_import_the_day_check` asserts
that `rekap_shadow.py`, `rekap_run.py`, `rekap_matching.py`,
`rekap_reader.py` and `account_runner.py` do not import `rekap_day`. P5
projects no day code today. If it ever projects `DayGate.summary()`
reasons, it needs this whole set, not only the two `DayHold` codes.

`DayGate.summary()` returns only days, fixed reason codes and counts.
`DayResult` keeps rows, report IDs and event IDs in memory for P1; they
never appear in the summary.

## Contract

For the coordinator to join P1, P3 and P5 at integration:

- **Reader.** `DayReader` protocol: `day_payloads(day) -> (summary,
  report, summary)` and `wait(seconds)`. `BrowserReader` now implements
  `day_payloads`; `snapshot` calls it, so the shadow path reads the same
  requests in the same order.
- **Local history (from W2 and P5).** The history source yields
  `HistoryPage(sales, last)` pages; `collect_history(days, pages)` joins
  them. The source must return every TaskBot attempt, confirmed or
  unconfirmed, from current and earlier runs, whose window touches the
  requested days, for the one authenticated operator. `last=True` on the
  final page is the source's claim that the history for those days is
  whole. The same event ID from two runs counts once; conflicting facts
  for one event ID hold every day.
- **History over the widened days (RQ4 S5).** `check_days` widens the
  requested days by every attempt window that touches them, so an attempt
  across WIB midnight adds the neighbouring day. `collect_history` marks
  only the days the caller passes as whole, and a widened day without
  history holds as `history_unknown` and links back. The caller must
  collect history for the widened set: either request the day before and
  after each requested day, or take the attempts' WIB days
  (`LocalSale.days(policy)`) from a first history pass and collect again
  for their union.
- **`LocalSale`.** `event_id` (journal event UUID, not a shop identity),
  masked number only (`LocalSale.from_number` masks a full number and
  discards it), name, local category label, `started`, `pre_click`,
  `finished` as timezone-aware datetimes, and `confirmed`.
- **Policy.** `DayPolicy.from_settings(Settings)` starts from the shadow
  skew, window, reread count and interval, with `row_limit=100` and
  `hold_at_limit=False` (a day with exactly 100 rows passes). The pilot
  validates these values.
- **Result (to P1 and P3).** `check_days(reader, days, history, policy)`
  returns a `DayGate`. `gate.ready(sale)` must be true before any write
  for that attempt; `gate.hold_reason(sale)` gives the fixed code for a
  hold. `DayResult.pending` lists `(event_id, report_id)` candidates for
  unconfirmed attempts; P1 still owns exact search, detail and the
  decision table. `DayResult.matched` lists confirmed attributions.
- **Canonical types (coordinator decision).** P4's `DayResult` and
  `DayGate` are the day-result types. P1 replaces its own `DayResult` and
  `day_safe(results, days)` with `gate.ready(sale)` at integration, so the
  touched days come from P4's skew-widened windows and linking only.
- **`NegativeChecks.fresh_day_complete` for P1.**
  `fresh_day_complete(gate, day, sale, *, not_before)` answers it. It is
  true only if `day` is a WIB day the attempt touches, the gate's
  `checked_at` (taken before the first read, injectable through
  `check_days(..., clock=...)`) is at or after the timezone-aware
  `not_before`, `gate.ready(sale)` holds for every touched day, and no row
  on those days is attributed to the event, confirmed or pending. P1
  passes its visibility horizon as `not_before` and runs a fresh
  `check_days` after it. A pending candidate makes the answer false even
  though the day itself is complete: a candidate row is not a fresh empty
  day for a no-sale rule. The function never decides a sale; P1's rule
  still needs its other checks.
- **Not decided here.** The check never produces a sale or no-sale verdict.
  A complete day is a prerequisite for the table's rows, not evidence for
  any row. Operator API Q22 (whether a manual no-sale corrects reports and
  batches) is untouched.

## Registration request

- Add `src.business_workflow.operator_run.rekap_day` to the strict-module
  list in `pyproject.toml`. `uv run --locked mypy --strict
  src/business_workflow/operator_run/rekap_day.py` passes.
- No new switch and no `.env.example` change. The check runs under
  `TASKBOT_REKAP_SETTLEMENT` (P1) and `TASKBOT_REKAP_RECOVERY` (P3).
- No shared fixture change. The ledger test only uses the existing
  `RekapLedger` and `WorkerShop`.

## F588 — VERIFIED — The day totals gate holds every inconsistent day

Unit tests in `tests/unit/test_rekap_day.py` feed synthetic wire payloads
through a fake reader with only `day_payloads` and `wait`. Each case
below holds the day with the named code:

| Case | Code |
| --- | --- |
| Second summary differs from the first | `unstable_summary` |
| Summary total differs from the report | `summary_count_mismatch` |
| Category totals differ | `report_category_mismatch` |
| A zero-unit row | `report_count_mismatch` |
| Same totals, but the row in the sale window is someone else's | `confirmed_missing` after two rereads |
| A row vanishes or changes on a reread | `unstable_reread` |
| Report time with `Z` instead of `+07:00` | `invalid_timestamp` |
| Throttling, lost session, time budget, missing read, slow page | the reader's code, or `read_failed` |

A late row that appears on the second reread is accepted with
`rereads == 2`. A stable day with one confirmed sale and one earlier sale
matches the sale and counts the earlier one as `outside`.

## F589 — VERIFIED — History attribution is one-to-one and complete

Confirmed sales need exactly one row at or after the sale click. A second
row for the same customer in the window and a row before the click are
`confirmed_attribution_ambiguous`. A row owned by a confirmed and an
unconfirmed attempt is `attribution_overlap`. A walk-in row inside the
window is `unexplained_surplus`. An unconfirmed attempt's candidate is
pending without a reread, and its absence alone does not hold the day.
Missing, unfinished, failing, over-long or conflicting paged history holds
the day without a read. The same event reported by two runs counts once.

The dummy-ledger test `tests/integration/test_rekap_day_ledger.py` drives
the guarded `BrowserReader` in Firefox against `WorkerShop` and
`RekapLedger`. The ledger also holds a sale for the same customer under
the second operator. The test asserts that only the first operator's
summary, report and summary reads were made, that no sale, receipt or
forbidden POST reached the shop, and:

| Case | Reason | Rows | Matched | Outside | Rereads |
| --- | --- | --- | --- | --- | --- |
| complete | `complete` | 2 | 1 | 1 | 0 |
| late (hidden for the first read) | `complete` | 2 | 1 | 1 | 1 |
| walk-in sale inside the window | `unexplained_surplus` | 0 | 0 | 0 | 0 |
| local sale absent from the ledger | `confirmed_missing` | 0 | 0 | 0 | 2 |

## F590 — VERIFIED — WIB midnight and month boundaries hold the attempt

An attempt from 23:59:58 WIB on 30 November to 00:00:02 WIB on 1 December,
given to the check in UTC, reads both days, even when only one was
requested, and matches its row on 1 December. A read failure on either day
holds the other as `linked_day_held` and the attempt reports the root
cause. History that covers only one side holds both. Detail times ending in
`Z` stay WIB wall time (`wire_stamp(..., detail=True)`).

## F591 — UNVERIFIED — Sold-out day row counts and paging keys are unconfirmed

Both owner captures (F536) returned exactly 100 rows with a summary total
of 100. Operator API Q24 (owner answer, 2026-12-06): each operator's daily
allocation is 100 cylinders. A sold-out day therefore has exactly 100
rows, and `possible_truncation` now holds only a day with more than
`row_limit` (100) rows. The parameter stays: `DayPolicy.row_limit` and
`DayPolicy.hold_at_limit` (default `HOLD_AT_LIMIT = False`; true would
hold exactly 100 again). `test_a_day_with_exactly_the_allocation_is_accepted`,
`test_a_day_above_the_allocation_is_held_as_possible_truncation` and
`test_exactly_the_limit_passes_by_default_and_the_flag_can_hold_it`
cover both settings. A report cut at the limit on a larger day still fails
`summary_count_mismatch`, because the summary is a separate aggregate.

The allocation answer is recorded, but two points stay **UNVERIFIED** until
the pilot:

- **Row count versus summary total.** That a sold-out day's report returns
  all 100 rows, with a count equal to its summary total, has been seen
  only for the two captured days (both 100 and 100). The report may still
  cap its list at the same number the allocation happens to equal.
- **Paging keys.** No report pagination contract has been observed, so any
  paging-like key holds the day as `report_pagination_unverified`. The key
  list (`cursor`, `page`, `pagin`, `next`, `offset`, `limit`, `meta`) is a
  guess at likely shapes, not observed wire data. The real report and
  summary envelopes may carry keys the synthetic payloads do not. If such
  a key matches the pattern, every real day holds. The pilot must say
  which response keys mean paging.

Pilot evidence that would settle F591, without customer data:

1. From the owner's existing sanitized `capture.json` files (2026-12-04
   and 2026-12-05), the preserved key names of the summary and report
   responses (envelope and `data`), and whether any paging key appears
   (`scripts/rekap_capture_privacy.py` keeps structural key names).
2. From the Monday shadow, per day: `rekap_rows` from `rekap-shadow.json`
   and the summary total, including a day with fewer than 100 sales and,
   if one occurs, a sold-out day with exactly 100.
3. If possible, one read of a day in the previous month (see the date
   picker item under Limitations).

## F592 — VERIFIED — Switch-off behavior and verification

`BrowserReader.snapshot` now calls `day_payloads` and validates the same
triple, in the same order. Nothing outside the new module calls
`check_days`, so the shadow artifact and every switch-off path are
unchanged. The full-suite comparison is below.

## Verification

Environment: `PYTHON_DOTENV_DISABLED=1`, scratch `LOCALAPPDATA` and
`--basetemp`, `PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`,
no PostgreSQL.

```powershell
uv run --locked python -m pytest tests/unit/test_rekap_day.py tests/integration/test_rekap_day_ledger.py -q --basetemp <scratch> -p no:cacheprovider
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked mypy --strict src/business_workflow/operator_run/rekap_day.py
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-06-rekap-day-check.md docs/plans/2026-11-23-findings.md
```

The test-first red run failed at collection with
`ModuleNotFoundError: No module named 'src.business_workflow.operator_run.rekap_day'`,
and the reader test failed before `day_payloads` existed.

### Mutations

Each mutation was applied alone, `tests/unit/test_rekap_day.py` was run,
and the file was restored. All 19 were rerun on the final code
(`599c5a7`) and all were killed.

| Mutation | Result | Killing tests (first ones) |
| --- | --- | --- |
| Accept a matching row count alone (no `confirmed_missing`) | killed | `test_same_count_substitution_holds_the_day` and 6 more |
| Omit the second summary | killed | `test_second_summary_must_equal_the_first` |
| Skip the attempt window in attribution | killed | `test_window_end_is_inclusive_to_the_nanosecond` |
| Skip the masked number in attribution | survived at first, killed after `test_row_must_match_every_identity_part` was added | its masked-number case |
| Skip the name in attribution | killed | its name case |
| Skip the category in attribution | killed | its category case |
| No deduplication across runs | killed | `test_same_event_from_two_runs_is_counted_once` |
| Interpret detail `Z` as UTC (in `rekap_matching.wire_stamp`) | killed | `test_detail_time_ending_in_z_is_wib_wall_time` |
| Use the UTC or machine date instead of WIB | killed | the three midnight and month tests |
| Accept more than 100 rows (limit check removed) | killed | `test_a_day_above_the_allocation_is_held_as_possible_truncation` |
| Ignore paging keys | killed | 7 cursor-shape cases |
| No linked-day hold | killed | `test_failure_on_either_side_of_midnight_holds_the_attempt` |
| No reread stability check | killed | `test_vanished_row_on_reread_is_unstable` |
| Read days without local history | killed | `test_missing_local_history_holds_without_reading` |
| Accept history without a last page | killed | `test_paged_history_without_a_last_page_is_incomplete` |
| No surplus check | killed | `test_unexplained_row_inside_a_taskbot_window_is_surplus` |
| No pre-click check | killed | `test_row_before_the_sale_click_is_ambiguous` |
| No rereads for late rows | killed | `test_late_visibility_is_reread_until_it_appears` |
| Treat a browser failure as an empty day | killed | `test_read_failures_hold_the_day[error4-read_failed]` |

The first attempt at the linked-day mutation removed the assignment inside
the propagation loop and so looped forever; it was stopped by hand and is
not counted. The counted version starts the loop with `changed = False`.

### Q24 default change

After the owner's allocation answer (Q24) the default moved to
`HOLD_AT_LIMIT = False`. Tests first: the exactly-100 and flag tests were
changed to the new expectation and failed (2 failed, 71 passed); the
default change made all pass (79 passed with the ledger and vocabulary
tests). These are tests on this branch, not `forge` tests. Four mutations
were run on the new default and all were killed: M8 (drop the flag clause,
killed by the strict-flag case), M8b (hold at the limit whatever the
flag), M8c (flip the default back to `True`) and M8d (hold only above
101 rows). The first three share `test_a_day_with_exactly_the_allocation_is_accepted`
and `test_exactly_the_limit_passes_by_default_and_the_flag_can_hold_it`;
M8d is also killed by `test_a_day_above_the_allocation_is_held_as_possible_truncation`.

### RQ4 follow-ups

Tests first: the new tests ran against `233edbb` with the fixes missing,
and 10 failed (the wait cases, the limit flag, the code set, the unlisted
code, and the four `fresh_day_complete` tests: missing names). The two
pre-click order tests and the import test passed, because the guard
already existed; mutation G shows they now pin it. After the fix, 72
passed. Every mutation was rerun on `81bd1ed`:

| Mutation | Result | Killing tests (first ones) |
| --- | --- | --- |
| All 17 earlier mutations above, M8 and M17 rewritten for the new lines | killed | as above |
| M8b: hold at the limit regardless of `hold_at_limit` | killed | `test_exactly_the_limit_passes_by_default_and_the_flag_can_hold_it` |
| G: drop `start <= click <= end` (RQ4) | killed | `test_pre_click_outside_the_attempt_is_untrusted[before-started]` and `[after-finished]` |
| S1: let a failed wait escape | killed | `test_failed_wait_before_a_reread_holds_instead_of_raising` (3 cases) |
| S1b: `continue` instead of `break` after a failed wait | survived, equivalent | the failed days are now held, so the next round finds nothing missing and stops; the test asserts a single wait |
| S3: pass free text through as a reason | killed | `test_an_unlisted_reader_code_becomes_read_failed` |
| C1: ignore `not_before` | killed | `test_fresh_day_complete_needs_a_complete_day_read_after_the_horizon` |
| C2: accept a naive horizon | killed | `test_fresh_day_rejects_a_naive_horizon` |
| C3: accept a day the attempt does not touch | killed | `test_fresh_day_complete_needs_a_complete_day_read_after_the_horizon` |
| C4: check only the given day, not `gate.ready(sale)` | survived at first, killed after a hand-built gate test | `test_fresh_day_checks_every_touched_day_even_on_a_hand_built_gate` |
| C5: ignore attributed rows | killed | `test_fresh_day_is_not_complete_with_a_candidate_or_a_hold` |

C4 is equivalent for gates that `check_days` builds, because linking holds
every day of a multi-day attempt. It matters for a gate built by hand,
since `DayGate` is public.

`rekap_reader.py` did not change in the follow-ups, so the full suite was
not rerun (coordinator instruction).

### Full suite

Both default suites ran serially with the environment above, from a
`git archive` of `forge` at `3adb8fc` and from this branch, using the
branch's locked `.venv` interpreter with `-p no:cacheprovider` and separate
scratch `LOCALAPPDATA` and `--basetemp` folders.

- Forge `3adb8fc`: 1,990 passed, 109 skipped, none failed (19 min 46 s).
- First candidate (`cd5ff2f`): 2,051 passed, 109 skipped, 1 failed,
  `test_rekap_reason_vocabulary.py::test_runner_reason_codes_are_allowlisted`,
  on the two new day-check codes. Fixed in `599c5a7` with `DayHold` (see
  What the check does). No existing test changed.
- Second candidate (`599c5a7`): 2,051 passed, 109 skipped, 1 failed
  (29 min 8 s). `python -m scripts.compare_junit forge.xml candidate2.xml`
  reported no vanished IDs, no new skips, 62 added IDs (all from this
  branch) and one new failure:
  `tests/unit/test_synthetic_page.py::test_synthetic_page_refuses_external_websocket`.
  Its subprocess hit the test's 20-second limit while launching Chromium.
  The test imports nothing this branch changed and passed in the first
  candidate run. Focused reruns on this branch failed once (21.5 s) and
  passed once (18.6 s); from the `forge` archive it passed in 12.7 s and
  7.4 s. Other workers were running on the same machine. This is reported
  as load-sensitive and was not changed.

```powershell
git archive --format=tar --output=<scratch>/forge.tar 3adb8fc
# Extract, then from the forge folder and from the worktree:
& <worktree>/.venv/Scripts/python.exe -m pytest --basetemp <scratch>/<name>-tmp --junitxml <scratch>/<name>.xml -q -p no:cacheprovider
uv run --locked python -m scripts.compare_junit <scratch>/forge.xml <scratch>/candidate2.xml
```

## Limitations and open questions

- The real report and summary key sets, and whether a sold-out day's row
  count equals its summary total, are unverified (F591). The check holds
  rather than guesses. The 100-row allocation itself is answered (Q24).
- The skew, window and reread bounds are the shadow defaults, not owner-
  approved values.
- `outside` rows are explained only by the history source's completeness
  claim. If a TaskBot run's history is missing from the source, its sales
  look like manual sales. P1 still needs exact search and detail for every
  attribution, so this cannot by itself settle an attempt, but the source
  contract must be enforced at integration.
- The ledger test uses only the current WIB day. The fixture calendar
  cannot change months, so month and midnight cases are covered by unit
  tests only.
- **UNVERIFIED pilot item (RQ4 S6):** the check can read a day the shadow
  never reads, such as 30 November when a 1 December attempt starts before
  midnight. `BrowserReader._select_day` then uses the month and year
  picker path, which has never run on the real shop (both captures were in
  December) and is not in the fixture. It clicks only calendar buttons, no
  sale control. The first previous-month read in a supervised pilot should
  confirm it.
- The plan's flaky shadow cases (`duplicate_mask`, `pagination`) were not
  used as evidence for this package.
