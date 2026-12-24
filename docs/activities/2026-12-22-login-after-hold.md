# One login after a held sale, 2026-12-22

Branch `feature/hold-relogin-once` from `forge` `2dbc4cb`. The owner answered
[Rekap pilot Q4](../plans/2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q4--continue-after-the-shop-signs-out)
yes, as the default (DEC-094). This follows the
[diagnosis of the stops](2026-12-22-recovery-continuation.md). Nothing ran against the real
shop, the real database or the real journal.

## What changed

Before, an operator stopped for review when the shop session was lost after an uncertain
sale. Now a run with `TASKBOT_QUOTA_DEFERRED_EVENTS=1`:

1. stores the uncertain sale as a hold;
2. waits for the usual login delay of at least two minutes and logs in **once**, on the
   same page and with the same account;
3. goes on with the next customer. The held customer is never opened or sold again.

It applies to every run that `AccountRunner` starts: batch, input, database mode and the
command line. There is no switch. With `TASKBOT_QUOTA_DEFERRED_EVENTS=0` nothing changes.

| Uncertain sale | Session loss seen | Before | Now |
| --- | --- | --- | --- |
| Confirmation timeout | By the health check or on return to the dashboard | Stop | Hold, one login, next customer |
| Click or puzzle interrupted by the login page | `SessionExpiredError` | Login, then stop | Hold, one login, next customer |
| Completed off the receipt route | On return to the dashboard | Login before the hold, no limit | Hold, one login, next customer |
| Any other unconfirmed result | Any | Stop | Stop |

The second row goes beyond the confirmation timeout. A sign-out at the click is the same
case that the owner's question describes: the shop session is lost and the sale is
uncertain. An interrupted sale without a sign-out still stops the operator.

## When it still stops for review

- The hold could not be stored. There is no login then.
- The shop also showed another problem, such as throttling, a server error or a closed
  page. There is no login then. The run shows that problem as its stop cause.
- The login failed, or the shop is not fit after it.
- The profile name is not the one from the start of the run, or it could not be read at
  either login. The stop cause is `shop_health_unavailable`.
- The session is lost again after another uncertain sale in the same run.
- 2 holds in a row or 3 in total. The login does not reset either count.
- The owner asks to stop. The wait asks every second, and TaskBot asks again just before it
  enters the credentials and after the login.

When no customer follows a confirmation timeout, there is no login, as before. An
interrupted or off-receipt sale still logs in at the end of the run, within the limit of
one. It already did, and the Rekap check after the run needs that session. The Rekap check
itself never logs in (DEC-078).

The log event `transaction.hold_login` records `started`, `succeeded`, `failed`,
`account_unverified`, `shop_unfit` or `stopped_by_owner`, without customer data or names.

## Not changed

Logins before a sale keep their own limits. Rekap pilot Q5 and Q6 stay open: an open hold
still blocks the operator's next run, and automatic no-sale stays off.

## Tests

| Case | Change |
| --- | --- |
| `test_actual_timeout_health_veto_stops_and_counts_the_stopping_event`, cases `shop_signed_out-None` and `None-SessionExpiredError` | **Replaced** because DEC-094 changes the result. Continuing is asserted by `test_a_signed_out_hold_is_stored_then_one_login_serves_the_next_customer`. The stop with `shop_signed_out`, one sale, one event and `needs_review` is asserted by `test_a_login_that_proves_too_little_stops_before_the_next_customer` and `test_a_second_sign_out_in_the_run_never_logs_in_again`. That no login repeats the sale is asserted in all three |
| `FakeSessionRecoveryService` | Gains `recover_dashboard_without_login`, which counts like the recovery it stands in for |

`test_a_sign_out_at_the_sale_logs_in_once_and_goes_on` runs the real browser, journal,
reader and settlement against the loopback shop, which ends the session at the sale. The
run submits once and logs in again once, and its own Rekap check settles the held sale.

## Open risk

If the real shop does not show the profile name at login, the run cannot prove the account
and stops as before. `account_unverified` in the log then names the reason.

## Verification

On `c2696eb`, with synthetic records, `PYTHON_DOTENV_DISABLED=1` for the database runs, and
no `.env` file in the worktree or above it. Later commits on the branch change documents and one capture test (F808) only.

| Check | Result |
| --- | --- |
| `ruff format --check`, `ruff check`, `mypy .` | Clean, 413 files |
| Full suite without a database, in six parallel parts | 4396 passed, 263 skipped, 1 failed (F808, also on the base; fixed below) |
| Six PostgreSQL contract files, each on its own disposable database | 71 passed |
| Harness `api_db_settlement`, `api_input_settlement` | Both PASS |
| Golden master, `replay_external.ps1 -Mode golden` | PASS, 7 pairs, 56 business file comparisons |
| 11 mutations of the new rules, one at a time | Each failed at least one test |

### F808 · VERIFIED · One capture test races its own deadline

`test_report_click_timeout_recovers_after_delayed_render` gives a real click 750 ms. That time
also covered Playwright's wait for a visible, enabled and stable button. When the wait used it
up, no click was sent, and the capture tool correctly reported `click_error` instead of
`click_error_after_route_change`.

- **Before the fix.** The capture test files failed this one test in two of two runs on the
  branch, the second with no other test running. The file alone, base and branch in turn, failed
  one of seven runs on the base `2dbc4cb` and none of seven on the branch. The failure was the
  first run of the series. A cold browser start would explain that but is not proven.
- **Fix, `beb44ed`, test only.** The test first makes Playwright's trial click, which waits for a
  ready button and does not click. The real click keeps its 750 ms timeout. Every assertion, the
  capture tool and its policy are unchanged.
- **Shown in private copies.** With a button that needs 2 seconds to settle, the old test fails and
  the new one passes. The new test fails when the recovery after the route change is removed, and
  when the tool no longer recognizes the route change.
- **After the fix.** The same capture test files, in one process on `beb44ed` with no other test
  running, passed 38 of 38.
