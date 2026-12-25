# Operator API guide · Start, check and use the API

How to start the operator API and its worker, check them safely, and queue the first run. Commands are for Windows PowerShell in the project folder. Design and evidence: [plan](../plans/2026-11-28-plan-operator-api.md) · [activity doc](../activities/2026-11-28-operator-api-a0-a5.md).

## One-time setup

Done once per machine and database, after `db_query/migrations/004-taskbot-app.sql`:

1. **API login and grants.** Follow the steps at the top of `db_query/migrations/004-taskbot-app-grants.sql`: create the login, run the file, then `SELECT taskbot_app.grant_access('<DB_API_USER>', '<DB_USER>');`.
2. **Passfile.** Put the API login's password in the PostgreSQL passfile, `%APPDATA%\postgresql\pgpass.conf`. Add one line `host:port:database:user:password`, with the same host, port and database as `DB_HOST`, `DB_PORT` and `DB_NAME`.
3. **`.env` bootstrap values.** The block at the end of `.env.example` lists them:
   - **`TASKBOT_API_TOKEN`:** create one with `uv run --locked python -c "import secrets; print(secrets.token_urlsafe(32))"`.
   - **`TASKBOT_SECRET_KEY`:** create one with `uv run --locked python -m src.shared.credential_cipher`.
   - **`DB_API_USER`:** the login from step 1.

   Back up `TASKBOT_SECRET_KEY` with `.env`. If it is lost or changed, the stored credentials can no longer be decrypted, and each operator's email and PIN must be set again.
4. **Import today's values.** Run `uv run --locked python scripts/import_env_settings.py`. Add `--include-customer-lists` to turn the customer number lists in `.env` into batches. It needs `TASKBOT_SECRET_KEY` from step 3. Keep that key afterwards: credentials stored with one key cannot be read with another.

## Upgrade an existing database

If `taskbot_app` already exists from migration 004, back up the database and wait for the worker to finish its current runs. Stop the API and the worker. In pgAdmin, connect to the same database as the role that owns `taskbot_app.run` and execute the entire [005 migration](../../db_query/migrations/005-run-area.sql). Restart both processes after the migration commits. Current copies of 004 already include the new columns. The existing grants cover them because they apply to the whole table.

The migration leaves existing data in place. Existing database runs with a null area select inside Lowokwaru. If reverting, cancel queued outside runs, let running outside jobs finish, and switch back to the preceding application version with [005 undo](../../db_query/migrations/005-run-area.undo.sql) while the services are stopped. The undo aborts if an outside run is still queued or running.

## Rights of a worker login that is no superuser

**Proposal, not an installation step.** The owner has not approved such a login yet
([Database Q31](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-q31--login-worker-dengan-hak-terbatas)).
Its rights were tried only on a test server with synthetic rows.

**Is a right missing for one task?** Have the DBA review it, then give only that right. The grants that the guides name
leave out the worker's rights on the operator tables (F842), so these can still be missing after all those grants:

| For | Besides the guides' grants, the worker needs only |
| --- | --- |
| [Deduplication](#install-the-job-tables-and-restore-an-archived-row) | `SELECT` and `DELETE` on `OPERATOR_1` and `OPERATOR_2` |
| Another worker task | What [its row](../activities/2026-12-25-maintenance-least-privilege.md#the-tasks-and-their-smallest-rights) lists for `OPERATOR_1`, `OPERATOR_2` and `CREATE` on schema `public` |
| Import of the settings file | The same, and `INSERT` and `UPDATE` on `taskbot_app.operator_credential` during the import (F844) |

**Is the login a superuser?** `SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = '<DB_USER>';` answers `true` or
`false`. PostgreSQL checks no rights for a superuser, so with `true` the checks in this guide prove nothing about them.

**The full proposal** is wider. It is meant for one login that does every worker task and sells. The tasks passed with it.
A real sale with it was not tried. Only after the owner approves Database Q31 does the owner of the tables run it:

```sql
-- PROPOSAL (Database Q31). Do not run it before the owner has approved it.
GRANT USAGE, CREATE ON SCHEMA public TO "<DB_USER>";
GRANT SELECT, INSERT, UPDATE, DELETE ON public."OPERATOR_1", public."OPERATOR_2" TO "<DB_USER>";
```

- **`CREATE`** is in it because TaskBot asks PostgreSQL to create a missing table before it delivers a sale, even when
  every table exists (F843).
- **The owner's own login stays** for migrations, their undo, a restore and `restore_dedupe_row`. A new database needs a
  login with `CREATEDB`.

## Start

| What | Command | Notes |
| --- | --- | --- |
| API only | `uv run --locked api_server.py` | Answers HTTP. It never opens a browser, so queued runs wait. |
| Worker only | `uv run --locked api_worker.py` | Executes queued runs. Run it as the same Windows user as the CLI. |
| Both | `uv run --locked taskbot_serve.py` | Ctrl+C stops both. |

**Stopping.** After Ctrl+C, or when one of the two programs ends by itself, the launcher
asks the rest to stop. The worker finishes the customer it is selling to, for at most three
minutes. Then everything the launcher started is ended, browsers included. Pressing Ctrl+C
again changes nothing. Closing the console window ends everything at once.

**One worker per database.** A second worker stops with `Another TaskBot worker is already
running for this database.` and changes nothing.

| Worker message at start | Meaning |
| --- | --- |
| `Run ... is still held by a worker process. Waiting for it to finish.` | A worker from an earlier start is still selling. Let it finish. New runs start after it. |
| `Run ... has no receipt on this PC.` | The run was started on another PC, by another Windows account or by an older version, so this PC cannot know whether it is still selling. |
| `Queued run ... was already started once.` | Nothing was claimed. Start only `api_server.py`, cancel that run and queue it again. |
| `The receipt of run ... cannot be used` | Windows refused access to the file in the message. Nothing was changed. Repair the access as the message says and start again. Do not delete the file. |

For `has no receipt on this PC`, make sure that no TaskBot worker runs on any PC. Then send those
runs to review with `uv run --locked api_worker.py --release-unowned` and start again.

Swagger UI is at <http://127.0.0.1:8765/v1/docs> (other port: `TASKBOT_API_PORT`). Click **Authorize** and paste the value of `TASKBOT_API_TOKEN`.

From a terminal, every operation is also available through `uv run --locked python -m scripts.taskbot_api`; see the [terminal API client guide](taskbot-api-cli.md).

## Check without selling anything

Start only `api_server.py`. Without the worker, nothing reaches the shop.

```powershell
$token = '<TASKBOT_API_TOKEN>'
$api = 'http://127.0.0.1:8765/v1'
$auth = @{ Authorization = "Bearer $token" }
Invoke-RestMethod "$api/health"                       # {"status":"ok"}: the API login reaches the database
Invoke-RestMethod "$api/settings" -Headers $auth      # URL, masking, pacing as imported
Invoke-RestMethod "$api/operators" -Headers $auth     # has_credentials must be true for each operator
Invoke-RestMethod "$api/batches" -Headers $auth       # batches from --include-customer-lists
```

| Result | Meaning |
| --- | --- |
| `503 database_unavailable` on health | The API login cannot connect. Check `DB_API_USER`, the passfile line, and `grant_access`. |
| `401` | The token is missing or wrong. |
| `500` with `permission denied` in the server window | Call `grant_access` again, for example after a new `OPERATOR_n` table. |

**A batch test that sells nothing.** Submit a list, read the counts, then delete the batch:

```powershell
$body = @{ customer_numbers = '<number>,<number>' } | ConvertTo-Json
Invoke-RestMethod "$api/operators/operator_01/batches" -Method Post -Headers ($auth + @{ 'Idempotency-Key' = 'check-1-batch' }) -ContentType 'application/json' -Body $body
Invoke-RestMethod "$api/batches/<batch_id>/items" -Headers $auth
Invoke-RestMethod "$api/batches/<batch_id>" -Method Delete -Headers $auth
```

Entries that are not exactly 16 digits, or that contain spaces, are skipped as `invalid_format`. Customers already in an `OPERATOR_n` table are skipped as `already_in_database`.

Deleting a batch answers `409 batch_in_use` while a queued or running run uses it, and `409 batch_has_held_sale` while it still has a mode 1 sale held for review. Settle the hold first with `recover_quota list`, then `confirmed` or `no-sale`. Retention does not expire an open batch with a held sale either.

## The first real run

A run sells for real once the worker takes it.

1. **Make sure the CLI is not running for the same operator.** The quota journal blocks a second process anyway, and the run then waits in `queued`.
2. **Queue one customer.** `POST /v1/operators/<operator_id>/runs` with `{"batch_id": "<batch_id>", "max_items": 1}` and a new `Idempotency-Key`. A queued run can still be cancelled: `POST /v1/runs/<run_id>/cancel`.
3. **Start the worker** (`api_worker.py`, or `taskbot_serve.py` for both).
4. **Follow the run.**
   - `GET /v1/runs/<run_id>` shows the status.
   - `/v1/runs/<run_id>/items` returns the report rows, like `items.jsonl`.
   - `/v1/runs/<run_id>/totals` returns the totals.
   - `/v1/runs/<run_id>/summary` returns the latest readable operator summary.
   - The report folder is `reports/<year>/<month>/<day>/<report_run_id>`, as for a CLI run.

| Run status | Meaning |
| --- | --- |
| `completed`, `completed_with_errors` | As in the CLI's RUN SUMMARY. |
| `needs_review` | The worker stopped during the run, or the run first recovered quota from an earlier crash. Check the sale in Rekap Penjualan before queueing again. It is never resumed on its own. |
| `failed` | An operational failure. The server and worker windows and `reports/…/application.log` say why. |

A batch with nothing left is `finished`. Its customer numbers are deleted, and its counts stay for 90 days.

### Live run summary

The worker starts one background attempt to link `report_run_id` at account startup.
Account work proceeds while that link is pending. The finish transaction records the
report ID even if the live link failed. During the run, totals and items reflect the
report data written so far. An incomplete live totals snapshot returns
`409 report_not_ready`. An interrupted run with a link can display partial totals
and any readable summary in `needs_review`.

Use `GET /v1/runs/{run_id}/summary` with the bearer token. The response identifies the
operator and run status, sets `running` from the API run, and gives the snapshot time in
`last_updated_at` when the report has a timestamp. Progress counts the transactions
recorded so far. The response includes rates, performance, puzzles, status breakdown,
skips, errors, retries, workflow and number-parsing failures. Older reports may leave some
metric maps empty. Shop messages are represented by reason codes and counts. Unclassified
reasons share the `other` code. Error frequency retains the report's top entries after
grouping them into application and network errors.

The API leaves these parts of `summary.json` out of its responses:

- Raw skip reasons, represented by recognized codes or `other`.
- Raw error text, grouped into application and network errors.
- Raw puzzle failure and customer-number parsing reason text, represented by codes.
- Unrecognized retry process and trigger names, grouped under `other`.
- The `files` and `paths` sections and the raw `operator` field. The API uses the
  registered `operator_id`.
- List entries outside the supported full or masked 16-position customer-number format.

Read `customer_groups` to discover the groups and counts, then request
`GET /v1/runs/{run_id}/summary/customers?group=successful&limit=50&offset=0` as needed.
The default limit is 50 and the maximum is 100. Group codes include `successful`, `failed`,
`failed_puzzle_solve`, `unregistered`, `retried`, `skipped:<code>`, `workflow:updated`,
`workflow:consent` and `workflow:update_failed`. The page returns its `run_id`, `total` and whether
the current masking setting permits reveal. Use `settings_version` to clear any reveal
when settings change. Numbers already masked by the worker stay
masked. Invalid numbers are excluded from the pages. The page position can shift as a
running report changes.

Both routes send a quoted content `ETag`. Send it in `If-None-Match` for the same request
to receive a bodyless `304` when the representation is unchanged. A known run with no
readable snapshot returns `409 run_summary_not_ready`. A finished run without a report can
remain in this state. Files above 8 MiB return `409 run_summary_too_large`.
While a run is active, keep the last successful response on a
temporary read failure and poll again after three seconds.

### The Rekap check settings of a run

`GET /v1/runs/{run_id}/summary` has an optional `rekap_policy` block. The run recorded it before
login, so it stays right when the backend is restarted with other settings.

| `status` | Meaning |
| --- | --- |
| `on` | The check runs after the last customer. `limits` has its seven limits |
| `invalid_limits` | Switched on, but a `TASKBOT_REKAP_*` limit was not valid. Nothing is read from Rekap Penjualan |
| `not_started` | Switched on, but the check could not start. The run sells without it |
| `off` | Switched off |

`limits_used` is `true` when the check started to read with these limits, `false` when it ended
before that, for example after a Stop, and `null` while that is not known.

**No block does not mean off.** The run is from an older version, had both the check and Rekap
settlement off, or its record cannot be read. The block is read-only; the settings themselves stay in
`.env`. The results of the check (`rekap_shadow`) still appear only while the backend itself runs
with `TASKBOT_REKAP_SHADOW=1`.

### Why a run ended, the worker and the daily evidence

`GET /v1/runs/{run_id}` adds a `diagnosis` block beside `status` and `status_reason`,
which keep the technical record. `cause` is one fixed code, for example
`customer_outcomes` (the run had no error of its own; some customers were not completed),
`preparation_failed` (refused before login: nothing was sold and no report was written),
`worker_error`, `rekap_fence_failed` or `worker_stopped`. `error_type` names the exception
class for `preparation_failed` and `worker_error`. `factors` lists what kept a finished run
from `completed`: `transaction_errors`, `sale_unconfirmed`, `customers_skipped`,
`out_of_stock`, `queue_remaining`, `rekap_held`, `rekap_fence_failed` and
`outcomes_unavailable`. `outcomes` splits the counts: requested, processed, remaining,
completed, transaction errors, customers skipped by a shop rule (without out of stock), out
of stock and unconfirmed sales. `rekap_fence` gives the customers held at the selection and
during the run (before their lookup or just before the sale), whether the hold check could not be read, and the in-run settlement
state; `rekap_shadow` gives the shadow verdict counts. A count that cannot be read is
`null`, never `0`.

When a run's preparation fails, the worker records `status_reason`
`preparation_failed:<ExceptionName>` with status `needs_review`. Nothing ran; do not
replay the run to find out why.

`GET /v1/worker` says whether a worker supervisor holds its database lock
(`supervisor_lock` `held` or `absent`) and counts running and queued runs. A held lock
shows a live supervisor process, not that runs can be claimed or finished.

`GET /v1/run-evidence?day=YYYY-MM-DD` (default: today in WIB) returns the aggregates of
the runs submitted that WIB day, at most 500 (`partial` says when there are more): each
run's status, cause and counts, and per operator the sums, the counts that could not be
read (`unreadable`) and, for each Rekap sum, how many runs it covers (`*_runs`). It reads
only the run table and the report files and never contacts the shop. It holds no customer
number, raw status reason or file name. The GUI Dashboard shows it as **Today's run
evidence** with **Copy evidence**.

## Database switch

Read `GET /v1/settings` and use its `ETag` as `If-Match` when sending `PATCH /v1/settings` with `{"database_queue_enabled": true}` or `{"database_queue_enabled": false}`. Turning it off cancels queued database runs with `status_reason: database_queue_disabled` in the same transaction. The worker cancels any queued database runs it finds while the switch is off. A running job finishes. The switch controls the API and its worker. The CLI continues to use its own `USE_DATABASE_CUSTOMERS` setting.

Run-all holds the settings-row lock for the full transaction. A switch-off PATCH or worker claim can wait for a large inline submission to commit. After the commit, switching off still cancels any database runs that remain queued.

**Before enabling database mode**, choose a separate SELECT-only PostgreSQL login, add its passfile entry, set `DB_PREVIEW_USER` in `.env`, and restart `taskbot_serve.py`. If `DB_PREVIEW_USER` is unset or equals `DB_USER`, the worker immediately fails each database run with `ValueError: Set DB_PREVIEW_USER to a separate SELECT-only PostgreSQL login.` [Required login privileges](db2-db6-operator-guide.md#1-prepare-before-the-first-transaction) · [DB6 approval](../plans/2026-11-26-plan-owner-questions-and-answers.md#db6-daily-cutover-approval)

## Wait times

Four waits can be made longer when the internet connection or the shop is slow. Each keeps today's value until you
change it, and none can be shorter than that.

| Setting | Waits for | Default | Slow connection or shop | At most |
| --- | --- | --- | --- | --- |
| `wait_puzzle_result_seconds` | The puzzle to disappear after the slider is released, on every attempt | 3.5 | 6 to 8 | 10 |
| `wait_puzzle_image_seconds` | Each of the first two puzzle pictures after the sale click | 5 | 10 to 15 | 20 |
| `wait_sale_result_seconds` | The return-home button after the puzzle | 10 | 15 to 20 | 30 |
| `wait_login_stock_seconds` | The stock figure after the first login of a run | 5 | 10 to 20 | 30 |

**Which value to choose.** Start with the lower suggestion. Take the higher one when the step still fails, or when both
the connection and the shop are slow. Go back to the default afterwards: a wait ends as soon as the page is ready, but with every wait at its
maximum one customer can take up to 82.5 s longer, so a stop is more likely to be forced.
[How the ranges were measured](../activities/2026-12-24-configurable-waits.md#why-these-suggested-ranges)

> **A longer wait never proves that no sale happened.** Check Rekap Penjualan before you sell again to a customer whose
> puzzle failed.

**Change a wait.** Send it with `PATCH /v1/settings` like any other setting, or use **Edit settings** in the GUI. Runs that
start afterwards use it. `GET /v1/settings` lists the default, suggestion and maximum of each wait in `wait_ranges`.
Runs from the terminal (`main.py`) do not read these settings. They use the `TASKBOT_WAIT_…_SECONDS` lines in `.env`,
described in [`.env.example`](../../.env.example).

**An invalid wait** (not a number, too low or too high) does not stop anything. TaskBot saves the default instead, and
`warnings` in the answer names the field, the reason and the value used. It never repeats what was sent. Any other invalid
setting in the same request still refuses the whole change with `422`.

### Install the wait settings

Until then every run keeps the default waits, `GET /v1/settings` shows `null` for them, and changing one answers
`409 wait_settings_not_installed` without saving anything.

1. Back up the database. Let the runs finish, then stop the API and the worker.
2. Run [013-wait-times.sql](../../db_query/migrations/013-wait-times.sql) as the owner of `taskbot_app`. No grant follows.
3. Start the API and the worker. Rebuild the GUI if it is older than this page.

[Importing `.env`](#one-time-setup) after that also copies the `TASKBOT_WAIT_…_SECONDS` lines it finds, over what was
chosen in the GUI. A wait without a line is kept.

**To remove them**, stop both again and run the [undo script](../../db_query/migrations/013-wait-times.undo.sql). The chosen
waits are lost; the other settings and the history stay.

## Preview the queue and list daily updates

Both views use the bearer token and the same separate, SELECT-only PostgreSQL login as DB2. Configure `DB_PREVIEW_USER` and its PostgreSQL passfile entry for the same host, port and database as the API, then restart the API. The preview login must differ from `DB_API_USER` and `DB_USER`, have SELECT on both operator tables, and pass the read-only privilege check. The API login keeps its existing grants. The views work with either setting of `database_queue_enabled` and require no worker or idempotency key. [Preview login setup](db2-db6-operator-guide.md#1-prepare-before-the-first-transaction)

Find the registry ID in `GET /v1/operators`. These views support operators mapped to `OPERATOR_1` or `OPERATOR_2` and show inside-area Lowokwaru records (customer number prefix `357305`). Outside-area queue selection needs confirmed monthly inside and outside sales and their closure state. [Database run options](#database-mode)

### Queue preview

`GET /v1/operators/{operator_id}/queue-preview` returns `business_day` in WIB, `first_processing_day`, `eligible_count`, `total_count` and `rows`. Use `limit` from 1 to 100 (default 100). The limit covers the returned rows, including review rows. Both counts cover the entire inside-area queue in the same snapshot, and `total_count` includes records held for review. Use the number of returned rows and `total_count` to display a message such as “100 shown of 123.” Pass `first_processing_day=true` if you plan to set it on the run. It defaults to false, as it does for API runs.

The preview shows the same eligible order as a database-queue run against the same state for that business day. Review rows follow the eligible rows and have `position: null`. Reasons include retries waiting until tomorrow or next month and records needing manual review. When 100 eligible records fill the page, review rows fall below the limit. Refresh after processing to read the latest state.

DB2 uses eligibility rules, ownership overlap checks and processing priorities, then orders by update time and customer number within a priority. An ad-hoc sort by maximum quota can yield a different list. The legacy schema uses `NAMA_KONSUMER`, `KUOTA` and `MAX_KUOTA`, and DB2 recognizes the stored description `Max kuota reached`. [DB2 classification SQL](../../db_query/queries/db2-customer-selection-preview.sql)

### Daily updates

`GET /v1/operators/{operator_id}/daily` returns `day`, `limit`, `offset`, `total` and `rows`. Set `day=YYYY-MM-DD` to select a WIB date, or omit it to use today in Asia/Jakarta. The query reads each customer whose latest `UPDATED_TIME` is at or after the selected midnight and before the next midnight. The two bounds keep a past day's results separate from later days and exclude future-dated rows beyond today's window.

The legacy `UPDATED_TIME` and `LAST_TRANSACTION_TIME` fields are PostgreSQL `timestamp without time zone` values. These views interpret the stored clock times as WIB and serialize them as UTC instants. For example, WIB midnight on December 1 appears as `2026-11-30T17:00:00Z`. Each customer table stores the latest state, so a new update can move a row out of an earlier date.

Rows are sorted by ascending `UPDATED_TIME` and then customer number. Use `limit` from 1 to 500 (default 100) and `offset` starting at 0. Advance the offset by the number of rows returned until it reaches `total`. Each response reads one database snapshot. If rows change between page requests, refresh from offset 0 for the latest list.

### Examples and access errors

```powershell
$queue = Invoke-RestMethod "$api/operators/operator_01/queue-preview?limit=20&first_processing_day=true" -Headers $auth
$daily = Invoke-RestMethod "$api/operators/operator_01/daily?day=2026-12-01&limit=100&offset=0" -Headers $auth
```

Each row contains `nik`, `name`, `updated_at`, `status_description`, `status_code`, `last_transaction_at` and the stored `quota`. Queue rows also contain `position` and `reason`. The current `mask_nik` setting changes how the customer number appears, for example `357305****000001` when enabled. Names appear as stored. Treat both responses as customer data.

An unknown operator returns `404 operator_not_found`. Invalid query parameters return 422, and operators mapped to another legacy table return `422 unsupported_operator_table`. If the preview login is missing or cannot read the operator tables with the required privileges, the view returns `503 preview_unavailable`. The API logs one startup warning if `DB_PREVIEW_USER` is unset or is not a separate login. [OpenAPI contract](../api/openapi.json)

### Customers held back by the three-month rule

A customer whose status was `Max kuota reached` in three consecutive complete WIB months, without a confirmed sale, leaves the database queue and waits for the owner. The rule works after migration 010 and three complete months. [Install, use and stop it](three-month-rule.md)

- `GET /v1/operators/{operator_id}/anomalies` returns the waiting customers, longest wait first (`limit` 1 to 200, default 100; `offset` from 0). `recording` says whether the rule can work: `active`, `collecting`, `stopped`, `unreadable` or `not_installed`. Only `active` makes an empty list mean that nobody waits. A customer can wait while this operator is `stopped` or `collecting`, because of months recorded for the other operator.
- `POST /v1/operators/{operator_id}/anomalies/{review_id}/return` stores the owner's decision for one row. Send the row's `fingerprint` in `If-Match` and `{"decision": "return_to_queue"}` in the body. `412 stale_review` means that the customer changed: load the list again. `404 review_not_found` means that this operator's list has no such review. The same request again returns the first decision.

TaskBot does not identify the person who decides. Like every data route, this one trusts the holder of `TASKBOT_API_TOKEN`, and `source` is only the client's own label.

`503 month_history_unavailable` means that migration 010 or its grants are missing. Once three complete months exist, a preview login that cannot read the history gets `503 preview_unavailable` for the queue as well, and a database run stops before it chooses customers. Otherwise it could offer a customer whom only the owner may return. Run `taskbot_grant_month_history` again for the three logins.

## Search customer records and count statuses

`POST /v1/customers/search` reads current customer records and returns `total`, `limit`, `offset` and `rows`. Each row has the daily-list fields plus `source_table` (`OPERATOR_1` or `OPERATOR_2`). Omit `operator_ids` to search both tables, or pass one or two distinct IDs from `GET /v1/operators`. Send customer numbers only as JSON strings in the body. The lookup accepts 1–100 entries of 16 ASCII digits. It can return a matching row from each table. The current `mask_nik` setting applies to all returned customer numbers, including exact matches. Treat response bodies as customer data.

- `area` defaults to `all`. `inside` matches the Lowokwaru prefix `357305`. `outside` selects every other prefix, with stored `KUOTA <= 5` and five excluded descriptions: invalid registered customer number, not registered, under 17, cannot transact at this base and data needs update ([exact texts](../../src/database/operator_customer_views.py#L26)). Outside search is for inspection. Use the [database run options](#database-mode) for outside processing.
- `statuses` matches exact `STATUS_CODE_DESCRIPTION` strings. `exclude_statuses` removes exact descriptions, including those also named in `statuses`. `status_codes` matches integer `STATUS_CODE` values. Each list accepts up to 100 values. Fields combine with AND. Use `quota_min`, `quota_max`, `max_quota_min` and `max_quota_max` for inclusive bounds on stored quotas.
- `updated_from` includes that WIB day's midnight. `updated_to` includes the entire WIB day and ends just before the following midnight. Both accept `YYYY-MM-DD`. Omit either field for an open-ended range. Returned times use UTC, as in the daily list.
- `sort` defaults to `updated_newest`. Use `updated_oldest` for ascending update times, or `max_quota_asc` to sort by increasing historical maximum quota and then newest update. Ties use source table and numeric customer number. Use `limit` from 1 to 100 (default 100) and nonnegative `offset` (default 0). A response's total and page share one snapshot. Refresh from offset 0 when records change between pages.

`GET /v1/customers/status-counts` returns `totals` keyed by table and `groups` with one count per combination of source table, stored `OPERATOR`, `CONFLICT`, `STATUS_CODE` and `STATUS_CODE_DESCRIPTION`. An empty table has a total of zero and contributes no groups.

Both routes use bearer auth, the existing SELECT-only preview login and a five-second PostgreSQL timeout per statement. They require no worker or idempotency key. Invalid search filters return 422. A missing or unusable preview login or a preview query timeout returns `503 preview_unavailable`. Masking is a display choice on this owner-only API, and a lookup confirms that a number exists. [OpenAPI contract](../api/openapi.json)

A search cancelled by the timeout can put its SQL statement, including customer numbers, in PostgreSQL's server log when `log_min_error_statement` is `error`. A PostgreSQL superuser can set `log_min_error_statement = panic` for the preview role and have it reconnect. Also review ordinary, duration-based and sampled statement logging for that role and keep any proxy request-body capture disabled for lookups.

```powershell
$filters = @{operator_ids=@('operator_01'); updated_from='2026-12-01'; limit=20} | ConvertTo-Json -Compress
$recent = Invoke-RestMethod "$api/customers/search" -Method Post -Headers $auth -ContentType 'application/json' -Body $filters
$lookup = @{customer_numbers=@('0000000000000001', '0000000000000002')} | ConvertTo-Json -Compress
$matches = Invoke-RestMethod "$api/customers/search" -Method Post -Headers $auth -ContentType 'application/json' -Body $lookup
$counts = Invoke-RestMethod "$api/customers/status-counts" -Headers $auth
```

| Saved query | API or schema coverage |
| --- | --- |
| Per-operator Lowokwaru priorities for today's queue | `GET /v1/operators/{operator_id}/queue-preview` uses DB2 eligibility and order. |
| Inspect inside Lowokwaru updates on one WIB day | `GET /v1/operators/{operator_id}/daily?day=2026-12-01`. |
| Inspect records updated from a date onward, newest first | Search with one `operator_ids` entry, `updated_from` and the default sort. |
| Operator 2 inspection lists every record newest first, with no date filter. | Search with only the Operator 2 registry ID. Keep the default sort and omit both date bounds. |
| Combine both operators with a source-table label and an inside filter. The saved status and quota clauses are comments. | Search with `area: "inside"` and `sort: "max_quota_asc"`, with operator IDs and other filters omitted. |
| Operator 1 block headed “BUKAN LOWOKWARU” uses `= 357305` and selects inside. The second Operator 2 block headed “LOWOKWARU” uses `<> 357305` and selects outside. Both prioritize older stock-unavailable rows. | Use the actual area with the appropriate operator. Outside applies its saved exclusions and quota limit. Search uses its requested sort. Use the queue preview for processing priority inside. |
| Region-neutral lists for either operator retain the five exclusions and the quota threshold and prioritize older stock cases. | Search with `area: "all"`, one operator, `quota_max: 5` and the five descriptions listed above in `exclude_statuses`. Search applies the requested sort. |
| Look up one customer number in either table or a list across both. | Search with one or more `customer_numbers`. Omit `operator_ids` for both tables. |
| Operator 1's quota range covers 1 through 4 inclusive, and Operator 2's range is strictly between 1 and 4. Operator 1's “CHECK KUOTA > 4” actually uses `KUOTA > 1`. Operator 2's equivalent uses `KUOTA > 4`. | Use `quota_min: 1, quota_max: 4` and `quota_min: 2, quota_max: 3` for the ranges. For the heading checks use `quota_min: 2` and `quota_min: 5`. For `MAX_KUOTA > 1`, use `max_quota_min: 2`. |
| Explore status code 409 or 422 and individual descriptions. Other saved variants exclude 422 and sometimes the 409 maximum-quota description, or compare `KUOTA <= MAX_KUOTA`. | Use `status_codes` or `statuses` for exact inclusion and `exclude_statuses` for exact description exclusions. Code exclusions and column-to-column comparisons remain saved SQL recipes. |
| Count rows and group by operator, conflict, code and description. | `GET /v1/customers/status-counts`. |
| Check repeated customer numbers within a single operator table. | The customer number primary key already prevents repeats within each table. |
| Find overlapping ownership across both operator tables. | Cross-table duplicate reporting is tracked separately. |

[Historical SQL catalogue](../plans/2026-11-23-plan-modernization.md#sql-catalogue) · [Operator table schema](../../src/database/operator_quota_store/_operator_sql.py)

When deploying the SQL layout update, let active runs finish, then stop the API, worker and any CLI previews or runs using DB2. Update the code and the SQL directory together before restarting. A running process from the old release still opens the old DB2 SQL path on every preview call. [Database SQL layout](../../db_query/README.md)

## Deduplicate across operator tables

Deduplication is an owner-approved maintenance job for `OPERATOR_1` and `OPERATOR_2`. Finish queued and running API runs, resolve recovery events and stop all CLI runs before confirming a job. Keep the CLI stopped until the job finishes. Use the existing worker's Windows identity so it can see the quota journals. [Migration 006](../../db_query/migrations/006-deduplication.sql)

1. **Preview.** Call `GET /v1/deduplication/preview` with bearer auth. It lists a maximum of 100 customer number overlaps per page, with both row histories and an opaque `pair_id`. The newer `UPDATED_TIME` is the suggested keeper. Missing or tied update times, a newer sale in the older row, pending recovery and unreadable journals hold a pair for review. Both quota values remain visible. A quota difference does not hold a pair (DEC-050). Keep the returned `snapshot_id` and send it with later offsets. An API restart invalidates preview and pair IDs. On `preview_changed`, load the preview again at offset 0 and reselect the pairs. Confirmed plans and archived restore IDs survive a restart.
2. **Plan.** Send `POST /v1/deduplication/plans` with an `Idempotency-Key`, the `snapshot_id`, and one to 100 `selections`. Each selection has `pair_id` and `operator_approved: true`. The plan reports actual row counts and the projected counts after the chosen deletions. Both are broken down by inside and outside Lowokwaru in `OPERATOR_1`, `OPERATOR_2` order. Review each area's 50:50 allocation before confirming. Allocation informs the decision and does not block the job.
3. **Confirm.** Send `POST /v1/deduplication/plans/{plan_id}/confirm` with a separate `Idempotency-Key` and `{"owner_confirmed": true, "no_cli_active": true}`. The plan expires after ten minutes and can queue one job. A repeated request with the same key and payload returns the original plan or job. A changed payload with the same key conflicts.
4. **Check or cancel.** Read `GET /v1/deduplication/jobs/{job_id}`. The API returns `queued` until the worker commits `succeeded` or `refused` with a summary. Use `POST /v1/deduplication/jobs/{job_id}/cancel` while it is queued. A cancelled job remains visible as `cancelled`, and its plan is used up. A successful status can show selected pair IDs that overlap again. A refusal leaves operator rows and the archive untouched. Refresh the preview and approve a new plan once the reason is settled.

The worker checks active runs, affected pending batch items, both operator tables and every existing journal folder before making a change. A locked folder or unreadable journal prevents execution. An outstanding recovery event from an unrelated destination also blocks execution. The refusal reports how many folders hold events. The worker archives every deleted row and commits the archive, deletions and result together.

Ordinary claims and submissions share a maintenance lock. Claims skip a running maintenance job and retry on the next poll. Existing intake contention keeps its pre-maintenance behavior. Deduplication tries for the exclusive lock without joining a wait queue. A blocked job stays queued and increments `admission_wait_polls`. Ten blocked polls cause a refusal with `maintenance_busy` or the transient journal reason. The worker skips locked job rows and gives each registry or operator-table lock request 500 ms. A statement timeout during discovery backs off for five seconds while ordinary claims continue. If the worker cannot record a job failure, it logs the exception type once and pauses deduplication in that process. Ordinary claiming and the API continue.

The worker sets a 30-second transaction deadline at the start of execution. If PostgreSQL reports `25P04`, the job records `transaction_deadline`. If the connection closes without a timeout code, it records `database_connection_lost`. Either result rolls back uncommitted maintenance changes.

A CLI started under an operator ID that has never had a journal can create a new folder during the job. Its writes wait for the table locks. A sale after the commit can then recreate an overlap. Stop CLI runs and external writers during maintenance, and refresh the preview when the job finishes.

### Install the job tables and restore an archived row

1. Back up the database. Let API runs finish, settle every recovery event, then stop `taskbot_serve.py`, every CLI run, and external writers.
2. Run the read-only checks below. Require PostgreSQL 17 or newer and both `can_read` and `can_delete` for the writer on both operator tables. Record the table and schema owners. Have the DBA review any missing privilege before proceeding. Deduplication needs only these two rights on the operator tables, not the [full proposal for a worker login](#rights-of-a-worker-login-that-is-no-superuser).
3. Update the code while the server is stopped. Run [migration 006](../../db_query/migrations/006-deduplication.sql) as the `taskbot_app` schema owner. As the same owner, call `SELECT taskbot_app.grant_deduplication_access('<DB_API_USER>', '<DB_USER>');`. The API role keeps its existing operator-table rights and the preview role stays read-only.
4. Repeat the read-only checks. Start the server with its separate `DB_PREVIEW_USER` configured, under the Windows identity that owns the quota journals. Keep the CLI and external writers stopped.
5. Preview, approve **one pair**, and confirm within ten minutes. Check the terminal outcome and re-preview to verify which row remains. Re-plan after a refusal. Cancel a queued job or resolve its reported cause before continuing. Review the one-pair outcome before attempting batches of up to 100.

Replace `<DB_USER>` with the writer login. DELETE permits the required `SHARE ROW EXCLUSIVE` locks.

```sql
SHOW server_version;

SELECT pg_get_userbyid(nspowner) AS app_schema_owner
FROM pg_catalog.pg_namespace WHERE nspname = 'taskbot_app';

SELECT c.relname AS operator_table,
       pg_get_userbyid(c.relowner) AS table_owner,
       has_table_privilege('<DB_USER>', c.oid, 'SELECT') AS can_read,
       has_table_privilege('<DB_USER>', c.oid, 'DELETE') AS can_delete
FROM pg_catalog.pg_class AS c
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relname IN ('OPERATOR_1', 'OPERATOR_2')
ORDER BY c.relname;
```

The API and worker database roles can read the plans and jobs. Unselected pairs contribute keyed fingerprints without stored customer numbers. A plan keeps customer numbers only for its selected pairs. During idle periods the worker purges expired unused plans and clears execution payloads of jobs that have been terminal for at least 30 days. The run starts at most hourly and processes up to 200 rows of each kind per pass. Job outcomes, plan counts and idempotency receipts also survive payload cleanup. Reappearance checks require the retained execution payload.

The archive has no automatic purge and retains full customer rows, approval metadata and timestamps after restore. Restrict reads to the archive owner and database administrators. The ordinary API role cannot read it, and the worker's separate role only needs INSERT. Include the archive in the database's protected backup and retention process.

During an owner-controlled maintenance window, stop the API, worker, CLI and external writers. As the archive owner with access to both operator tables, identify the job, source table and opaque pair ID in the archive. Run `SELECT taskbot_app.restore_dedupe_row('<job UUID>', '<source table>', '<pair ID>');`. The function locks both tables and checks the archived column set against the current table. A mismatch reports the differing column names without any row values. It refuses when the target row exists and records the restore time on success. Review any overlap recreated by the restore before starting runs. Migration undo refuses while archived rows or queued deduplication jobs remain. [Undo 006](../../db_query/migrations/006-deduplication.undo.sql)

## Create operator tables and synchronize a report again

Two owner requests that the worker carries out (parity P6). Both are off until you
[turn on database maintenance](#turn-on-database-maintenance).

| Request | What it does | What it never does |
| --- | --- | --- |
| `POST /v1/database/init` | Creates `OPERATOR_1` and `OPERATOR_2` where they are missing | Create a database, change an existing table or reset a quota |
| `POST /v1/runs/{run_id}/sync-report` | Compares a finished run's own report with the operator's table and stores what is missing | Read another file, use another table or count a sale twice |

**In the GUI:** **Settings** > **Administration** > **Initialize tables**, or open a run and choose
**Re-sync report**. Both show a review first.

**With the API:** send a new `Idempotency-Key` and the body `{"owner_confirmed": true}`. The answer
is 202 with a `job_id`. Read it at `GET /v1/maintenance/jobs/{job_id}`. While it is `queued`,
`POST /v1/maintenance/jobs/{job_id}/cancel` stops it. The same key always returns the same job.

### What a synchronization does with each row

| Result | Meaning |
| --- | --- |
| `sales_added` | The database had no trace of this sale. The quota went up by one |
| `updated` | A newer status was stored. No quota changed |
| `unchanged` | The database already knows the row, or you voided the sale |
| `held` | TaskBot cannot tell, so it changed nothing |

- **In doubt, the quota stays.** A sale is held when anything newer exists for the customer, when a
  receipt has a slightly different time, or when the row was removed on purpose or by deduplication.
  It is also held when the monthly history of either operator table may already hold it. A held sale
  can leave the quota too low. Check it in Rekap Penjualan first.
- **Every quota journal on the worker's PC counts**, also one of older settings, for example from
  before the database host got another name. An open sale there holds only its own customer. A journal
  that cannot be read holds every missing sale, and statuses are still stored.
- **Synchronize the oldest report first.** A newer status or sale holds the older sales. A report that
  already added a sale never adds another one.
- **You can ask again safely.** A second request, a crash or a restart never adds the same sale twice.
- **An added sale has no receipt.** The monthly history remembers it as a sale without a receipt, so
  it cannot be voided with `void-sale`.
- **The report must have complete customer numbers.** A report with masked numbers is refused as a
  whole. Different customers can share the visible digits, and TaskBot never guesses.

### When a request is refused

A refusal changes nothing. The `code` or `result_code` names the reason.

| Code | What to do |
| --- | --- |
| `report_changed` | The report or its corrections changed after your request. Ask again |
| `report_unreadable` | The report, its `summary.json` or its corrections are missing or damaged. TaskBot does not guess what was corrected. Compare the sales in Rekap Penjualan yourself |
| `report_unsafe` | The report or a file beside it is behind a link. TaskBot does not follow it |
| `report_in_other_table` | Another operator table already has results of this report. Check which table the operator used before you ask again |
| `operator_busy` | Wait until the operator's queued or running run has ended |
| `journal_events_outstanding` | Settle the operator's open sales in **Recovery** first |
| `journal_busy`, `maintenance_busy`, `database_busy` | Another program is working, for example a second report synchronization. The worker tries ten times, then refuses |
| `journal_unavailable` | The operator's recovery journal is missing or not in order. Check the operator in **Recovery** |
| `month_history_unavailable` | Install migration 010 or repair its grants |
| `table_layout_differs` | One of the two operator tables is old or unknown. TaskBot does not change it, and does not synchronize while it cannot read both |
| `writer_permissions` | The worker's login may not create or change the table |
| `took_too_long` | The report needs more than 30 seconds, with the look into the quota journals. About 14,000 rows fit on a normal PC |
| `capability_disabled` | The switch is off for the worker |

The worker does one request before it starts the next run. No run starts meanwhile, for at most
about half a minute. A request that nobody starts within 12 hours expires.

### Turn on database maintenance

1. Install [migration 010](three-month-rule.md) and its grants first. Without the monthly history a
   synchronization is refused.
2. Back up the database. Let the runs finish, then stop the API, the worker and the CLI.
3. Run [011-maintenance-jobs.sql](../../db_query/migrations/011-maintenance-jobs.sql) as the owner of
   `taskbot_app`. As the same owner, run
   `SELECT taskbot_app.grant_maintenance_access('<DB_API_USER>', '<DB_USER>');`.
4. Set `TASKBOT_API_DB_MAINTENANCE=1` for the API and the worker, then start both.

**After a new table is created**, give the API login its rights again: repeat
`SELECT taskbot_app.grant_access('<DB_API_USER>', '<DB_USER>');` from the
[one-time setup](#one-time-setup). Until then the API cannot read that table. The worker's login also
needs the right to create tables in the schema `public`.

**To turn it off**, let open requests finish and set the switch to 0 for both. The
[undo script](../../db_query/migrations/011-maintenance-jobs.undo.sql) also removes the history of
requests.

`scripts/db_management.py` keeps its `init` and `sync-report` commands. Since 2026-12-23
`sync-report` follows [the same rules for each row](#what-a-synchronization-does-with-each-row), so
it no longer counts a sale twice. Use it for a run that the API does not know, for example one that
`main.py` started. [How it differs](how-to-use-taskbot.md#synchronize-a-report-from-the-terminal)

## Confirm an action with the owner's passphrase

Some actions sign in to the shop outside a run. TaskBot asks the owner to confirm each one with a
passphrase that no file, database or program holds. The bearer token alone cannot start them.

These are the [session export](#export-a-shop-session) and the
[Rekap capture](#capture-rekap-penjualan). Without either you do not need to set it up.

### Turn on the owner confirmation

1. Install [migration 011](#turn-on-database-maintenance) and its grants first. The switch of database
   maintenance may stay off.
2. Back up the database. Let the runs finish, then stop the API and the worker.
3. Run [012-owner-action.sql](../../db_query/migrations/012-owner-action.sql) as the owner of
   `taskbot_app`. As the same owner, run
   `SELECT taskbot_app.grant_owner_action_access('<DB_API_USER>');`.
4. In a terminal of your own, run `uv run --locked python -m src.api.owner_action_setup`. It asks for a
   new passphrase twice and does not show it. Use at least 12 characters, and one that you use nowhere
   else.
5. Put the line that it prints, `TASKBOT_OWNER_ACTION_VERIFIER=…`, in `.env`. Start the API and the
   worker.

**Keep the passphrase to yourself.** Do not write it in `.env`, a chat or a script, and do not give it
to an agent. The line in `.env` cannot be used as a passphrase, but keep it private too: whoever has it
can try out short or common passphrases.

**You forgot it, or somebody saw it:** repeat steps 4 and 5. Nothing else changes.

**To turn it off**, empty the line and restart the API. The
[undo script](../../db_query/migrations/012-owner-action.undo.sql) also removes the audit.

### How a confirmation works

1. `POST /v1/owner-actions/challenges` with `action`, `operator_id` and, for a capture, `day` returns a
   text such as `capture operator_01 2026-12-06`. It starts nothing.
2. The owner types the text and the passphrase. The action's own request sends both with the
   `challenge_id`, in the body and never in the URL.

A confirmation is for that action, operator and day only. It lasts two minutes and allows **one try**:
after a mistake, ask for a new one. Asking again, or restarting the API, ends the older one.

| Answer | What to do |
| --- | --- |
| `403 wrong_passphrase` or `wrong_text` | Ask for a new confirmation and type both again |
| `403 challenge_expired`, `challenge_reused`, `challenge_unknown` or `challenge_mismatch` | Ask for a new confirmation |
| `409 shop_login_busy` | Another such job is queued or running. Wait until it ends. This cost no try |
| `429 owner_actions_locked` | Five wrong passphrases within 15 minutes. Wait until the time in `Retry-After`, at most 15 minutes. A restart does not end the lock |
| `503 owner_actions_unavailable` | Migration 012 or its grant is missing |
| `404 not_found` | No passphrase is set up |

None of these started anything.

**When the answer is lost, do not send the action again.** If the first request never arrived, the second
one starts the action and signs out other sessions of that account. Ask instead:
`POST /v1/owner-actions/challenges/{challenge_id}/close` with the same `Idempotency-Key` and the
`action` in the body. It starts nothing and needs no passphrase.

| `job_id` in the answer | Meaning |
| --- | --- |
| An ID | The action started, and this is its job |
| `null` | It did not start. It cannot start later either, because the confirmation is closed now |

With any other answer nobody can tell yet. Ask again later.

### See who tried

Every try is stored before its answer: the time, action, operator, result, client and the Windows
account that runs the API. The passphrase and the typed text are never stored. TaskBot does not know
the person: `accepted` means that somebody knew the passphrase. The client name is what the program says
about itself. Rows older than 90 days are removed at the next try. As the owner of `taskbot_app`:

```sql
SELECT attempted_at, action, operator_id, outcome, client_label, windows_account
FROM taskbot_app.owner_action_attempt ORDER BY attempted_at DESC LIMIT 50;
```

A try that you did not make means that somebody has your API token. Make a new `TASKBOT_API_TOKEN`, and a
new passphrase if the try was `accepted`.

## Export a shop session

The API and the GUI can do what `user_sessions.py` does, for one operator at a time: sign in to the shop
with a new browser, and store the cookies and storage of that session as files on this PC. Off by default.

**An export signs out every other session of that shop account**, also a manual sale in your own browser.
Do not start one while somebody sells by hand as that operator.

### Turn on the session export

1. Set up the [owner's passphrase](#turn-on-the-owner-confirmation), with migrations 011 and 012.
2. Install the browser once: `uv run --locked playwright install chromium`.
3. Set `TASKBOT_API_SESSION_EXPORT=1` for the API and the worker, then restart both. They also need the
   same `TASKBOT_OWNER_ACTION_VERIFIER`.

**To turn it off**, set the switch to 0 for both. The worker still deletes the exports that are left.

### Start an export

The GUI does these steps in [Shop tools](gui-user-guide.md#shop-tools). With the API:

1. Ask for a [confirmation](#how-a-confirmation-works) with the action `session_export`.
2. `POST /v1/operators/{operator_id}/session-exports` with an `Idempotency-Key`, the `challenge_id`, the
   text and the passphrase. It answers 202 with a job.
3. Read `GET /v1/session-exports/jobs/{job_id}` until it has ended.

| Answer to the request | What to do |
| --- | --- |
| `409 operator_busy` | The operator has a running run. Wait until it ends |
| `409 operator_inactive` or `operator_without_credentials` | Correct the operator first |
| `409 shop_login_busy` | Another job that signs in to the shop is queued or running |
| `404 operator_not_found` | Write the ID exactly, with the same upper and lower case |

None of these signed in, and none used up a try of the passphrase.

| `result_code` of the job | Meaning |
| --- | --- |
| `exported` | The files are there |
| `operator_changed` | The operator, its credentials or the shop address changed after your confirmation |
| `operator_busy` | A run or another TaskBot program worked for the operator |
| `journal_needs_check` | The operator's recovery journal is not in order. [Check it](#a-journal-that-taskbot-cannot-verify) |
| `previous_login_not_ended` | An earlier login has not ended yet, or the worker could not check that when it started. If this stays, restart the backend |
| `expired` | No worker started it within five minutes |
| `capability_disabled` | The switch or the passphrase is missing for the worker |
| `browser_missing` | Do step 2 of [turning it on](#turn-on-the-session-export) |
| `export_failed`, `took_too_long` | The login or the export did not work, or it took more than ten minutes |
| `login_not_ended` | The browser of the export did not end, so the export does not count. The operator waits until it has ended. If this stays, restart the backend |
| `worker_stopped`, `interrupted` | The worker stopped before the end |

**No export is ever repeated by itself.** After the last four rows TaskBot may have signed in, but it keeps
no files. While an export runs, no new run starts.

### Where the files are

`%LOCALAPPDATA%\TaskBot\session-exports\<operator>\<WIB time>` on the PC of the worker. No API answer has
a path or anything from the files.

**Whoever has these files can use the shop account.** Do not copy them to a chat, a cloud folder or an
agent. Windows lets only your Windows account, the administrators and the system open them. The files are
not encrypted: every program that runs as you can read them too.

TaskBot keeps **one export per operator, for 24 hours**. The worker deletes the rest at its start, before
each export and every five minutes, also when the switch is off.

| When | What happens to the files |
| --- | --- |
| **The worker does not run** | Nothing is deleted. Files older than 24 hours stay until the worker starts again, although `GET /v1/session-exports` no longer lists them. Before you stop TaskBot for a longer time, delete the exports |
| **Another program has a file open** | That file stays, and the export with it. The worker tries again every five minutes. `DELETE` answers `409 session_export_in_use`: close the program and delete again. Some of the files may be gone by then |
| `TaskBot`, `session-exports` or the operator's folder is a link or a junction, or belongs to another account | TaskBot makes, lists and deletes nothing there (`503 session_exports_unavailable`, or `files_unavailable` for a job). Put a real folder back. What the link points to is left alone |
| You deleted them, on an SSD | Nobody can promise that the data is gone. To end the session itself, sign in to the shop again as that operator |

`DELETE /v1/session-exports/{export_name}` deletes an export now. It needs no passphrase.

`user_sessions.py` still works as before. Its files go to `reports/sessions`, and TaskBot never deletes them.

## Capture Rekap Penjualan

The API and the GUI can start what [`scripts/rekap_capture.py`](how-to-use-taskbot.md#capture-rekap-penjualan-for-review)
does, for one operator and one WIB day: sign in to the shop, open its report pages, and store how they are
built, without customer data. After the login it only reads. Off by default, and only you start one.

**A capture signs out every other session of that shop account**, also a manual sale in your own browser.
Do not start one while somebody sells by hand as that operator.

### Turn on the Rekap capture

1. Set up the [owner's passphrase](#turn-on-the-owner-confirmation), with migrations 011 and 012.
2. Set [`TASKBOT_REKAP_API_ORIGIN`](how-to-use-taskbot.md#run-the-rekap-shadow-check). The shop's address
   must start with `https://`.
3. Set `TASKBOT_API_REKAP_CAPTURE=1` for the API and the worker, then restart both. They also need the same
   `TASKBOT_OWNER_ACTION_VERIFIER`.

It uses the browser of the runs, so there is nothing to install. **To turn it off**, set the switch to 0 for
both.

### Start a capture

The GUI does these steps in [Shop tools](gui-user-guide.md#shop-tools). With the API:

1. Ask for a [confirmation](#how-a-confirmation-works) with the action `rekap_capture` and the day.
2. `POST /v1/operators/{operator_id}/rekap-captures` with an `Idempotency-Key`, the same `day`, the
   `challenge_id`, the text and the passphrase. It answers 202 with a job.
3. Read `GET /v1/rekap-captures/jobs/{job_id}` until it has ended.

The day is needed: a WIB day from 31 days ago to today. It stays the confirmed day, also when the capture
starts after midnight.

| Answer to the request | What to do |
| --- | --- |
| `409 operator_busy` | The operator has a running run. Wait until it ends |
| `409 operator_inactive` or `operator_without_credentials` | Correct the operator first |
| `409 shop_login_busy` | Another job that signs in to the shop is queued or running |
| `404 operator_not_found` | Write the ID exactly, with the same upper and lower case |
| `422 invalid_day` | Choose a day from 31 days ago to today |
| `503 rekap_search_unavailable` | No worker takes the customer number. Start the worker with the same switch, or capture without a search |

None of these signed in, and none used up a try of the passphrase.

| `result_code` of the job | Meaning |
| --- | --- |
| `completed` | The files are there |
| `incomplete` | The capture stopped early, and `counts.stopped_reason` says why. The files are there too |
| `leak_refused` | The check found customer data in the files, so nothing was stored. `leak_hits` says how many values each check found, and never which |
| `search_lost` | The worker no longer had the customer number. It did not sign in. Ask again with the number |
| `target_refused` | Step 2 of [turning it on](#turn-on-the-rekap-capture) is not right |
| `browser_missing` | Run `uv run --locked playwright install` |
| `capture_failed`, `took_too_long` | The capture did not work, or it took more than ten minutes |
| `operator_changed`, `operator_busy`, `journal_needs_check`, `previous_login_not_ended`, `expired`, `capability_disabled`, `login_not_ended`, `worker_stopped`, `interrupted` | The same as for a [session export](#start-an-export) |

**No capture is ever repeated by itself.** After `leak_refused`, `capture_failed`, `took_too_long`,
`login_not_ended`, `worker_stopped` and `interrupted`, TaskBot may have signed in, but it keeps no files.
While a capture runs, no new run starts.

### Search one customer number

Add `search` with all 16 digits to the request. The capture then types the number into the shop's search
field at the end, and `counts.search_rows` says how many rows the shop showed. **It does not open the
customer that it finds.** The detail in the files is that of the first customer of the day.

TaskBot sends the number to the worker once and keeps it only in memory: in the worker for five minutes at
most while the capture waits, then until the capture has ended. It is not in the database, a log, a file, a
command line or an answer, and no digest of it either. So when the number is lost, for example after a
restart of the worker, the job ends as `search_lost`.
**It never becomes a capture without the search.** Sending the same request again returns the first job and
does not change its search.

[How the number travels, and what this does not protect from](../activities/2026-12-24-rekap-capture.md)

### Where the captures are

`%LOCALAPPDATA%\TaskBot\rekap-capture\<WIB time>` on the PC of the worker, as from the command line:
`capture.json` and `README.txt`. No API answer has a path or anything from the files. **Review both before you
share them.** They stay until you delete them.

## Runs started outside the API

This history is off unless `TASKBOT_API_STANDALONE_RUNS=1` is set in `.env` when the API starts (default `0`). With it off, `GET /v1/standalone-runs` and `GET /v1/standalone-runs/{report_run_id}` answer `404` and are not in Swagger. A value other than `0`, `1`, `TRUE` or `FALSE` stops the API at start with a message naming the variable.

`GET /v1/standalone-runs` lists runs started with `main.py`, labelled "started outside the API". It reads only the `reports/` folder of this checkout, so a `main.py` run from another copy of TaskBot is not shown. It covers the last 7 days by default (`days`, 1 to 92, today included) and examines at most 1,000 run folders per request; beyond that `truncated` is `true`. Rows hold counts, statuses, times and operator labels only. Folders linked to an API run are left out, because those runs have their own routes. `GET /v1/standalone-runs/{report_run_id}` shows one run's per-operator counts; `409 report_unreadable` means its files are missing, too large or not plain files. TaskBot never deletes these folders: they are your files.

## Logging levels

`GET /v1/diagnostics/logging` shows the logging levels from the configuration the API process read at start: the console and file levels of run logs (`LOG_LEVEL`, `LOG_FILE_LEVEL`), and the fixed levels of the API server and the launcher output. Each level comes with its origin: `default` (nothing set), `configured`, `fixed`, or `unrecognized` (set to something that is not a level; the level is then `null` and the value is never shown). A run started with an unrecognized level fails to start its logs. The route is read-only, opens no database connection and answers with `Cache-Control: no-store`. It shows the API process's configuration, not that of a run already going or of a worker started with another environment. To change a level, edit the configuration on this PC and restart the backend.

The route is off unless `TASKBOT_API_DIAGNOSTICS=1` is set when the API starts (default `0`). With it off the route answers `404` and is not in Swagger. A value other than `0`, `1`, `TRUE` or `FALSE` stops the API at start with a message naming the variable.

## DB2 preview

The DB2 preview shows the database queue's customer selection for either area, as the terminal preview (`python -m src.database.customer_selection_preview`, [DB2 guide](db2-db6-operator-guide.md)) does, and compares it with a manual list or with itself later the same day. It is off unless `TASKBOT_API_DB2_PREVIEW=1` is set in `.env` when the API starts (default `0`). With it off the five routes below answer `404` and are not in Swagger. A value other than `0`, `1`, `TRUE` or `FALSE` stops the API at start with a message naming the variable.

Every route is read-only and uses the bearer token, the same separate SELECT-only preview login as the queue preview, and a 10-second statement timeout. Nothing in the queue changes. Every answer carries `Cache-Control: no-store`. [Preview login setup](#preview-the-queue-and-list-daily-updates)

- `GET /v1/operators/{operator_id}/db2-preview` returns one page of the whole classified list (`limit` 1 to 200, default 100; `offset` from 0), eligible rows first, with the counts of the whole list and an `order_token`. A different token or count on the next page means the list changed between pages; reload from offset 0. Rows follow `mask_nik` like the queue preview.
- `POST /v1/operators/{operator_id}/db2-preview/manual-comparison` compares a manual list (`customer_numbers`, one comma-separated string of at most 50,000 numbers, in the body) with the eligible preview. The list is never stored, logged or returned, and the answer holds counts and reasons only.
- `POST /v1/operators/{operator_id}/db2-preview/day-comparisons` opens a same-day comparison. `POST /v1/db2-preview/day-comparisons/{comparison_id}/close` reads again, after the operator's final database sync, and returns counts of added, removed and changed customers. `DELETE /v1/db2-preview/day-comparisons/{comparison_id}` discards it.

The outside area (`area=outside`) needs `inside_sales`, `outside_sales` (confirmed sales this WIB month) and `outside_state` (`open` or `closed`); the inside area refuses them (`422 outside_inputs_required` or `outside_inputs_not_allowed`). The closing call of an outside comparison takes the closing values.

The day comparison lives in the API process's memory only, as keyed fingerprints without customer numbers. There is one per operator (`409 comparison_open`), and it ends at the end of the WIB day, after 12 hours, or when the API restarts; after that, closing answers `404 comparison_not_found`. A closing read on another WIB day answers `409 wib_day_changed` and discards it. A failed closing read keeps it open.

`503 preview_unavailable` means the preview login is missing or cannot read the operator tables; `503 preview_timeout` means a read took longer than 10 seconds and was cancelled. Try again. Unknown operators and unsupported legacy tables answer as in the queue preview.

## Review an interrupted quota event

Open `GET /v1/recovery/events` in Swagger and use the event ID from the inventory. Look for **Needs receipt check**, **Confirmed**, or **Pending delivery**. An unreadable, busy or missing journal leaves the inventory incomplete. The other-journal count can include older CLI journals with a different operator ID. Interrupted runs appear separately with links to their run status.

Open `GET /v1/recovery/events/{event_id}` to see which details TaskBot can check. A report row, a quota change or a timestamp alone cannot establish what happened in the shop. Open the correct operator's **Rekap Penjualan** and match the customer and attempt. If you need the full customer number, use `GET /v1/recovery/events/{event_id}/customer-number` for that event only. The reveal works with masking enabled. Keep the full number out of screenshots, messages and saved notes.

Read the shop receipt down to the second. A receipt from before the attempt stays outside the window even if it is in the same minute. If an event has no valid start time, leave it open and review it with the owner. Never clear it with **Record no sale**.

The API and worker should run under the same Windows account. If a journal shows a different identity, check which account started TaskBot before drawing a conclusion. See [a journal that TaskBot cannot verify](#a-journal-that-taskbot-cannot-verify).

- **Record verified sale** — the shop receipt matches the attempt and you have confirmed its time.
- **Record no sale** — you verified that the customer did not buy in this attempt.
- **Deliver recorded outcomes** — the journal already contains the outcomes and they are ready to be sent.
- **Leave open** — the evidence is incomplete or uncertain.

`hold_reason` in the inventory and the detail says why the Rekap check left the sale open. `decision_recorded` means Rekap already settled it and TaskBot finishes the last steps by itself. `detail_pagination_unverified` means the detail in Rekap shows more than one sale or page, which TaskBot does not read, so compare the whole list yourself. It is `null` when Rekap has not looked at the sale.

### What the worker finishes by itself

The worker gives recovery a turn before every claim, and beside running runs when `TASKBOT_REKAP_SETTLEMENT=1`. It never logs in to the shop for this.

| What is open | Who acts | Queued run of that operator |
| --- | --- | --- |
| A sale with a known result, also after a crash | The worker writes it | Starts afterwards |
| A Rekap decision with steps left | The worker finishes it | Starts afterwards |
| An uncertain sale | The owner decides in Recovery | Waits until every such sale is decided |
| A journal that TaskBot cannot verify | The owner [checks the journal](#a-journal-that-taskbot-cannot-verify) | Waits. Only an empty journal of the Administrators group does not hold it |

`GET /v1/runs/{run_id}` of a queued run shows what it waits for in `counts.review.stop_cause`: `waiting_for_settlement` for the owner's decision, `waiting_for_delivery` for the worker, or `waiting_for_journal_check` for the owner's check of the journal. `hold_count` is the number of sales, or `null` when TaskBot cannot verify the journal. The runs of other operators do not wait for it. A new run starts only when the group of runs that sells now has ended.

A decision is refused only while that operator has a **running** run. With settlement on, it is served while other operators sell. With settlement off, it waits for the running group, and no run starts while a decision is still being written, because the selling runs then do not check a customer again before the sale.

With settlement on, each run also reads the quota journals of the other operators on this PC, before it chooses customers and again before each sale. If one of them stays unreadable for 5 seconds, or belongs to an unexpected account, the run stops before the sale. Check that journal first, as described below.

### A journal that TaskBot cannot verify

The inventory shows `identity_mismatch` (**Wrong Windows account for recovery** in the GUI) or `unreadable`. The worker does not open such a journal for writing, and also not one behind a link. It undoes a write that a crash cut short only when the files are your own.

Never delete the folder or a file in it. It can hold the only record of a sale.

1. Let the running runs end and stop the backend.
2. See who owns the files:

   ```powershell
   Get-ChildItem "$env:LOCALAPPDATA\TaskBot" -Filter quota-recovery | Get-Acl | Format-Table Owner
   Get-ChildItem "$env:LOCALAPPDATA\TaskBot\quota-recovery" -Recurse | Get-Acl | Format-Table Owner
   ```

3. Continue by the owner that you see:
   - **`BUILTIN\Administrators`.** TaskBot was once started as administrator. Copy the `quota-recovery` folder to a private place first. Then give the files back to your account. If Windows refuses, repeat it in a PowerShell window that you open as administrator with the same Windows account.

     ```powershell
     icacls "$env:LOCALAPPDATA\TaskBot\quota-recovery" /setowner "$env:USERNAME" /T
     ```

   - **Another account.** Change nothing. Find out which account started TaskBot, and use that account.
   - **Your own account, but still `unreadable`.** The file is damaged or a link. Keep it and have it reviewed. That operator's sales must be compared with Rekap Penjualan.
4. Start the backend normally, not as administrator. The Recovery page then shows the journal, and the queued run goes on by itself.

### Enable recovery actions

Windows owners can follow the [backup, migration and activation walkthrough](recovery-activation.md).

1. Stop the API and worker between runs. After migration 007, have the schema owner apply
   [008-recovery-actions.sql](../../db_query/migrations/008-recovery-actions.sql) to the same database.
   Run `SELECT taskbot_app.grant_recovery_access('<DB_API_USER>', '<DB_USER>');`
   with your API and worker role names. Keep the quota writer login out of the API.
2. Set `TASKBOT_API_RECOVERY_ACTIONS=1` for both processes and restart both.
   The default is off. The event detail reports `actions_enabled` for the API.
   Use the updated GUI. A job that stays queued needs a running worker with the switch enabled.
3. From Swagger, send a new UUID in `Idempotency-Key`. Under
   `/v1/recovery/events/{event_id}/`, POST `confirmed`, `no-sale` or `drain`
   with the selected `operator_id` and `expected_state`. For `needs_receipt_check`
   include either `receipt_time` with seconds and offset (confirmed) or
   `decision` set to `no_sale` (no-sale). Drain requires a confirmed or pending
   delivery event and delivers all recorded outcomes for that operator.
4. HTTP 202 queues a job. GET `/v1/recovery/jobs/{job_id}` using the key as the job ID.
   Exact replay returns 200. A changed request with the same key returns 409.
   The worker refuses requests over ten minutes old, stale events and operators with a
   running run. A queued run does not count: it waits for this decision.
   After **no sale**, a queued run can start at once and sell to that customer again.
   After `check_required`, inspect current evidence and delivery status before deciding again.
   A crash can leave a decision recorded with delivery still pending. Never resubmit a sale to check it.
5. To disable, let jobs settle before switching both processes off. Keep the job history.
   [Rollback](../../db_query/migrations/008-recovery-actions.undo.sql) removes that history
   and requires a separate backup and approval.
6. For the owner's reviewed no-sale with a report correction, add migration 009 and
   `TASKBOT_REKAP_MANUAL_CORRECTION=1`. See
   [How to review and correct an unverified sale](how-to-correct-an-unverified-sale.md).

## Queue all operators

Send `POST /v1/runs` with bearer auth and a new `Idempotency-Key` of 8–128 characters. This queues work for the worker, which may sell once it claims a run. Start with the configured dummy shop when testing.

### Input mode

When the switch is off, each operator with an inline list gets a batch using the same intake rules as the batch endpoint. Other eligible operators can use their one open batch. Send `{}` to consider all operators and use only open batches.

An inline list creates a new batch even if that operator already has an open one. Once the queued or running job finishes, a later run-all request without an inline list skips that operator as `batch_ambiguous` if both batches are still open. Run-all can select the remaining batch after one finishes. Inline intake errors such as `empty_list` and `too_many_entries` return the same `422` response as the batch endpoint.

```json
{
  "customer_numbers": {
    "operator_01": "0000000000000001,0000000000000002"
  },
  "max_items": 1
}
```

### Database mode

When the switch is on, `{}` selects inside Lowokwaru. To choose outside, include each requested operator's confirmed inside and outside sales for the current WIB calendar month and its closure state. The query offers outside customers after the eligible inside queue is exhausted, subject to the 50% ceiling and closure. The projected share is logged as a warning when it reaches 30%. `first_processing_day` selects the month-start priorities. The same area and sales fields apply to `POST /v1/operators/{id}/runs`, where `outside_sales` is a single object and `source` is `database_queue`.

For a new single-operator database run, the API checks `database_queue_disabled` before `operator_inactive` or `operator_without_credentials`. When replaying a single-operator request under an old `Idempotency-Key`, preserve the original fields. Adding explicit `"area": "inside"` changes the stored request digest.

```json
{
  "area": "outside",
  "operator_ids": ["operator_01"],
  "outside_sales": {
    "operator_01": {"inside": 20, "outside": 3, "closed": false}
  },
  "max_items": 1
}
```

### Named batches

`batch_ids` names one open batch per operator and works with the switch on or off. The runs are queued in one transaction, so the worker claims them together and runs them in parallel up to `max_concurrent_accounts`. Only `max_items` is allowed beside it, and `mode` in the answer is `input`.

```json
{
  "batch_ids": {
    "operator_01": "00000000-0000-4000-8000-000000000001",
    "operator_02": "00000000-0000-4000-8000-000000000002"
  },
  "max_items": 1
}
```

If one operator or batch cannot run, nothing is queued. The `409` names the operator with a reason such as `operator_busy`, `batch_not_found` (also when the batch belongs to another operator) or `batch_finished`. No other batch is used instead. Omit `batch_ids` when no batch is named: `null` or an empty map returns `422`, so it cannot become a run of all operators.

### Results and replays

- `202` returns the mode, the queued runs and per-operator skips such as `operator_busy`, `no_open_batch` or `batch_ambiguous`. Use the exact registered operator IDs in filters and maps.
- An empty `customer_numbers` or `outside_sales` map is equivalent to omitting the field for mode validation and idempotency, also beside `batch_ids`. This does not apply to `batch_ids` itself.
- Fields for the other mode return `409 field_not_allowed_in_mode` with the active mode. If an explicitly named operator cannot run, the whole request fails with `409`.
- The same key and body return `200` with the same run IDs, their current status and the original mode. Skips are returned on the initial submission. Changing the body for an existing key returns `409 idempotency_key_reused`.
- `409 nothing_to_run` creates zero children and does not reserve the key. The same request can queue work later if eligibility changes.
- The worker still applies the account cap and claims one run per operator in each process. Area and outside sales stay with each operator. The process groups runs by source and `first_processing_day`.

[Run-all and switch evidence](../activities/2026-11-30-api-run-all-and-database-switch.md)
