# The hold limit, the owner's Stop and a restart, end to end, 2026-12-24

Branch `test/hold-limit-rehearsal` from `forge` `1faf801`. This is package A1 of the
[current order](../handoff/2026-12-24-handoff.md#prioritas-berikutnya): the dummy-shop rehearsal that
[owner gate 5](../plans/2026-12-06-plan-rekap-settlement-continuation.md#owner-gates-and-supervised-pilots)
asks for before the supervised pilot of DEC-060.

Nothing ran against the real shop, the real database, real reports or a real dotenv file. There is no new
switch, migration, dependency or owner decision.

## Result

| Question | Answer |
| --- | --- |
| Does a run go on after one uncertain sale and stop at the second in a row? | Yes. The third customer is never opened |
| Is the owner's Stop something else than the limit? | Yes. It ends after one hold, with its own cause, and the worker leaves by itself |
| Does a waiting run stay out until the owner has answered? | Yes, across restarts, and with one of two answers still missing |
| Is anything sold twice, or does recovery sign in? | No, counted in the shop's own ledger |
| Did the rehearsal find a defect? | One, F831, fixed here |

## The two cases

Both are in [hold_cases.py](../../tests/harness/hold_cases.py) and run the real API, supervisor, worker, Firefox
and PostgreSQL. The [shop](../../tests/harness/hold_shop.py) is a loopback server with its own Rekap. Two answers
look the same to TaskBot, because the page shows no result: `late`, a sale that the shop took, and `absent`, one
that it never took. Any other submit is a real sale in the shop's ledger, also a repeated one.

```powershell
$verification = Join-Path $env:LOCALAPPDATA "TaskBot\phase1-pg18\verification"
foreach ($case in 'api_hold_limit', 'api_hold_stop') {
    $artifact = Join-Path $verification "$case-$(Get-Date -Format yyyyMMdd-HHmmss)"
    .\tests\harness\run.ps1 -Case $case -Artifact $artifact
}
```

They take about 160 and 95 seconds.

### `api_hold_limit`

| Step | Shop | Stored |
| --- | --- | --- |
| A batch of `late`, `absent`, `third` | One login, two submits. `third` is never looked up. The Rekap check then reads in the same session | `needs_review`, cause `consecutive_holds_limit`, 2 holds. No quota. `third` stays `pending` |
| A second run of the operator is queued, and one of another operator | Only the other operator sells | The run stays `queued` and names 2 open sales |
| The worker is killed while idle and started again | Only the other operator sells | Journal and holds are unchanged |
| The owner confirms `late` with the time from Rekap | **No request at all**, and no browser | Quota of `late` is 1, its hold is `sold`. The queued run now names 1 open sale |
| The other operator sells once more | Nothing from the waiting operator | The run still waits |
| The owner records no sale for `absent` | The waiting run starts by itself: one login, `absent` and `third` once each | Every customer has quota 1, the journal is empty, the batch is finished |
| One more restart, the same answers again and the same customers in a new batch | Nothing | The same two jobs answer. All three customers are left out |

### `api_hold_stop`

| Step | Shop | Stored |
| --- | --- | --- |
| The stop file is written during the second customer's sale | That sale is finished. The third customer is never looked up, and Rekap is not read | `needs_review`, cause `stopped_by_owner`, 1 hold. The other operator's queued run is not claimed |
| The worker ends | — | Exit code 0 and no process left, without a kill |
| Restart | Only the other operator sells | The operator with the hold waits for 1 sale |
| Stop while idle, and the owner answers while no worker runs | Nothing | The answer waits, and nothing else changes |
| Restart | The waiting run sells the third customer once | Quota 1 for each sale, journal empty, batch finished |

The stop file is the one that the launcher writes when the owner presses **Stop**. The button and the launcher
themselves have [their own cases](2026-12-21-lifecycle-gui-shutdown.md) and did not run here.

## F831 · VERIFIED · A batch with a customer whose sale was recorded as not sold failed

**What happened.** With Rekap settlement on, the intake of a batch asked every operator table for the status of
each customer whose no-sale was final (DEC-082). The API login may read only `"NIK"` there, by design. PostgreSQL
refused the question, and the API answered 500 for the **whole list**, also through run-all. Every later list
with that customer failed too.

**What it did not do.** Nothing was sold, stored or lost. The customer's own batch takes them back by itself
(DEC-083), so an owner meets this only when adding the customer to a new list. Whether it happened on the
owner's PC is not known.

**Why no test saw it.** The tests of this rule connected as the database superuser. The harness uses a login
with the documented rights.

**Fix.** The intake no longer asks for the status. A blocked status needs a row in an operator table, and the
intake already leaves out every customer with such a row, as `already_in_database`. The worker still asks for the
status, just before it takes a customer. No right was added. The regression test uses the API login's own rights:
`test_the_api_login_queues_a_customer_after_a_no_sale`.

## Changes to the harness

No assertion, limit or test ID changed, and nothing in the program exists only for a test.

- `entry.py` can leave the clock real, because the Rekap check compares with the shop's times. It passes
  `--stop-file` on, and accepts the browser setting that the Rekap check makes itself.
- `api_http.py` gives the API its recovery journals and its environment, as `api_server.py` does. Each optional
  feature still needs its own switch.
- `wait_for` can wait longer in one call. The 90 seconds of the other cases stay.

## What this does not prove

- The puzzle is replaced, and the shop is synthetic. W09, the first real held sale compared with Rekap, is open.
- The limit of 3 holds in total, a sign-out after a hold and a crash during a sale have tests of their own and
  are not part of these cases.
- The cases were not run across midnight or the end of a month.
- A detail with more than one page stays held, without a synthetic example (Q11, F829).

## Checks

With synthetic records and a scratch Windows profile. No dotenv file was read, and the API used its own free
port. Before every session and case the host and the database name were checked against the allow-list.

| Check | Code | Result |
| --- | --- | --- |
| **Whole suite in one session**, `pytest tests` on one database, with PostgreSQL and the archives | `e7bc949` | 5,766 tests: 5,762 passed, 4 skipped without the Windows right to make symbolic links, 0 failed, 22 subtests passed. The archives were unchanged |
| Both new cases | `71a2a81`, `e7bc949` | Passed on both |
| The other 25 API cases, `after_confirm`, `after_commit`, `journal_order`, `operator_01_first`, `operator_02_first`, one at a time | `e7bc949` | All 30 passed |
| Golden master | `e7bc949` | Passed: 7 pairs, 56 business file comparisons |
| The F831 test before the fix, on code from `1faf801` | not committed | Failed with the same PostgreSQL refusal as the harness |
| Its file and `test_settlement_normal_runs_postgres.py` after the fix | `2435b45` | 50 passed |
| Ruff format and check, mypy | `e7bc949` | Clean |

The commits from `e7bc949` to `a02300b` change documents only. The GUI did not change, so its tests did not run.

Afterwards the shop's eight customers got other synthetic numbers, from the set that the owner reviewed for the
public repository, in the same order. Both cases passed again, and the first, second, fourth and seventh errors
below still failed them.

### Deliberate errors

Each one was put alone into a private copy of `71a2a81`, and the case had to fail.

| Error | Caught by |
| --- | --- |
| The limit is 3 holds in a row | `api_hold_limit` |
| The worker claims a run although the operator has an open sale | `api_hold_limit` |
| A customer without a sale does not go back to the batch | `api_hold_limit` |
| The F831 fix is taken out | `api_hold_limit` |
| Recovery sends the shop one request (put into the harness) | `api_hold_limit` |
| A held customer is free in the batch again | `api_hold_stop`. `api_hold_limit` still passed, because the Rekap check of the same run also marks the customer as held |
| The run ignores the owner's Stop | `api_hold_stop` |
| The stop is not recorded as the owner's | `api_hold_stop` |
| The run still reads Rekap after the owner's Stop | `api_hold_stop` |
| The supervisor ignores the stop file | `api_hold_stop` |
