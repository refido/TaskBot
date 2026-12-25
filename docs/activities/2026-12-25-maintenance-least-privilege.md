# Maintenance with the smallest database rights, 2026-12-25

[Issue #23](https://github.com/refido/TaskBot/issues/23) (W22). Branch `test/maintenance-least-privilege` from `forge`
`31a2a04`. Everything ran on private PostgreSQL 18 servers with synthetic rows. Nothing touched the real shop, a real
database, its logins, a real dotenv file or the shared test server.

**Status:** every maintenance task passes with its smallest rights, and both read-only logins are refused for every write
to the database. **This work changed nothing in the real database.** A worker login that is no superuser is a proposal. It
is not approved and waits for the owner ([Database Q31](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-q31--login-worker-dengan-hak-terbatas)).

## Answer in short

| Question | Answer |
| --- | --- |
| Do preview, apply and restore of a deduplication work under a dedicated maintenance login? | **Apply and restore: yes**, through the real API and worker. **Preview:** the SQL script previews and applies under one such login. The API's preview refuses it on purpose, because `DB_PREVIEW_USER` must not be able to write |
| Is the read-only login refused for each write? | Yes, for all 24 writing tasks and all 34 owner steps, and nothing in the database changed. The same holds for a login that may read every table. The quota journal on the PC is not part of the database, and [one refused command changed it](#what-unchanged-covers) |
| Which other maintenance tasks exist, and what do they need? | [29 tasks](#the-tasks-and-their-smallest-rights) and [the owner's steps](#the-owners-own-steps) |
| Are the guides' grants enough for a worker that is no superuser? | **No.** They are enough for 3 of its 19 tasks ([F842](#f842--verified--the-guides-grants-are-not-enough-for-a-worker-that-is-no-superuser)). With [the proposal](#the-proposed-worker-login) all 19 pass |

This matters because the owner reported on 2026-12-15 that `DB_USER` was a superuser (DEC-087). Whether it still is was not
checked here. For a superuser every privilege check passes, so such a database cannot show what is missing.

## Run it again

Needs Windows, PostgreSQL 18 programs and port 55432 free. Do not start it between 00:00 and 02:00 on the first day of a
month. It takes about nine minutes. Use a checkout without a dotenv file.

```powershell
uv sync --locked
uv run --locked python tests/harness/maintenance_acceptance.py "$env:TEMP\maintenance-acceptance"
```

The folder must not exist yet. Afterwards it holds `summary.json` with every claim and every task's rights. The server,
the passwords and the logs are deleted. `--only recovery` checks only the tasks with that word. That is no acceptance.
If you stop the program by force, its server ends too, but delete the folder yourself.

**The target is checked before every use.** The program makes its own server, and refuses port 5432, a port in use, a
database that is not on its list, and a server with another name, address or port. A limited login must also be the
expected one and no superuser.

**How it decides:**

- **Enough:** the task did its work, and the server's log has no refusal (`42501`) for that database. TaskBot sometimes
  goes on after a refusal, so its own message is not enough.
- **Smallest:** when any single right is taken away, the server or TaskBot refuses something and names it. Time running
  out, or any other failure, is no proof.
- **Refused:** the read-only login tries the same prepared work first. Every row, table, function and right in the
  database is compared before and after. Then the task's own login does that work.

## The tasks and their smallest rights

Every login also needs `CONNECT` on the database and `USAGE` on the schemas of its tables. Rights are listed per table.
The guides' grants are narrower where they name columns. Tasks of the worker list what they need **besides** a started
worker, and the number counts everything.

| Task | Program | Login | Rights | Reads | Changes | Also |
| --- | --- | --- | --- | --- | --- | --- |
| Deduplication: preview | `GET /v1/deduplication/preview` | `DB_PREVIEW_USER` | 4 | `OPERATOR_1`, `OPERATOR_2` | - | - |
| Deduplication: plan and confirm | `POST /v1/deduplication/plans, .../confirm` | `DB_API_USER` | 12 | `batch_item`, `dedupe_job`, `dedupe_plan`, `operator`, `operator_credential`, `rekap_hold`, `run`, `runtime_setting` | INSERT: `dedupe_job`, `dedupe_plan` | - |
| Deduplication: cancel | `POST /v1/deduplication/jobs/{id}/cancel` | `DB_API_USER` | 4 | `dedupe_job` | - | EXECUTE: `cancel_dedupe_job` |
| Worker: start, batch retention and plan purge | `api_worker.py` | `DB_USER` | 20 | `batch_item`, `customer_batch`, `dedupe_job`, `maintenance_job`, `operator`, `operator_credential`, `recovery_job`, `run`, `runtime_setting` | UPDATE: `customer_batch`, `maintenance_job`, `recovery_job`, `run`, `runtime_setting`; DELETE: `batch_item`, `customer_batch` | EXECUTE: `expire_maintenance_jobs`, `purge_deduplication_plans` |
| Deduplication: apply | `api_worker.py` | `DB_USER` | 30 | `OPERATOR_1`, `OPERATOR_2`, `dedupe_plan`, `rekap_hold` | INSERT: `dedupe_archive`; UPDATE: `dedupe_job`, `operator`; DELETE: `OPERATOR_1`, `OPERATOR_2` | - |
| Deduplication: restore | `taskbot_app.restore_dedupe_row(...)` | maintenance login | 12 | `OPERATOR_1`, `OPERATOR_2`, `dedupe_archive` | INSERT: `OPERATOR_1`, `OPERATOR_2`; UPDATE: `OPERATOR_1`, `OPERATOR_2`, `dedupe_archive` | EXECUTE: `restore_dedupe_row` |
| Deduplication by hand: preview and apply | `db_query/maintenance/deduplicate.sql` | maintenance login | 7 | `OPERATOR_1`, `OPERATOR_2` | DELETE: `OPERATOR_1`, `OPERATOR_2` | TEMPORARY on the database |
| Create a missing operator table | `api_worker.py (POST /v1/database/init)` | `DB_USER` | 22 | - | - | CREATE on schema `public` |
| Synchronize a run's report again | `api_worker.py (POST /v1/runs/{id}/sync-report)` | `DB_USER` | 31 | `OPERATOR_1`, `OPERATOR_2`, `taskbot_customer_months`, `taskbot_quota_receipts` | INSERT: `OPERATOR_1`, `taskbot_customer_months`, `taskbot_month_recording`; UPDATE: `OPERATOR_1`, `taskbot_customer_months` | EXECUTE: `deduplicated_customers` |
| Recovery: deliver a recorded sale | `api_worker.py (POST /v1/recovery/events/{id}/drain)` | `DB_USER` | 29 | `OPERATOR_1`, `taskbot_quota_receipts`, `recovery_correction` | INSERT: `OPERATOR_1`, `taskbot_quota_receipts`; UPDATE: `OPERATOR_1`, `recovery_correction` | CREATE on schema `public` |
| Recovery: record a held sale as sold | `api_worker.py (POST /v1/recovery/events/{id}/confirmed)` | `DB_USER` | 32 | `OPERATOR_1`, `taskbot_quota_receipts`, `recovery_correction`, `rekap_hold` | INSERT: `OPERATOR_1`, `taskbot_quota_receipts`; UPDATE: `OPERATOR_1`, `batch_item`, `recovery_correction`, `rekap_hold` | CREATE on schema `public` |
| Recovery: record a held sale as not sold | `api_worker.py (POST /v1/recovery/events/{id}/corrections)` | `DB_USER` | 30 | `OPERATOR_1`, `OPERATOR_2`, `taskbot_quota_receipts`, `recovery_correction`, `rekap_hold` | UPDATE: `batch_item`, `recovery_correction`, `rekap_hold` | CREATE on schema `public` |
| Ask for maintenance, and cancel a request | `POST /v1/database/init, /v1/runs/{id}/sync-report, .../cancel` | `DB_API_USER` | 9 | `maintenance_job`, `operator`, `operator_credential`, `run` | INSERT: `maintenance_job` | EXECUTE: `cancel_maintenance_job`, `expire_maintenance_jobs` |
| Ask for a recovery decision | `POST /v1/recovery/events/{id}/confirmed` | `DB_API_USER` | 7 | `operator`, `operator_credential`, `recovery_job`, `run` | INSERT: `recovery_job` | - |
| Ask for a manual correction, and cancel it | `POST /v1/recovery/events/{id}/corrections, .../cancel` | `DB_API_USER` | 12 | `batch_item`, `operator`, `operator_credential`, `recovery_correction`, `recovery_job`, `rekap_hold`, `run` | INSERT: `recovery_correction`, `recovery_job` | EXECUTE: `cancel_recovery_correction` |
| Check the tables and reset last month's quotas | `scripts/db_management.py init` | `DB_USER` | 7 | `OPERATOR_1`, `OPERATOR_2` | UPDATE: `OPERATOR_1`, `OPERATOR_2` | CREATE on schema `public` |
| Synchronize a report file | `scripts/db_management.py sync-report` | `DB_USER` | 17 | `OPERATOR_1`, `OPERATOR_2`, `taskbot_customer_months`, `taskbot_quota_receipts`, `maintenance_job`, `run` | INSERT: `OPERATOR_1`, `taskbot_customer_months`, `taskbot_month_recording`; UPDATE: `OPERATOR_1`, `OPERATOR_2`, `taskbot_customer_months` | EXECUTE: `deduplicated_customers`; CREATE on schema `public` |
| Quota recovery: list | `recover_quota <operator> list` | `DB_USER` | 3 | `OPERATOR_1` | - | - |
| Quota recovery: a customer's sales | `recover_quota <operator> sales` | `DB_USER` | 4 | `taskbot_quota_receipts`, `taskbot_quota_voids` | - | - |
| Quota recovery: deliver | `recover_quota <operator> drain` | `DB_USER` | 10 | `OPERATOR_1`, `OPERATOR_2`, `taskbot_quota_receipts` | INSERT: `OPERATOR_1`, `taskbot_quota_receipts`; UPDATE: `OPERATOR_1`, `OPERATOR_2` | CREATE on schema `public` |
| Quota recovery: record a sale | `recover_quota <operator> confirmed` | `DB_USER` | 19 | `OPERATOR_1`, `OPERATOR_2`, `taskbot_quota_receipts`, `batch_item`, `customer_batch`, `rekap_hold`, `run` | INSERT: `OPERATOR_1`, `taskbot_quota_receipts`; UPDATE: `OPERATOR_1`, `OPERATOR_2`, `batch_item`, `customer_batch`, `rekap_hold`, `run` | CREATE on schema `public` |
| Quota recovery: record no sale | `recover_quota <operator> no-sale` | `DB_USER` | 13 | `OPERATOR_1`, `OPERATOR_2`, `batch_item`, `customer_batch`, `rekap_hold`, `run` | UPDATE: `batch_item`, `customer_batch`, `rekap_hold`, `run` | - |
| Quota recovery: void a sale | `recover_quota <operator> void-sale` | `DB_USER` | 8 | `OPERATOR_1`, `taskbot_quota_receipts`, `taskbot_quota_voids` | INSERT: `taskbot_quota_voids`; UPDATE: `OPERATOR_1` | CREATE on schema `public` |
| Release customers held for their number: dry run | `nik_parsing_release` | `DB_USER` | 4 | `OPERATOR_1`, `OPERATOR_2` | - | - |
| Release customers held for their number | `nik_parsing_release --apply` | `DB_USER` | 6 | `OPERATOR_1`, `OPERATOR_2` | UPDATE: `OPERATOR_1`, `OPERATOR_2` | - |
| Import the settings file | `scripts/import_env_settings.py --include-customer-lists` | `DB_USER` | 20 | `OPERATOR_1`, `OPERATOR_2`, `batch_item`, `customer_batch`, `operator`, `operator_credential`, `rekap_hold`, `runtime_setting` | INSERT: `batch_item`, `customer_batch`, `operator`, `operator_credential`, `runtime_setting_history`; UPDATE: `customer_batch`, `operator`, `operator_credential`, `runtime_setting` | - |
| Send runs without an owner to review | `api_worker.py --release-unowned` | `DB_USER` | 8 | `batch_item`, `operator`, `operator_credential`, `run` | UPDATE: `batch_item`, `run` | - |
| Stop the three-month rule | `UPDATE public.taskbot_month_recording` | maintenance login | 3 | - | UPDATE: `taskbot_month_recording` | - |
| Back up | `pg_dump` | backup login | 6 | every table in public, every table in taskbot_app, every sequence in taskbot_app | - | - |

`Recovery: deliver`, `record as sold` and the other tasks for one operator were tried with Operator 1. Operator 2 needs the
same on its own table.

### What "unchanged" covers

**Only the database.** The quota journal is a file on the PC, and no database right protects it. The entries of the
journal were compared for every task too:

- **One refused command changed them.** With the login that may read every table, `recover_quota … confirmed` marked the
  sale as sold in the journal before the database refused the rest. The next `drain` with enough rights delivers it. That
  is how the journal is meant to work.
- **The other 57 attempts left them alone,** the same command with the preview login included.

Other files on the PC, such as logs, were not compared.

### The owner's own steps

The owner of the tables needs no superuser right for any of these. Both read-only logins were refused first.

| Step | Result |
| --- | --- |
| Install 004 to 013, and call every grant function | Works |
| Undo each of them in reverse, then install again | Same tables, functions and rights as the first time |
| `activate-recovery.sql` with `apply_after_backup=yes` | Works |
| Restore a backup into an empty database | Every row, table, function and right is back |
| 003 and its undo, on the rehearsal server only | Works |
| `db_management.py init` when the database does not exist | Needs a login with `CREATEDB`. The owner, the worker and both read-only logins are refused |

## The proposed worker login

**Not approved, and created only on the test server.** `DB_USER` would become a login that is no superuser, and the
owner's login would stay for installing, undoing, restoring and backups. No one should run these statements before the
owner answers Database Q31 with yes.

| | One task lacks a right | The full proposal |
| --- | --- | --- |
| Purpose | Repair that task | One login for all 19 tasks of `DB_USER` and for sales. [A real sale was not tried](#not-proven) |
| Rights besides the guides' grants | Only what [its row](#the-tasks-and-their-smallest-rights) lists for `OPERATOR_1`, `OPERATOR_2`, `CREATE` and, for the import, `operator_credential`. Deduplication: `SELECT` and `DELETE` on the two tables | The statements below |
| Before it | The DBA reviews the missing right | The owner approves Database Q31 |

The full proposal, besides the grants that the guides already name:

```sql
-- PROPOSAL (Database Q31). Do not run it before the owner has approved it.
GRANT USAGE, CREATE ON SCHEMA public TO taskbot_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON public."OPERATOR_1", public."OPERATOR_2" TO taskbot_worker;
```

Only while importing the settings file, and under the same condition:

```sql
-- PROPOSAL (Database Q31). Do not run it before the owner has approved it.
GRANT INSERT, UPDATE ON taskbot_app.operator_credential TO taskbot_worker;
REVOKE INSERT, UPDATE ON taskbot_app.operator_credential FROM taskbot_worker;
```

**A separate login only for deduplication is possible, but I advise against it.** A worker with that login applied a
deduplication here. TaskBot has one `DB_USER` for its worker, though. A second worker would also pick up queued runs, which
its login may not store. Doing it safely needs a code change, and the login above has no superuser rights either way.

**What the login does not solve:** it can delete customer rows, because deduplication has to. A table that the worker
creates belongs to the worker, so the owner must take it over before the next migration that changes it.

## Findings

### F842 · VERIFIED · The guides' grants are not enough for a worker that is no superuser

No grant in the guides or migrations gives the worker login a right on `OPERATOR_1` or `OPERATOR_2`. The deduplication guide
checks `SELECT` and `DELETE` there and leaves a missing one to the DBA's review. With the documented grants alone, 16 of
the 19 tasks of `DB_USER` were refused. Only the start of the worker, `recover_quota … sales` and `--release-unowned`
worked. A login that is a superuser is not affected. **Open** until the owner answers Database Q31. The
[API guide](../guides/operator-api-guide.md#rights-of-a-worker-login-that-is-no-superuser) keeps the DBA's review, names the
few rights that one task can lack, and shows the full statements as a proposal.

### F843 · VERIFIED · A worker needs CREATE on the schema although every table exists

TaskBot runs `CREATE TABLE IF NOT EXISTS` before it delivers a sale, records or voids one, and before `init` and
`sync-report`. PostgreSQL asks for `CREATE` on the schema even when the table is there, so without it a sale waits for
delivery. **Open:** looking for the table first would remove the need. That changes the path of a sale, so it needs its own
decision and the golden master. Until then the proposal contains the right.

### F844 · VERIFIED · The settings import stops halfway for a limited worker login

`import_env_settings.py` uses `DB_USER`, but migration 004 gives that login only `SELECT` on the stored credentials. The
import stopped there, after it had stored the shop address, the other settings and the first operator's name. Nothing is
lost: with the right it finishes when it runs again. **Open** until the owner answers Database Q31. The API guide names
the right.

## Not proven

- **A real sale with the proposed login.** Deliveries, corrections and voids were tried. A run from login to receipt was not.
- **The real database.** Its owner, its rights, whether `DB_USER` is still a superuser, and any object that TaskBot does
  not know were not looked at.
- **Tasks that sign in to the shop:** session export, Rekap capture and `rekap_reconcile.py`. Their jobs use the same queue
  table as the other maintenance jobs.
- **Every stored case.** The lists are the smallest for the prepared rows. A right that only another case needs would be
  missing from a list. The proposal is wider: it also has every right that the guides' grants name.

## Evidence

| Check | Code | Result |
| --- | --- | --- |
| Acceptance in a clean checkout, `clean: true` | `0ae27e9` | 493 claims hold and none fails, 8 min 23 s of checks |
| Four deliberate faults in the affected checks: a preview login that may delete, a proposal without `CREATE`, a right too many and a right too few | `0ae27e9` plus the faults | The claims that name them failed, five in all. The other 130 held |
| One-off check of the narrow rights, with a script that is not in the repository: the guides' grants plus only the task's own row | `0ae27e9` | All 19 tasks of `DB_USER` pass. Without their row, the 16 of F842 are refused |
| One-off run of the SQL printed in the API guide and in this note, word for word, with the DBA's checks before and after | `0ae27e9` and these documents | Six claims hold: deduplication with the narrow and with the full rights, two recovery tasks, the import, and its refusal after the `REVOKE` |
| [Rehearsal of #20](2026-12-24-queue-adoption-rehearsal.md), which uses the same private server | `0ae27e9` | 54 claims hold, with its 403 queue tests |
| Unit and harness tests, in three parts | `0ae27e9` | 3,802 passed, 4 skipped because they need the Windows right to make symlinks |
| Ruff and mypy on the whole repository | `0ae27e9` | Clean |

No product code changed, so the golden master, the contract tests and the integration tests did not run again.
