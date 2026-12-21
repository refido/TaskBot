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
2. Run the read-only checks below. Require PostgreSQL 17 or newer and both `can_read` and `can_delete` for the writer on both operator tables. Record the table and schema owners. Have the DBA review any missing privilege before proceeding.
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

The API and worker should run under the same Windows account. If a journal shows a different identity, check which account started TaskBot before drawing a conclusion.

- **Record verified sale** — the shop receipt matches the attempt and you have confirmed its time.
- **Record no sale** — you verified that the customer did not buy in this attempt.
- **Deliver recorded outcomes** — the journal already contains the outcomes and they are ready to be sent.
- **Leave open** — the evidence is incomplete or uncertain.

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
   The worker refuses requests over ten minutes old, stale events and busy operators.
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

### Results and replays

- `202` returns the mode, the queued runs and per-operator skips such as `operator_busy`, `no_open_batch` or `batch_ambiguous`. Use the exact registered operator IDs in filters and maps.
- An empty `customer_numbers` or `outside_sales` map is equivalent to omitting the field for mode validation and idempotency.
- Fields for the other mode return `409 field_not_allowed_in_mode` with the active mode. If an explicitly named operator cannot run, the whole request fails with `409`.
- The same key and body return `200` with the same run IDs, their current status and the original mode. Skips are returned on the initial submission. Changing the body for an existing key returns `409 idempotency_key_reused`.
- `409 nothing_to_run` creates zero children and does not reserve the key. The same request can queue work later if eligibility changes.
- The worker still applies the account cap and claims one run per operator in each process. Area and outside sales stay with each operator. The process groups runs by source and `first_processing_day`.

[Run-all and switch evidence](../activities/2026-11-30-api-run-all-and-database-switch.md)
