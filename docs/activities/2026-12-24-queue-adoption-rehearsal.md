# Independent queue replay and adoption rehearsal, 2026-12-24

[Issue #20](https://github.com/refido/TaskBot/issues/20) (W23). Branch `test/queue-adoption-rehearsal` from `forge`
`207bd25`. Everything ran on private PostgreSQL servers with synthetic rows. Nothing touched the real shop, a real
database, a real dotenv file or the shared test server.

**Status:** the replay passes in a clean clone, and backup, restore and rollback are rehearsed. **Nothing is adopted.**
The owner asked for this rehearsal to consider an adoption later (DEC-106) and has not said yes or no
([Database Q30](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-q30--adopsi-skema-dan-penulis-ternormalisasi)).

## Answer in short

| Question | Answer |
| --- | --- |
| Do the tracked examples give the expected order elsewhere? | Yes, all six queues, from a new clone, a new Python environment and a new server on this PC. **Not yet on a second PC** |
| Can a backup be restored? | Yes, every row, table right and object. A new server also needs the logins, which the backup does not hold ([F840](#f840--verified--a-database-backup-alone-cannot-be-restored-on-a-new-server)) |
| Can an adoption be undone? | Before the first sale, with the existing undo. After it, only with a copy back first ([F837](#f837--verified--the-undo-alone-loses-the-sales-made-after-an-adoption)) |
| Is TaskBot ready for an adoption? | **No.** Its queue would offer today's customers again ([F838](#f838--verified--after-an-adoption-the-queue-offers-todays-customers-again)), and [five more things](#what-an-adoption-still-needs) are missing |
| Should it be adopted now? | My advice is no. Nothing that is planned needs it. The three-month rule was built without it (DEC-097) |

## Run it again

Needs Windows in WIB, PostgreSQL 18 programs, and ports 55432 and 55433 free. Start between 01:00 and 23:40. It takes
about three minutes. Use a clean clone without a dotenv file.

```powershell
uv sync --locked
uv run --locked python tests/harness/adoption_rehearsal.py "$env:TEMP\adoption-rehearsal"
```

The folder must not exist yet. Afterwards it holds `summary.json` with every claim, the server logs and the test
results. The servers, backups and passwords are deleted.

**The target is checked before every use.** The program makes its own server, and refuses port 5432, a port in use, a
database that is not on its list, and a server with another identity, data folder, address or version. Port 55432 and
the name `taskbot_phase1` are needed because migration 003 and the normalized writer refuse everything else.

## The replay

| Read from | Same day | Ordinary | Month start | Later in the month | Restart after C | Outside |
| --- | --- | --- | --- | --- | --- | --- |
| Expected ([DB1](2026-11-26-db1-owner-decisions.md)) | CEF | CABEF | CABDEF | CABEFD | ABDEF | G |
| Today's tables, restored database, normalized copy | Same | Same | Same | Same | Same | Same |

The program reads the customers and the expected order from the
[tracked example](../../db_query/examples/db1-customer-queue-example.sql) and asks TaskBot's own queue query for the
order. All 403 tests in the 13 tracked files about the queue also passed, with none skipped.

## Backup, restore and rollback

| Step | Result | Time |
| --- | --- | --- |
| Backup | Complete | 0.85 s |
| Restore into an empty database | Every row and schema line is the same, with the rights on every table | 1.25 s |
| Adopt (migration 003) | The old tables stay as they were, and both operators' 14 columns read the same | 2.92 s |
| Copy back | The old tables get the new sales, or nothing changes | 1.42 s |
| Undo | The database is as if it had never adopted | 0.34 s |

Times are the median of five runs with 10,000 customers per operator, on this PC, with nothing else on the server.

**Three ways back after a day with six sales:**

| Way back | Quota | Receipts | Use it |
| --- | --- | --- | --- |
| Undo alone | **5 missing** | Kept, so a new delivery does not repair it | Only before the first sale |
| Backup from before the adoption | 0 missing after `sync-report` read all three reports | **6 lost**, and a finished batch customer is waiting again | Last resort |
| **Copy back, then undo** | Correct | Kept | The recommended way |

The copy back is part of the rehearsal program, not a migration. It works in one transaction, and refuses when anything
wrote to the old tables since the copy.

### Cases that must fail

| Case | Result |
| --- | --- |
| Backup with its end missing | Restore fails, and the database stays empty |
| Restore into a database with tables, second copy, or a database outside 003's list | Refused, nothing changed |
| Undo with an unknown object in the schema | Refused, nothing changed |
| Copy back after the old writer also sold, or with an error just before the commit | Refused, nothing changed |
| Normalized writer: error before the commit, a customer of the other operator, a customer of both | Refused, nothing stored |
| Every sale delivered twice more | Counted once |
| One changed quota, one lost receipt or one microsecond in the restored rows | The comparison finds it |

**The rehearsal itself can fail.** Four deliberate faults were put in a clone, one at a time: 003 dropping the
microseconds, an undo that also changes an old column, a writer that ignores the owner, and a copy back that forgets
the time of the last sale, with its own check switched off. Each stopped the program at the claim that names it.

## What an adoption still needs

1. **Its own reviewed migration, undo and copy back.** 003 and the normalized writer refuse every real database on purpose.
2. **Every reader moved in the same change**: the queue and its preview, the three-month rule, customer lists,
   deduplication, report re-sync and the correction of a sale all read or write `public."OPERATOR_1"` and `"OPERATOR_2"`.
3. **An owner for every customer who is in both tables.** The normalized writer refuses a confirmed sale to such a customer.
4. **Rights for the API, preview and writer logins.** 003 grants none.
5. **Rekap settlement.** It refuses the normalized writer (`report_syncer.py`).
6. **Monthly limits.** `customer_month` counts sales but no limits, because only a sale has a receipt. The history of
   migration 010 does count them.

## Findings

### F837 · VERIFIED · The undo alone loses the sales made after an adoption

The undo of 003 drops the new tables without asking whether they hold newer sales. After one synthetic day it ran
without an error, and the old tables missed five quota units. The receipts stay in `public`, so TaskBot treats those sales
as delivered and does not add them again. **Open** until an adoption has its own undo. No real database is affected,
because 003 runs on the rehearsal server only.

### F838 · VERIFIED · After an adoption the queue offers today's customers again

The normalized writer stores results in the new tables, and TaskBot's queue still reads the old ones. After the same
day the queue offered four customers of Operator 1 who had already been handled. With today's writer it offered none.
**Open** for an adoption. Today's TaskBot does not use the normalized writer.

### F839 · VERIFIED · The backup check in two guides accepted a damaged backup

The guides for [Recovery](../guides/recovery-activation.md) and the [three-month rule](../guides/three-month-rule.md)
checked a backup with `pg_restore --list`, which reads only the table of contents. A backup cut in half passed.
**Closed:** both now read the whole file with `pg_restore --file=NUL`, which changes no database. In Windows PowerShell 5.1
the corrected lines accept a whole backup and stop at one that lacks its end or its second half. This matters now,
because the backup before migration 010 is the owner's next step.

### F840 · VERIFIED · A database backup alone cannot be restored on a new server

`pg_dump` leaves out the logins, so the restore stops at the first right for a login that does not exist. With
`pg_dumpall --roles-only` loaded first, everything came back and the read-only login worked with its old password. That
file holds password hashes, so it belongs in the same private folder as the backup. **Open:** no guide describes moving to
a new PC. On the same server the logins still exist.

On any server a restore also leaves out the API login's own right to connect to the database, until the grant of migration
004 runs again. PostgreSQL lets every login connect by default, so this matters only where that default was removed.

## Not proven

- **A second PC or another developer.** The clone, environment and server were new. The PC, the PostgreSQL programs and the
  package cache were not.
- **The real database.** Its schema was not compared with the export, and its clock was not checked. Both were open before.
- **Two writers at once.** [DB4](2026-11-27-db4-writer-recovery-rehearsal.md) showed it on 27 November. It was not repeated.
- **Other times.** They hold for this PC and for synthetic rows.

## Evidence

| Check | Code | Result |
| --- | --- | --- |
| Rehearsal in a new clone, `clean: true` | `38e7657` | 54 claims hold, 403 queue tests passed, 3 min 17 s |
| Unit and harness tests, in three parts | `38e7657` | 3,618 passed, 4 skipped because they need the Windows right to make symlinks |
| Four deliberate faults, one run each without the 403 tests | `38e7657` plus one fault | All four stopped at the right claim |
| Corrected guide lines in Windows PowerShell 5.1 | This change | Whole backup accepted, two damaged ones refused |
| Ruff and mypy on the whole repository | `38e7657` | Clean |

No product code changed, so the golden master and the other tests did not run again.
