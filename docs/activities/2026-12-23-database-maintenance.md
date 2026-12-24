# Database maintenance through the API, worker and GUI, 2026-12-23

Branch `feature/database-maintenance` from local `forge` `28bd9b6`. This is parity package
[P6](../plans/2026-12-06-plan-cli-api-gui-parity.md) with step I1, the shared queue for maintenance
jobs. The owner approved it as Parity Q11. Decision: DEC-099.

**Not operational.** It is off by default, and migration 011 is not installed in the owner's
database. Everything below ran on synthetic rows, disposable databases, a loopback API and the dummy
shop. No maintenance ran in the real environment.

## What the owner gets

| Request | In the GUI | What it changes |
| --- | --- | --- |
| Create the missing operator tables | **Settings** > **Administration** > **Initialize tables** | Only `OPERATOR_1` and `OPERATOR_2`, only where they are missing, only in the database already in use |
| Synchronize a finished run's report again | A finished run > **Re-sync report** | Only that operator's recorded table and the monthly history |

Both show a review first, and both can be cancelled while they wait. How to use them and turn them
on is in the
[API guide](../guides/operator-api-guide.md#create-operator-tables-and-synchronize-a-report-again).

Creating a database, changing an old table, resetting quotas and reading any other file stay with
`scripts/db_management.py`.

## How it works

**The API asks, the worker does.** The API checks the request and queues it. It accepts no path,
table, database or upload: the run's own record names the report, and the operator's record names the
table. The worker does one request before each claim of a run, so a run queue that never empties
cannot starve maintenance, and maintenance cannot starve the runs.

**One queue for later packages (I1).** `taskbot_app.maintenance_job` (migration 011) and
[maintenance_jobs.py](../../src/controllers/maintenance_jobs.py) hold the rules that every kind
shares:

| Rule | Reason |
| --- | --- |
| The same `Idempotency-Key` returns the same job, also after a restart. With another body it is refused | A lost answer never starts a second job |
| One open job per run | Two equal requests cannot overlap |
| A job that a dead worker left is `interrupted` and never repeated by itself | Nobody knows how far it came |
| The result is stored in the same transaction as the work | There is no work without its result, and no result without its work |
| A waiting job lets the others pass, and gives up after ten tries. A job that nobody starts expires after 12 hours | One stuck request blocks nothing |
| Each side has its own switch. With the worker's switch off, the job is refused and does not run | The API alone cannot start work |
| The API's login may only ask and cancel, through functions. It cannot write a result | The limit is in the database, not only in the code |
| Without migration 011, or when the queue fails, it rests and the runs go on | Maintenance never ends the sales |

`session_export` and `rekap_capture` (P10 and P11) already have their rules in the table, but no
handler. The worker leaves those jobs alone. The older tables for deduplication, recovery and
correction stay as they are.

### When a row is stored

A report is only a copy of what a run saw. The database also knows receipts, voids, corrections and
deduplicated customers. **In doubt, the quota never goes up.**

| What the database knows about a sale | Result |
| --- | --- |
| Nothing at all | Added, quota +1 in the sale's own month |
| Its receipt, also a voided one, or its exact sale time | `unchanged` |
| Something close or newer: a receipt or sale from five minutes before the attempt or later, or a newer status | `held` |
| The customer was deduplicated after the sale | `held` |
| The customer's row was deleted, and a receipt or the monthly history still names the customer | `held`, also for an older status. The row is never rebuilt from a report |
| The monthly history of **either** operator table has a sale without a receipt in that month, and the customer's row there no longer shows such a sale | `held`. It can be this very sale |
| An earlier synchronization already added a sale of this report | `held` |
| A Rekap or owner decision about the row | Follows the decision, never the old report |
| Rekap contradicted the sale, and the report does not say so | `held`. The decision is also stored beside the journal |

A status that is not a sale is held too when the customer has a row only in the other operator table:
deduplication may have left the customer there on purpose.

An added sale gets no invented receipt or delivery ID. The ordinary sync writes it and the monthly
history remembers it as a sale without a receipt. That is the only trace that survives when the row
and its archive are gone, so **migration 010 is required** and without it nothing is stored.

### When the whole request is refused

- The report has masked numbers. Different customers can share the visible digits.
- The report **or its corrections** changed after the request, or the summary counts more corrections
  than the file holds.
- The report's `summary.json` is missing, damaged, too large or of another run. TaskBot writes it
  before the first row, and it names the corrections. Without it, a missing correction file does not
  prove that nothing was corrected.
- The other operator table exists but has an old layout, so nobody can see what it knows.
- Another operator table already has an outcome of this report with exactly the same time.
- The report belongs to another run or operator, is over 32 MiB, or is behind a link or junction. The
  same goes for the summary and the corrections beside it.
- The operator has a run, an unfinished sale or a busy journal, or moved to another table.
- The work takes more than 30 seconds.

The worker holds the operator's journal lease and a lock on the table, so no run, delivery, recovery
or command-line sync can change the evidence between the check and the change.

**Added later on 2026-12-23.** The worker now also looks into the other quota journals on the PC, and
only one report is synchronized at a time. An open sale in a journal of older settings holds its
customer's missing sale. [Why, and in which order](2026-12-23-sync-report-command.md#how-it-works)

## Counter-examples from Agent A

| Case | Result |
| --- | --- |
| **A correction that existed at the request is lost or changed before the work** | Real in the first version, whose fingerprint covered only `items.jsonl`. A sale that was already corrected could come back. The fingerprint now covers both, and a file that was missing before the request is noticed through the summary |
| The operator was moved to another table **before** the request | The API locks the table once an operator has a run, and the `.env` import refuses a mismatch. Only manual SQL can move it. If the other table has an exact trace of the report, the whole request is now refused. A trace that is not exact holds its row |
| A synchronized sale is sent again with a new key, after two newer sales, a void, a deduplication, a purged archive or a later skip | Never counted again. Quota and monthly history stay byte for byte the same |
| Creating tables writes to another table | No. A test compares a hash of every table before and after both requests |
| The statement limit is not a limit for the whole job, so a large report could block a stop | Real. There is now a limit of 30 seconds in total, and a stop is checked before every row. The transaction rolls back and the request waits for the next worker |

Agent A's review of `40d18bd` found two more. Both were real, and both are fixed:

| Case | Result |
| --- | --- |
| **A stored sale loses its row and its archive. An older skip then makes the row again, and the sale counts as new**, also with both rows in one report | Reproduced with real requests and PostgreSQL. A deleted row is no longer rebuilt, whatever the row in the report says. When another program made the row again, the monthly history holds the sale |
| The same when only the other operator table's history knows the sale | It was counted too. Both histories are now checked, each against its own table |
| **The summary is missing or damaged and the corrections are gone before the request** | It was treated as "nothing was corrected". The request is now refused with `report_unreadable` |

Legitimate new sales still come back: the lost sales of two reports in one month, a sale beside an
older sale in the other table, and a sale after a deduplication.

Measured on this PC: 1,000 rows in 2.5 seconds and 5,000 rows in 10.6, so about 14,000 rows fit.

## F826 · VERIFIED · The command-line sync can count a sale twice

`scripts/db_management.py sync-report` compares a sale only with the two sale times on the
customer's row. It reads no receipts and no deduplication archive. A private probe with synthetic
rows, on a disposable database:

| Before the command | Quota before | Quota after |
| --- | --- | --- |
| The sale was delivered, and its receipt time differs by five seconds from the report | 1 | **2** |
| Deduplication removed the customer's row on purpose | No row | **1** |
| The sale was voided | 0 | 0 |
| Two newer sales replaced its time | 3 | 3 |

This is older than P6, and P6 did not change it. **Closed later on 2026-12-23.** The owner answered
[Database Q29](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-q29--mengamankan-perintah-sync-report-yang-lama)
yes, and the command now follows the rules above ([change](2026-12-23-sync-report-command.md)).

## Verification

All with synthetic data on this PC: a loopback shop, a loopback API and disposable test databases
whose names were checked against the allow-list. The Python code is that of `18e81ec` and the GUI that
of `f6985dc`. The golden master and the harness ran on `d59ef92`. The later change touches only the
synchronization, which none of them uses and which is off by default.

| Check | Result |
| --- | --- |
| Red first | The tests for Agent A's cases failed before each fix: 11 failed and 86 passed on `b51c254`, then 15 failed and 100 passed on `40d18bd` |
| Synchronization, table creation and worker loop, `test_database_maintenance_postgres.py` and `test_maintenance_worker_postgres.py` | 125 passed: 119 and 6 |
| Operation matrix | Passed: 41 default and 22 switched operations |
| Full Python suite with PostgreSQL, in 55 parts, each with its own database | 5,177 passed, 4 skipped. The four need the Windows right to make symlinks. The count includes the 125 above |
| Golden master | PASS, 7 pairs, 56 business file comparisons |
| Harness | PASS: `api_direct`, `api_parity`, `api_db_settlement` and `api_input_settlement`. `api_direct` passed again on `18e81ec` |
| Deliberate mistakes | 88 of 88 caught: 71 in Python and 17 in the GUI. Examples are a report accepted after its corrections changed, a voided sale counted again, a history that is ignored for the other table, a damaged summary accepted, and a new key for a lost answer. Four were missed at first, so two Python tests were added and two GUI tests were extended |
| GUI | 429 passed. Format and clippy are clean for the default and `fixture` builds |
| `ruff format`, `ruff check`, `mypy` (440 files), Markdown lint | Clean |

Tests with a short time limit fail when 55 parts share the PC. In this run five did: one child process
with 20 seconds (`test_synthetic_page.py`), two waits of 100 ms for a modal (`test_fraud.py`) and Firefox
twice, which gets five seconds to close (`test_process_job.py`). The three files then passed whole, one
at a time: 1, 10 and 10. The run on `d59ef92` had seven failures, each at a short time limit too, and
all passed under a light load. A first harness round beside that run timed out as well. It is not
counted, and the four cases above ran one at a time.

Three tests that read the archived golden folders ran on their own, because the scratch profile has no
archive. The 5,177 include them.

The self-review found one more fault in the GUI. When the answer to a request was lost and the API's
switch then went off, the GUI said "Nothing was changed" and forgot the key, although the worker could
still do the work. It now says that it cannot tell and keeps the key.

Synthetic images of the GUI were checked in the light and dark theme and at a narrow width: the
review, waiting, finished, refused, switched off and lost-answer states. Nobody has looked at it on a
real screen.

## Limits

- **A held sale can leave the quota too low.** The owner checks it in Rekap Penjualan. TaskBot does
  not say which rows were held, only how many, so no customer number leaves the worker.
- **Synchronize the oldest report first.** A newer status or sale holds the older sales. A report that
  already added a sale never adds another one.
- **Two cases leave no trace.** A sale that somebody synchronized by hand before migration 010, and
  whose row somebody then deleted, looks new. So does a hand-synchronized sale whose row and archive
  were removed by SQL, when the old command then stored another sale of the same month. The second one
  needed the old `sync-report`, which [no longer does that](2026-12-23-sync-report-command.md). Only raw
  SQL or an older TaskBot version can still cause it. The new request alone cannot cause either.
- **Only complete numbers.** With `mask_nik` on, a report cannot be synchronized. That is not a reason
  to turn masking off.
- An added sale has no receipt, so `void-sale` cannot remove it.
- After a new operator table is created, the owner repeats `grant_access`. Until then the API cannot
  read that table.
- No run starts while a synchronization works, for at most about half a minute.
- There are no commands for this in the terminal client.
- **Rollback.** Set the switch to 0 for the API and the worker, or return to `28bd9b6`. Older code
  ignores the new table. The
  [undo script](../../db_query/migrations/011-maintenance-jobs.undo.sql) also removes the history of
  requests.
