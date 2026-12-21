# An unconfirmed sale keeps its recovery event

Baseline: `f5a6884` on `forge`. This work used a synthetic shop outcome, a scratch
Windows profile, and disposable test databases. It did not inspect either of
the owner's December 3 attempts or the owner's journal.

## F480 — VERIFIED — The confirmation timeout deleted the event

The synthetic contract submits a sale, then returns a confirmation timeout.
It uses the real transaction processor, reporter, database syncer, quota
journal and account runner. Only the browser and database I/O are stubbed.
The first run against the unchanged baseline failed with
`Confirmation timeout erased the open event`: the real journal had zero
entries and the processor reached the next customer. The baseline had written
the uncertainty as a generic error. As a zero-quota terminal row, that error
cleared the open checkpoint and was eligible for the generic
`Transaction error` operator-row write.

This applies to the two December 3 attempts if they followed that same path
with the journal hook installed. There is no reliable way to infer their
receipts from an empty journal or to reconstruct the old event from the error
row. The coordinator told the owner to check **Rekap Penjualan** before
retrying either attempt.

## F481 — VERIFIED — The operator stops with an open receipt check

The report still records an `error`, with the stable
`error_label: sale_unconfirmed` and the original confirmation reason. The
terminal-row hook leaves the journal entry open. Incremental delivery excludes
the marked row, and the operator-table writer also rejects that marker if the
report is imported separately. The account stops before another customer and
reports `needs_review`. The CLI records aggregate status `failed` in its run
metadata. The API run uses `needs_review` with reason `sale_unconfirmed`, and
its worker exits with the existing failed-aggregate code 1. Finalization
recognizes the exact journal event waiting for a receipt check, so a
successful write stays `successful`. An unexpected open event or a real
snapshot write failure still fails the persistence check. Existing batch retry
handling and the startup open-event check still apply.

The contract inspects the real journal before restarting the account, verifies
that the database write boundary was untouched and that replay of the report
row is refused, then proves the restart stops before browser startup.
`recover_quota list` displays the same event as `needs receipt check`. The owner
checks the shop receipt before settling it with the existing `confirmed` or
`no-sale` command. An unresolved event stays open.

Run the regression with:

```powershell
uv run --locked pytest tests/contract/test_transaction_processor.py::test_unconfirmed_sale_stays_open_and_stops_the_operator -q
```

## F482 — VERIFIED — Terminal paths after the initial journal checkpoint

`DatabaseReportSyncer._stage_row` is the only production caller of
`QuotaJournal.finish_without_quota`. It deletes only the open event for the
terminal row's customer. The review found these paths after `begin`:

- A confirmed sale checkpoints the known outcome and stages a quota-counting
  row. Delivery removes that entry only after the PostgreSQL transaction
  commits. A crash after confirmation can leave a known outcome to drain.
- Intentional zero-quota skips and ordinary errors before sale submission still
  clear the open entry. There is no submitted sale on these pre-submit paths.
- Explicit customer-data, maximum-quota or empty-stock business blocks observed
  at confirmation still use their skip rows. These are the existing known
  no-sale outcomes.
- An unknown confirmation, missing success evidence or observation exception
  keeps the open entry and stops the operator. A process crash while observing
  the result also leaves the durably committed open entry, since a terminal
  report row never reaches the hook.
- A terminal `failed_puzzle_solve` still clears the open entry. The solver
  can return false without finding a failure modal. An ordinary exception
  in the submit or puzzle path also still reaches the existing technical
  retry policy, with a terminal error clearing the open entry. Those paths
  lack the confirmation observation used by this fix. They do not guarantee
  preservation if a sale happened before an acknowledgement was lost.

The last two technical cases need their own evidence of whether the shop could
have accepted the sale. This fix covers the confirmed-versus-unknown
observation boundary.

## F483 — PARTIAL — The owner found no sale in either December 3 case

The owner checked **Rekap Penjualan** for run `20261203_124714_1589` on
December 3. The owner reported that neither the operator_02 attempt at about
12:48 nor the operator_01 attempt at about 12:55 resulted in a sale, and that
none of the other operator_02 errors in that run were sales. The owner also
reported settling the operator_01 case as no-sale. Agents did not verify the
state of the live journals before that settlement.

## F484 — VERIFIED — The default suite and mutation checks

Ruff format and lint passed. Mypy found no issues in 336 source files. The
focused transaction, recovery, delivery and account suites passed 323 tests.
The full default suites ran serially with separate scratch profiles and
`--basetemp` paths. Baseline `f5a6884` had 1,646 passes and 108 skips.
Candidate `75e05fa` had 1,647 passes and the same 108 skips.
`scripts/compare_junit.py` found one added test ID and no vanished IDs,
new failures, new skips or changed outcomes. The trace contracts now require
the explicit unconfirmed marker. The stock-exhaustion fixture initializes the
processor state it bypasses. Both retain their existing cases and assertions.

Five isolated mutations each failed the synthetic contract with exit 1:

- Deleting the journal guard reproduced the missing event.
- Removing the incremental database filter reached the database-write spy.
- Removing the account stop let processing attempt another customer and trip
  the open-event check.
- Removing the import guard let an unmasked row pass into the normal write
  path without the required review error. The import assertion uses the
  unmasked synthetic number so rejection cannot come from number validation.
- Removing the aggregate review check returned a completed run status.

The baseline, candidate, comparison and mutation logs are under
`%TEMP%\taskbot-unconfirmed-keeps-event`.

## F485 — VERIFIED — Finalization distinguishes the receipt hold from a failed write

On `99bb9de`, all 327 focused tests passed. The full default suite passed
1,651 tests with 108 skips. Comparison against the same isolated
`f5a6884` baseline found five added IDs and no vanished IDs or changes
in the outcome of existing tests. Ruff and mypy passed.

The integration contract verifies the API update binds `needs_review`,
`sale_unconfirmed`, and the correct persistence status to the run row.
It covers both a successful report write and an actual snapshot failure.
A separate check rejects an unexplained open event during finalization.

Each review mutation failed its test with exit 1. Restoring the old
finalization hook mislabeled the valid hold as a persistence failure.
Ignoring every open event accepted an unexplained checkpoint. Removing
the API finish mapping lost the review status. Moving the known no-sale
classification after the skip write turned a write failure into a receipt
review. Removing the immediate review raise after an unconfirmed cleanup
failure retried navigation and lost the original exception cause.

## F490 — VERIFIED — A possible sale outranks every other stop

Branch `refido/safety-fixes` combines this fix (`35dabfa`) with the dashboard
recovery fix `refido/overlay-fix` (`4bdc5ab`, see the
[overlay note](2026-12-03-overlay-error-loop.md)) in merge `daec096`, then
integrates `forge` `e490787` in merge `32978ec`.

A literal merge kept the overlay fix's `except DashboardRecoveryError` branch
ahead of the generic handler that holds this fix's review check. Recovery after
a confirmation timeout fails exactly when the page is broken, so the account
ended as `completed_with_errors` with reason `dashboard_unusable`, not
`needs_review`. The open event was still kept, but the run told the owner
nothing about the receipt check.

`process_all_niks` now calls `_require_review_if_unconfirmed` first in every
branch: the pre-sale dashboard failure count, out of stock, the dashboard stop,
the generic handler (session expiry, crashes, report-write failures), and after
a customer that returned normally. When the current customer's sale is
unconfirmed, each raises `UnconfirmedSaleRequiresReview` from the original
error. The account runner applies the dashboard stop reason only to a
successful run, and a review sets `is_successful=False`, so `needs_review`
cannot be hidden.

Test changes:

- `test_isolated_confirmation_timeout_does_not_stop_next_customer` (overlay fix)
  became `test_isolated_pre_sale_error_does_not_stop_next_customer`. A
  confirmation timeout now stops the operator by design. The same protection
  (an isolated error that recovers does not stop the account or count toward
  the dashboard threshold) is kept with three precheck errors.
- New: `test_confirmation_timeout_then_blocked_dashboard_stops_for_review`
  (contract) and `test_unconfirmed_sale_on_a_blocked_dashboard_still_needs_review`
  (real reporter, syncer, journal and account runner: the event stays open,
  the run is `needs_review`, the restart is refused and `recover_quota list`
  shows the receipt check).
- New: `test_possible_sale_outranks_every_other_stop`, one case per stop path,
  and `test_pre_sale_dashboard_failure_still_stops_cleanly`, which keeps the
  overlay fix's stop unchanged when no sale is pending.

Every other test from both branches is unchanged.

## F491 — VERIFIED — An error after the sale submission is never retried

Agent C's recheck of the overlay fix (P1) found that an exception after the
PROSES PENJUALAN click, other than a failed puzzle, went to the general
retry. If recovery then failed, the customer kept no row, its open event was
cleared, and a later run could submit the sale again. This is the second
technical case left open in F482.

Commit `5939397` treats any exception once `sale_submission_started` is set,
except `PuzzleSolveFailedError`, as an unconfirmed sale. Examples are a
puzzle-service error, session expiry, empty stock, or the click itself
failing. `_record_interrupted_sale` writes the error row with the
`sale_unconfirmed` marker and reason `sale_interrupted`, keeps the open event,
captures the `transaction_unconfirmed` screenshot, and stops the operator as
`needs_review`. The flag is set just before the click, so a click that fails
after reaching the shop is covered too. A failed puzzle keeps its existing
terminal `failed_puzzle_solve` path; changing it is a separate owner decision.

Test changes:

- `test_puzzle_result_of_an_earlier_attempt_is_not_reported_later` became
  `test_error_after_an_unsolved_puzzle_is_an_unconfirmed_sale_not_a_retry`.
  The retried attempt it relied on no longer happens. It still checks that the
  row is not filed as a failed puzzle.
- New: `test_error_after_sale_submission_is_never_retried` (click, puzzle
  error, session expiry, empty stock),
  `test_error_after_sale_submission_on_a_blocked_dashboard_stops_for_review`,
  and the real-journal `test_error_after_sale_submission_stays_open_and_stops_the_operator`.
- New for C's untested guards: M11
  (`test_error_escaping_a_customer_on_a_blocked_dashboard_stops_cleanly`) and
  M14 (`test_recovery_failure_after_sale_submission_is_not_a_pre_sale_failure`,
  plus its pre-sale counterpart).

Mutations, each restored afterwards. All were caught with exit 1:

| Mutation | Failed tests |
| --- | --- |
| No post-submission rule (old retry) | 7 |
| Post-submission rule also takes failed puzzles | 3 |
| Interrupted sale not marked unconfirmed | 7 |
| After-customer review check removed | 7 |
| Outer-handler recovery unguarded (C's M11) | 1 |
| `sale_submission_started` re-raise removed (C's M14) | 1 |
| Naive merge: dashboard branch without the review check | 4 |
| Customer-dashboard-failure branch without the check | 1 |
| Out-of-stock branch without the check | 1 |
| Generic branch without the check | 4 |

## F492 — VERIFIED — Combined verification on f0da2a8

Ruff format and lint passed, and mypy found no issues in 341 source files.
The focused files and the default suite ran with a scratch `LOCALAPPDATA`,
`PYTHON_DOTENV_DISABLED=1` and separate `--basetemp` paths, one suite at a
time.

| Run | Result |
| --- | --- |
| Default suite, `forge` `e490787` | 1,668 passed, 108 skipped |
| Default suite, `32978ec` | 1,705 passed, 108 skipped |
| Comparison by test ID | 38 added, 1 vanished (the renamed puzzle test, F491), 0 changed outcomes, identical skips |

The overlay test renamed in F490 was never on `forge`, so it does not appear
as vanished. After `32978ec` only `tests/harness/evidence.py` changed, and the
default suite does not collect `tests/harness`.

The cluster turn used `127.0.0.1:55432`, with the data directory, port,
cluster name `taskbot_phase1` and PostgreSQL 18 checked before any run. All
twelve gates passed on `f0da2a8`. Each gate log records that commit:

- dummy-shop cases `after_confirm`, `after_commit`, `journal_order`,
  `unclear` and `close`;
- recovery replays `after_confirm`, `after_commit`, `journal_order`,
  `remote_only` and `after_begin`;
- the opt-in PostgreSQL contracts: 108 tests in five modules, no failures,
  covering every default-suite skip;
- the blocking external golden master: seven pairs, 56 business-file
  comparisons and seven raw checks.

The first pass on `32978ec` failed the `unclear` case. That case submits a
sale whose result never appears. It now correctly ends with the account
`needs_review` (aggregate `failed`), an error row marked `sale_unconfirmed`,
one open event and no database delivery. The harness still expected the old
`completed_with_errors` run and an empty journal. The gates on `35dabfa` had
not included `unclear`. Commits `2ddf849` and `f0da2a8` update only that
case's expectation in `tests/harness/evidence.py`, and the check stays strict.
The case must have the marker, the review status, exactly one open event
(`ready=0`) for its customer, and no database event records, checked with the
existing `before_database_delivery` mode. Every other case is unchanged.

The 31 `taskbot` databases were identical by name and OID before and after
the turn. That includes the five known disposable databases and 23 other
`taskbot_quota_test_db3_*` databases of unverified ownership, which were left
alone. A gate pass I interrupted to correct its log path left one database it
had created, `taskbot_quota_test_2abc3eb1b68c`. It was absent from the earlier
inventories, and I dropped it. Fast shutdown exited 0, `pg_ctl status`
returned 3, `pg_isready` returned 2, and no postmaster PID file or listener
remained. The evidence is under
`%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/safety-fixes-f0da2a8-20261203-195017`.
The console output is in `gates-console.out`.

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked python -m pytest --basetemp <scratch> --junitxml <xml> -q   # e490787 and 32978ec, one at a time
uv run --locked python scripts/compare_junit.py <base.xml> <candidate.xml>
foreach ($case in 'after_confirm', 'after_commit', 'journal_order', 'unclear', 'close') {
    & ./tests/harness/run.ps1 -Case $case -Artifact "$evidence/harness-$case"
}
foreach ($case in 'after_confirm', 'after_commit', 'journal_order', 'remote_only', 'after_begin') {
    & ./tests/harness/replay_external.ps1 -Mode recovery -Case $case -Output "$evidence/replay-$case"
}
& ./tests/harness/replay_external.ps1 -Mode postgres -Output "$evidence/postgres"
& ./tests/harness/replay_external.ps1 -Mode golden -Output "$evidence/golden"
```
