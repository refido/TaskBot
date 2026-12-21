# Operator API phases A0–A5 · Settings, operators, batches and runs over HTTP

- **What is true now.** The operator API is implemented on branch `feature/operator-api`, stacked on `docs/plan-operator-api`, from `forge` at `023b2e9`. [Plan](../plans/2026-11-28-plan-operator-api.md) · [Owner answers API Q1–Q12](../plans/2026-11-26-plan-owner-questions-and-answers.md#operator-api-plan-questions)
  - **Database.** The schema `taskbot_app` has an undo file and a grants file (A2).
  - **API and Swagger.** A FastAPI app serves 16 routes under `/v1`, with Swagger UI at `/v1/docs` (A3–A4).
  - **Controllers.** A service layer, `src/controllers`, sits between the routes and the model.
  - **Credentials.** Operator emails and PINs are stored encrypted.
  - **Import.** `scripts/import_env_settings.py` copies today's `.env` values into the database once.
  - **Worker.** `api_worker.py` executes queued runs through the CLI's own account runner (A5).
  - **Launcher.** `taskbot_serve.py` starts the API and the worker together.
- **The CLI is unchanged.** No existing source file changed behavior. `main.py`, the account runner, the reporter, the journal and the writer are untouched. The one edited existing source is a docstring (`src/api/__init__.py`).
- **Checks.**
  - **Full suite.** The same 55 failing test IDs as the baseline ([F289](#f289--verified--the-full-suite-keeps-the-same-55-failures)).
  - **New tests.** 22 new tests pass ([F284](#f284--verified--intake-queue-retries-retention-and-import-on-postgresql), [F285](#f285--verified--the-http-contract-and-swagger-ui-driven-by-playwright)).
  - **CLI and API equal.** The same synthetic customers through `NIK_1` and through the API give the same shop events, receipts, operator rows and report files ([F287](#f287--verified--the-same-customers-through-the-cli-and-through-the-api-give-the-same-result)).
  - **Crash.** A worker killed after the shop confirmed a sale leaves exactly one receipt ([F288](#f288--verified--a-crash-after-the-shop-confirmed-a-sale-never-sells-twice)).
- **Not done.** A6 (quota recovery, database init and sync-report over HTTP) and A7 (the pilot). Two checks are open, both listed in [Open items](#open-items): the supervisor loop has no end-to-end run, and the schema has not been applied to a real database.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline forge..feature/operator-api
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: `297 files already formatted`, `All checks passed!`, `Success: no issues found in 294 source files` and `Summary: 0 issues in 0 files`.

**Verification folder.** `api-a0a4-a632230` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification`:

- **Snapshots.** `reference` holds the branch base `a632230`. `current` holds the working tree, exported without any dotenv file. The `004` SQL files are copied in separately, because `db_query/` is git-ignored.
- **Suite runner.** `suite.ps1` runs pytest in a snapshot, with `PYTHON_DOTENV_DISABLED=1`, against a fresh `taskbot_quota_test_` database.
- **Other scripts.** `api_e2e.py` and `api_crash.py` (run by `e2e.ps1` and `crash.ps1`) drive the dummy shop. They reuse the Phase 1 harness (`shop.py`, `entry.py` and the rest), copied from `structure-r9api-b11b060d`; `entry.py` gained a worker mode. `server_smoke.py` starts `api_server.py` as in production. `compare_junit.py` compares two suite runs by test ID.

```powershell
$v = "$env:LOCALAPPDATA\TaskBot\phase1-pg18\verification\api-a0a4-a632230"
powershell -File "$v\suite.ps1" -Stage current -Label <new label> tests/contract/test_api_app_store_postgres.py tests/contract/test_api_http.py tests/contract/test_api_openapi.py
powershell -File "$v\e2e.ps1"      # $env:E2E_CASE = 'updates' for the second case
powershell -File "$v\crash.ps1"
```

## F281 · VERIFIED · No restructuring or database phase blocks this work

**Claim.** The owner asked whether the API must wait for the restructuring and database plans. It does not.

- **R10.** It only removes the old import paths, and the new code imports only the new paths (`src.business_workflow`, `src.database`, `src.reporting`, `src.shared`).
- **Database queue (DB6).** The DB6 cutover gates only the `database_queue` run source. That source is off by default (`runtime_setting.database_queue_enabled`), and the API refuses it while off.
- **Normalized schema.** It is not touched. `taskbot_app` is a separate schema and joins `taskbot_db3` later on `legacy_table`.
- **Schema method.** The schema follows Database Q11: numbered plain SQL with an undo file.

**Evidence.** `rg "^from src\.|^import src" src/api/http src/controllers api_worker.py api_server.py` lists only those packages. `git diff --stat a632230` shows no change to `main.py` or to `src/business_workflow`, `src/web_automation`, `src/reporting` or `src/database/operator_quota_store`.

## F282 · VERIFIED · The approved dependencies install on Python 3.14

`uv add` locked fastapi 0.165.0, uvicorn 0.55.0, cryptography 50.0.2 and pydantic 2.14.4 (commit `3b92cd9`). `uv sync --locked` passes, and all four import on Python 3.14.2. FastAPI also brings in opentelemetry-api 1.45.2.

## F283 · VERIFIED · The schema applies and undoes cleanly on the test instance

Every PostgreSQL test applies `004-taskbot-app.sql` to a fresh `taskbot_quota_test_` database and runs the undo file at the end. `test_schema_undo_and_reapply` undoes the schema, checks that `taskbot_app` is gone and the operator tables are untouched, applies it again and reads settings version 1.

These were disposable databases, so the Q11 backup step had nothing to save. Applying the schema to a real database, with a backup first, is the owner's step ([Open items](#open-items)).

## F284 · VERIFIED · Intake, queue, retries, retention and import on PostgreSQL

`tests/contract/test_api_app_store_postgres.py` has 12 tests, all on synthetic values. They show:

- **Intake (API Q5).** Every reason to skip works, and the stored rows hold no value for invalid or empty entries:
  - an empty entry;
  - a value with a leading space (no trimming);
  - 15 or 17 digits;
  - a non-ASCII digit;
  - a duplicate;
  - a number already in an `OPERATOR_n` table, registered as an operator or not;
  - a number queued in another batch.
- **Concurrent intake.** Eight concurrent requests with one `Idempotency-Key` create exactly one batch. The same key with another list returns `idempotency_key_reused`.
- **Failed intake.** A failure after the batch row leaves zero rows.
- **Size limit.** A list of 50,000 entries is accepted, and 50,001 returns `too_many_entries`.
- **Run queue.**
  - Claims go oldest first, one run per operator.
  - A batch takes one open run at a time.
  - A cancel works only while the run is queued.
  - `database_queue` is refused while switched off.
  - A run for an operator without credentials is refused.
- **Item outcomes (API Q10, Q12).**
  - A number that gained a row after intake is skipped as `already_in_database` when the run starts.
  - An unreached item returns to `pending`.
  - An `error` is retried until the third attempt.
  - A finished batch loses its items, and its counts stay.
  - Retention deletes a summary older than 90 days.
- **Settings.** A change needs the current version (412 otherwise) and is recorded in the history.
- **Import of `.env` values.** The import creates two operators with encrypted credentials and the right tables. It turns `NIK_1` into a batch, skipping a customer already in the database. Running it again updates the operators and creates no second batch.

## F285 · VERIFIED · The HTTP contract and Swagger UI, driven by Playwright

`tests/contract/test_api_http.py` (7 tests) starts Uvicorn on loopback and uses Playwright's `APIRequestContext` (API Q8). It shows:

- **Token.** Every data route returns 401 with `WWW-Authenticate: Bearer` without a token or with a wrong one.
- **No values in errors.** A 422 never echoes the rejected value. A customer number sent as a JSON number and an unexpected `pin` field appear only as `string_type` and `extra_forbidden`.
- **Body limit.** A body over 1 MiB returns 413.
- **Main flow.** The flow covers operator, batch (201, replay 200, reused key 409), masked items, run (202 with `Location`), `run_not_started` and cancel.
- **Settings.** `ETag`/`If-Match` returns 412 on a stale version, and a non-loopback `http://` URL returns 422.
- **Run totals and items.** They show only the run's operator, even when the report folder holds two operators.
- **Swagger UI.** A Playwright page loads Swagger UI with the pinned assets and shows **Authorize**.

`tests/contract/test_api_openapi.py` (3 tests) shows that the committed `docs/api/openapi.json` equals the generated document. It also shows that every route except health declares the bearer scheme, that every 422 uses the project's `ErrorResponse` (no `HTTPValidationError`), and that all examples are synthetic.

## F286 · VERIFIED · The API runs as in production, and the API login cannot read credentials

`server_smoke.py` sets up a production-like run on the test cluster:

1. It creates a disposable database and login and applies `004-taskbot-app.sql`.
2. It applies `004-taskbot-app-grants.sql`. The first version took psql variables; the [owner's run](#f291--verified--the-grants-file-and-the-import-script-failed-on-the-owners-first-run-now-fixed) replaced them with a function.
3. It starts `api_server.py` from the snapshot with no dotenv file, with the password in a passfile.

Result:

```text
HEALTH 200 {"status":"ok"}
PATCH settings 200 … POST operator 201 … PUT credentials 204 … POST batch 201 … POST run 202 … DELETE batch 204
CIPHERTEXT readable by API login: False 42501
SMOKE PASS
```

**What it found.** The first run failed with `permission denied for table operator_credential`. `INSERT … ON CONFLICT DO UPDATE` reads `EXCLUDED`, and PostgreSQL then requires SELECT on the ciphertext columns, which the API login must not have. The tests had connected as the cluster admin and missed it. `upsert_credentials` now runs `UPDATE`, then `INSERT` when no row changed. Callers hold the operator row lock, so the two statements cannot race. The smoke test then passed, and so did the 37 API tests. The database and the login are dropped at the end.

## F287 · VERIFIED · The same customers through the CLI and through the API give the same result

`api_e2e.py` runs the same customer list twice on the dummy shop, with the Phase 1 harness (fixed clock, the fixture puzzle result, network blocked except the shop). Both runs start from empty operator tables, so every customer is new.

- **CLI run.** The list goes in as `NIK_1`, through `main.main()`.
- **API run.** It goes through the controllers:
  1. settings;
  2. an operator with encrypted credentials;
  3. batch intake;
  4. queueing the run;
  5. the worker's `claim_runs`;
  6. `api_worker.execute` in a child process.

```text
common (8 customers, every pre-sale dialog route):
BATCH 8 8 {}
API RUN ['completed', None, '20261123_120000_ab01', 'completed', 'successful'] BATCH ['finished', 8, 0, …] ITEMS LEFT 0
EQUAL ledger True | EQUAL rows True | EQUAL jsonl True | EQUAL files True | EQUAL run_status True | EQUAL outcome True
RECEIPTS 8 8

updates (6 customers: four customer-data updates, a closed reminder, one after it):
JSONL … ['close', 'skipped_need updated customer data'] …
EQUAL ledger True | EQUAL rows True | EQUAL jsonl True | EQUAL files True | EQUAL run_status True | EQUAL outcome True
RECEIPTS 5 5
```

`rows` compares every operator-table column except `CREATED_TIME` and `UPDATED_TIME`. For a new customer the database sets those columns to the current time. `files` compares the list of report files, not their bytes. The logs differ by design, because the API run logs its run IDs.

The worker's exit code was 1 for `completed_with_errors`, where the CLI exits 0. It now exits non-zero only for `failed`, like `main.py`.

## F288 · VERIFIED · A crash after the shop confirmed a sale never sells twice

`api_crash.py` kills the worker process right after the shop confirmed the sale (`Q_CRASH=after_confirm`, `os._exit(77)`). It then queues two more runs of the same one-customer batch:

```text
CRASH   exit 77 recovered by supervisor 1 run ['needs_review', 'worker_stopped_during_run'] receipts 1 quota None
RECOVER exit 1  run ['needs_review', 'previous_quota_recovered'] receipts 1 quota 1
AFTER   exit 0  run ['completed', 'nothing_to_process'] batch ['finished', 0, {… 'skip_reasons': {'already_in_database': 1}}] receipts 1 quota 1
```

1. **The crashed run.** It becomes `needs_review`.
2. **The next run.** The quota journal recovers the sale and the run stops for review without a new sale (`previous_quota_recovered`).
3. **The run after that.** It finds the customer's new row and skips them.

The result is one receipt and quota 1.

## F289 · VERIFIED · The full suite keeps the same 55 failures

`compare_junit.py` compared `base-full` (reference `a632230`) with `full` (the working tree before the import script):

```text
tests: 1499 -> 1519 | failing: 55 -> 55
same failing tests: True | new failures: [] | now passing: [] | vanished tests: []
new tests: 20 {'passed'} | skipped: 0 -> 0
message changed: 10 tests (test_database_setup_lifecycle ×9, test_operator_database ×1)
```

The 10 changed messages differ only in the snapshot folder of a path (`reference\` → `current\`) and in a generator's memory address. For example:

```text
BEFORE: AttributeError: <module '…operator_store' from '…\reference\src\database\…'> has no attribute 'register_private_values'
AFTER:  AttributeError: <module '…operator_store' from '…\current\src\database\…'> has no attribute 'register_private_values'
```

The cause of each failure is unchanged. The run on the final code is recorded under [Final full-suite run](#final-full-suite-run).

## F290 · VERIFIED · The HTTP process loads no browser and no sale code

Importing `api_server` and building the app loads none of the following modules: `playwright`, `cv2`, `numpy`, `src.business_workflow`, `src.web_automation`, `src.puzzle_solving`, `src.controllers.run_execution` and `main`. A check of `sys.modules` after `create_app(...).openapi()` prints `[]`. Only the worker process imports the sale code, through `api_worker.py`, which follows the `command_line` import rule.

## Changes from the plan

- **The worker starts one child process per group of runs.** The plan had one long-lived process with threads and a settings seam in existing code (A1).
  - **The child.** It reads the run's settings, operators and decrypted credentials from the database into its own environment, the way `main()` loads `.env`. It removes every `.env` value the database now owns, passes the customer numbers in memory, and runs the CLI's `process_accounts` with one shared pacing limiter.
  - **What this saves.** A1 is no longer needed, so no existing code changed, and masking, logging and pacing per run behave exactly as in a CLI run.
  - **The cost.** One group runs at a time. A run queued while another group runs waits for it to finish.
- **Swagger UI and the OpenAPI document need no token.** A browser cannot send a bearer header when it opens a page. Both hold only the contract and synthetic examples. The API listens on loopback only, and `TASKBOT_API_DOCS=0` hides both. Every data route still requires the token.
- **Settings use `PATCH /v1/settings`** with `If-Match`, not `PUT`, because a request sends only the fields to change.
- **“Already in the database” checks every existing `OPERATOR_n` table** in `public`, registered as an operator or not, as API Q5 asks (“both operator_n tables”).
- **`run_execution` holds the worker's database steps only.** The sale code is imported by `api_worker.py`, a composition root like `main.py`.

## Open items

- **A6.** Quota recovery (`list`, `drain`, `confirmed`, `no-sale`), database init and sync-report over HTTP are not implemented yet.
  - **Why they wait.** They write the operator tables, which the API login cannot. They should run through the worker or with the writer login.
  - **Decision needed.** Which of the two, decided when A6 starts.
- **The supervisor loop is UNVERIFIED end to end.** `claim_runs`, `recover_interrupted_runs` and the `--execute` child are verified (F284, F287, F288). The loop that ties them together (`api_worker.py` without arguments) was not run against the dummy shop, because the harness's fixture puzzle and network block are installed in `entry.py`, not in the loop's child.
- **The import script ran only on synthetic values** (F284). Running it on the real `.env` is the owner's step.
- **Applying 004 and its grants to a real database** needs a backup first (Database Q11), and the owner runs it. Call `taskbot_app.grant_access` again after a new operator table exists.
- **A7 pilot.** One operator uses the API on normal days.

## Final full-suite run

`full-final`, on the final code (the import script, the credential-write fix and the run-totals filter included), against `base-full`:

```text
tests: 1499 -> 1521 | failing: 55 -> 55
same failing tests: True | new failures: [] | now passing: [] | vanished tests: []
new tests: 22 {'passed'} | skipped: 0 -> 0
```

`message_diff.py` removes the snapshot folder name and memory addresses. One message still differs. In `test_network_diagnostics_log_only_sanitized_metadata_and_timing`, pytest lists the same five set items in another order. R9 recorded the same variation ([R9 F259](2026-11-27-structure-r9-read-only-api.md#f259--verified--adding-the-api-changed-no-output-and-no-test)). No failure changed cause.

## F291 · VERIFIED · The grants file and the import script failed on the owner's first run; now fixed

**What happened (2026-11-29).** The owner backed up the database, applied `004-taskbot-app.sql` and added the bootstrap values to `.env`. Two steps then failed:

- **Grants file.** In pgAdmin it stopped at `syntax error at or near ":"` (SQLSTATE 42601). It used psql variables (`:"api_role"`), which pgAdmin does not support, although Database Q11 allows running these files in pgAdmin. The file ran inside `BEGIN`, so nothing was granted.
- **Import script.** `scripts/import_env_settings.py .env --include-customer-lists` stopped at `unrecognized arguments: .env`. The script accepted the path only as `--env-file`.

**Fix.**

- `004-taskbot-app-grants.sql` is now plain SQL. It creates `taskbot_app.grant_access(api_role, writer_role)`, which is called with `SELECT`. The function checks that both roles exist and differ. It grants `CONNECT` on the database and every right listed in the file. It grants `SELECT ("NIK")` on every existing `OPERATOR_n` table, so a later call also covers new tables. The undo file removes the function with the schema.
- The import script takes the path as an optional positional argument or with `--env-file`. A missing file gets a short message.

**Evidence.**

- **Grants, run as pgAdmin runs them.** `server_smoke.py` executes the file as plain SQL with psycopg2, then calls the function on a disposable database and login:

  ```text
  GRANTS unknown role refused: ERROR:  Role "no_such_role_x" does not exist. Create it first (step 1).
  GRANTS same role twice refused: ERROR:  DB_API_USER must be a login separate from DB_USER.
  GRANTS call 1 Granted: <api login> (API) and postgres (writer); 2 operator tables readable by <api login>.
  GRANTS call 2 Granted: <api login> (API) and postgres (writer); 2 operator tables readable by <api login>.
  … every route as in F286 …
  CIPHERTEXT readable by API login: False 42501
  SMOKE PASS
  ```

- **Import.** `import_smoke.py` runs the script as the owner would, with a synthetic dotenv file passed as a positional path:
  - **First run.** It creates two operators with credentials and copies the settings. `NIK_1` becomes a batch of 3 entries: 1 pending, 1 `invalid_format` and 1 `already_in_database`.
  - **Second run.** It updates both operators and adds no batch.
  - **Output.** It never contains the email or PIN.
- **Missing file.** A path that does not exist gives `error: No such file: …` with exit 2.

## Rollback

Delete branch `feature/operator-api`. Nothing outside the new files depends on it. If the schema was applied to a database, run [the 004 undo](../../db_query/migrations/004-taskbot-app.undo.sql) after a backup.

Python 3.14.2, PostgreSQL 18.4, FastAPI 0.165.0, Uvicorn 0.55.0, Pydantic 2.14.4, cryptography 50.0.2, Ruff 0.17.6, mypy 2.4.1, Playwright for Python from the locked `pytest-playwright`, markdownlint-cli2 0.24.2.
