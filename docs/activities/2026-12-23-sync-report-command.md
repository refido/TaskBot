# The sync-report command follows the evidence, 2026-12-23

Branch `fix/sync-report-evidence` from local `forge` `edac75f`. The owner answered two questions on
2026-12-23:

- [Database Q29](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-q29--mengamankan-perintah-sync-report-yang-lama):
  "Ya, amankan CLI juga". This note covers that work. Decision: DEC-102.
- [Database Q27](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-q27--pengisian-mundur-riwayat-bulanan-sebelum-arsip-1-januari):
  "Tidak, hitung dari bulan penuh setelah pemasangan". Decision: DEC-101. The monthly history already
  works that way, so no code changed. There is no command that fills in earlier months, and no old
  report was opened.

Everything below ran on synthetic rows and disposable databases on this PC. The owner's database,
journals and reports were not touched. There is no new migration, switch, route or dependency.

## What the owner gets

`uv run --locked python -m scripts.db_management sync-report <report>` no longer counts a sale twice
([F826](2026-12-23-database-maintenance.md#f826--verified--the-command-line-sync-can-count-a-sale-twice)
is closed). It uses the same rules as **Re-sync report** in the GUI.

| Before the command | Old result | New result |
| --- | --- | --- |
| The receipt has an earlier time than the report | Quota +1 again | Held |
| Deduplication removed the customer's row | The row came back | Held |
| A sale of an earlier month | It used **this** month's quota | Added in its own month |
| Somebody deleted the row, and another sale of the month followed | Counted again | Held |
| The other operator's table has the outcome | Counted there too | The report is refused |
| Rekap contradicted the sale | Counted | Held |
| A lost sale without any trace | Added | Added |
| A newer status | Stored | Stored |

The old results were measured on the old code with synthetic rows. The third line is a second fault of
the old command, which the red tests of this work found.

**The command still prints its first line as before.** Two things are new: a line with `sales_added`,
`unchanged` and `held`, and an explanation when rows were held. A finished synchronization ends with
exit code 0, also with held rows. A refused report stores nothing, says why and ends with 1.

**Re-sync report changed too, in one point.** Agent A asked for it in the review: the worker now looks
into every quota journal on the PC, as the command does. Before, it read only the journal of the
current settings.

**Until migration 010 is installed, the command adds no sale.** Without the monthly history nothing
remembers such a sale once its row is gone, so it could count again later. Statuses are still
stored, and the command says so.

## How it works

| Module | Its part |
| --- | --- |
| [report_resync.py](../../src/database/report_resync.py) | The rules of P6 for one row. New: `read_saved_report` reads a file that the owner names |
| [manual_report_sync.py](../../src/database/manual_report_sync.py) | `sync_saved_report`: file, leases, locks and one transaction |
| [settled_journal.py](../../src/database/quota_delivery/settled_journal.py) | The lease on a journal with nothing open, moved out of the worker's code, which now shares it. New: `journal_traces` looks into every journal of this Windows account |
| [db_management.py](../../scripts/db_management.py) | The command, its texts and exit codes |

The order is fixed, and the worker's **Re-sync report** has the same one:

1. Read the file and take the operator's journal lease. An open sale in this journal refuses the
   report.
2. Look into every quota journal of this Windows account, read-only and without a lease.
3. Read the file, its corrections and its summary again. Any difference refuses the report, also when
   only the `summary.json` appeared or disappeared. The worker compares with the time of the request.
4. Take three database locks: the shared one against deduplication, one that lets a single report
   synchronization work at a time, and the one on the table that is written.
5. Look for traces, then store. Everything is one transaction, so an error stores nothing.

**Why every journal is read.** A journal's folder name hides its operator, table and database. When a
report's operator is not configured any more, had another table, or used another name for the
database host, no setting leads to its journal.

| In another journal | Result |
| --- | --- |
| An open sale of a customer in the report | Only this customer's missing sale is held |
| A sale that Rekap contradicted | Held |
| An open sale of somebody else, also of a run that sells just now | Nothing is held |
| The journal, or the customer of a sale in it, cannot be read | Every missing sale is held. Statuses are stored |

**Why this order.** A run or a recovery can change its journal at any moment. A sale leaves its journal
only after the database has it, and a decision against it reaches the report or the store beside the
journal first. So a sale that is gone in step 2 is known in step 2, 3 or 5.

**The look counts for the worker's 30 seconds.** The limit and a stop are checked before every journal
and while the worker looks again. Measured on this PC: 0.25 seconds for 100 journals and
0.7 for 300.

**Why one synchronization at a time.** Each one reads all operator tables but locks only its own, so
the runs of the other operators go on. Two commands for one old report, into `OPERATOR_1` and
`OPERATOR_2`, could therefore each miss the sale that the other was adding. The worker's **Re-sync
report** takes the same lock. Runs and deliveries never take it.

### What stays compatible

| Use | Result |
| --- | --- |
| `items.jsonl`, `items.csv` and `items_snapshot.json` | All three work, and replaying one as another changes nothing |
| `--table` | Still replaces the report's operator. The journals of both operators must be settled |
| A third numbered operator | Works. Its table is also checked for traces |
| A database without the API's schema | Works |
| A run without the database, so without a journal | Works. That is the command's main use |
| An old or hand-made file with `NIK` and `UPDATED_TIME` | Statuses are stored. A sale is held, because the file does not prove when the attempt began |
| A copy without its `summary.json` | Statuses are stored. A missing sale is held, because nobody knows what was corrected |

### What is refused as a whole

An unreadable or damaged report or summary, a link, masked numbers, rows of several runs or
operators, a report that changes meanwhile, a running run of the operator, an open sale or a busy
journal, a running deduplication, a table that another program holds for ten seconds, and missing
rights. Each has its own text without any customer number.

## Counter-examples that were tried

| Case | Result |
| --- | --- |
| **A sale without a receipt, the row and its archive deleted, then another sale of the same month, then the first report again** | Both are held, in either order and in one report. This was the gap that P6 left to the old command |
| The row came back through a normal later sale, an older status or an older sale | The first sale is held |
| The row came back in the other table | Held there too, because both histories are read |
| Two real sales of one month in two reports | Both are added once |
| The same sale through the command, the API and the command again, also with a later sale between | Counted once |
| A voided sale, also when its receipt has another time | Stays voided |
| Only a receipt of the other table knows the sale, and that row is deleted | Held |
| A deleted row and a report with only a status | The row is not rebuilt |
| Somebody changes the end time in the report after its sale was stored | Held |
| A correction appears between the first reading and the lease | Refused |
| A decision that a crash kept out of the report | Held, because the store beside the journal is read as well |
| An open sale in the journal of the report's operator or of the chosen table's operator | Refused until it is settled |
| **The same for an operator that is not configured any more, had another table or another host name** (review by Agent A) | That customer's sale is held, and so is a contradicted sale. The other customers are stored |
| **Re-sync report after the database host got another name in the settings** (review by Agent A) | Reproduced: the worker added a sale that still waited in the old journal, and one that Rekap contradicted. Both are now held |
| A delivery or a decision in another journal, just before or just after the look | Counted once, or never when the decision was against it |
| Another operator's journal is written or created at this moment | Both look again for up to five seconds. The first version looked only once at a journal that was just being created, and held sales for no reason. The final suite found that |
| A write to another journal that does not end, or a damaged one | After five seconds the missing sales are held. When the worker's own limit or a stop comes first, it stores nothing |
| **Two commands for one old report, into two tables, at the same time** (review by Agent A) | Reproduced with two PostgreSQL transactions: both added the sale. Now the second one waits and is then refused. Another operator's delivery goes on meanwhile |
| The same with the command and the worker | The worker's request waits |
| **The `summary.json` appears or disappears between the two readings** (review by Agent A) | Reproduced: the sale went in although it could not be proven at first. Now refused in both directions |
| A journal on this PC that nobody can read | Every missing sale is held, and the command says so. Statuses are stored |
| The process fails after two of four rows | Nothing is stored, and a repeat adds all four |

A stricter rule was considered: hold every sale from before the monthly history began. It was not
taken. It would differ from **Re-sync report**, and the start time also moves when the owner pauses
the three-month rule.

## Verification

All with synthetic data on this PC: disposable test databases whose names were checked against the
allow-list, and a loopback shop for the golden master and the harness. The code is that of
`df427b1`. Agent A reviewed `0a02216` first and reproduced two faults, which `f950c1a` closes. The
shared look into the journals came with `1e7a66d` and `4ee1a1c`, and `df427b1` repairs what the full
suite found in it.

| Check | Result |
| --- | --- |
| Red first | The first 36 tests all failed on the old command. In 18 of them the stored data was wrong, for example a quota of 2 for one sale. The other 18 only missed the new output |
| The review's cases on the reviewed code | 20 of 23 new tests failed. The command added a sale that it could not prove at first, one sale in both tables, a sale that still waited in an unnamed journal, and a contradicted sale. Two of the 20 only missed new names in the code |
| **Re-sync report** after a new host name, on the reviewed code | Both new tests failed: a waiting sale and a contradicted one were added |
| A journal that is just being created, on `4ee1a1c` | The full suite failed once, in the test with two commands. A script then saw such a journal as unreadable in 64 readings during 205 looks, for at most 44 ms. Two new tests failed before the fix. Afterwards 89 looks had no wrong answer, and the two race tests passed twelve times in a row |
| The command, `test_sync_report_command_postgres.py` | 155 passed. Nearly all of them call the command's own `main` with the writer's login. One uses the files that the application's reporter writes |
| The command as its own process | `init`, a first and a repeated synchronization, both refusals and a copy without its summary behaved as described, without a customer number in the output |
| **Re-sync report** and the worker loop, `test_database_maintenance_postgres.py` and `test_maintenance_worker_postgres.py` | 139 passed |
| Deliberate mistakes | 55 of 55 caught before the review and 38 of 38 in the parts that changed since. Eight were missed at first. Three of them showed behaviour without a test, so tests were added: the journal of the second operator, twice, and the worker's lock on its own table |
| Full Python suite with PostgreSQL, 169 files in parts, each with its own database | 5,477 passed, 4 skipped. The four need the Windows right to make symlinks. 68 files ran on `df427b1`: every test that imports the last change, and every test that reads the source tree. The other results come from `4ee1a1c` (62 files) and `0a02216` (39 files), because no later change reaches those tests |
| Golden master | PASS, 7 pairs, 56 business file comparisons, on `df427b1` |
| Harness, one case at a time | PASS on `df427b1`: `api_direct`, `api_parity`, `api_db_settlement` and `api_input_settlement` |
| `ruff format`, `ruff check`, `mypy` (450 files), Markdown lint | Clean |

The GUI, the OpenAPI documents and the routes did not change, so no GUI check was repeated. The
operation matrix ran as part of the full suite.

## Limits

- **More rows are held than before.** The quota can then be too low. The command prints how many rows
  were held, not which. Compare them with Rekap Penjualan.
- **One case leaves no trace.** A sale that was synchronized by hand before migration 010, and whose
  row somebody then deleted, looks new. **Re-sync report** has the same limit. The second case that
  the P6 note lists now needs raw SQL or an older TaskBot version.
- **Synchronize the oldest report first.** A newer status or sale holds the older ones.
- An added sale has no receipt, so `void-sale` cannot remove it.
- The command has no time limit. While it works, no run of that operator starts, nobody else writes
  to that table and no other report is synchronized.
- **Journals are known only for this PC and this Windows account**, as for the runs. An open sale in a
  journal on another PC is not seen. A test shows this limit.
- **An open sale holds its customer, also when it is another attempt.** Settle it, then synchronize
  again. A journal of older settings opens only with the operator, table and database host name of its
  run.
- **Re-sync report adds sales of one report only once.** After it added another customer's sale, a held
  sale stays held at the next request, also when it was really lost. Compare Rekap Penjualan. A sale
  that still waited is counted by its own delivery.
- Neither path says which journal has the open sale. The command names the reason, **Re-sync report**
  only counts the held row.
- `OperatorDatabaseManager.sync_report_file` still exists as a library function without these checks.
  No command calls it. Tests use it to make the state that the old command left behind.
- **Rollback.** Return to `edac75f`. Nothing in the database has to change. The old command then
  counts twice again, so use **Re-sync report** instead.
