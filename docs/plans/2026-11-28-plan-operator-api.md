# Operator API plan · Run TaskBot through an API, with settings in the database and Swagger docs

- **Goal.** Everything the CLI and `.env` do today becomes reachable through a local HTTP API, which a GUI then uses. Operators, credentials and runtime settings live in the database and can be changed through the API without a restart. Customer numbers arrive as batches instead of `NIK_n` lines, and only customers not yet in the database are processed.
- **How.** Three layers, in the owner's words “model, controller, API” ([pattern](#layers-model-controller-api)). The HTTP layer calls controllers. The controllers read and write the database. A separate worker process executes the queued runs through the existing account runner. Swagger UI and the OpenAPI document are generated from the same typed route definitions.
- **Status 2026-12-19.** A0–A5 are merged into `forge`, and the owner's review of them is still open. A6 includes recovery review and [optional worker actions](../guides/operator-api-guide.md#enable-recovery-actions). Database init and report re-sync remain open. A7, the acceptance pilot, has no complete evidence yet.
- **Status 2026-12-21.** The owner reports the recovery actions activated on the installation. All 39 operations of the default spec passed a real-HTTP check on synthetic data ([#19 matrix](../activities/2026-12-20-recovery-handoff.md#default-api-operations)). Database init and report re-sync are parity P6. [Open-work register](../activities/2026-12-21-plan-handoff-recap.md#2-open-work-register)
- **Status 2026-12-22.** The operation matrix covers the 39 default operations. Another **18** need a switch and are not covered: 5 DB2 preview, 1 diagnostics, 2 standalone runs and 10 recovery ([F809](../activities/2026-12-22-plan-audit.md#f809--verified--eighteen-switch-gated-operations-are-outside-the-matrix)). Extending the matrix needs no owner decision and goes before new routes. Database init and report re-sync need the shared job table first ([F810](../activities/2026-12-22-plan-audit.md#f810--verified--the-shared-job-table-the-parity-plan-builds-on-does-not-exist)).
- **Status 2026-12-23.** The operation matrix covers every published operation: 41 default and 18 behind a switch. A new route without a check now fails the tests, also without a database. Database init and report re-sync (parity P6) are still open and add their own operations to the matrix. [Activity doc](../activities/2026-12-23-api-operation-matrix.md)
- **Status 2026-12-23, owner confirmation.** The shared passphrase check for actions that sign in to the shop (parity I2) is built and off without `TASKBOT_OWNER_ACTION_VERIFIER`. It adds two operations, so the matrix covers 41 default and 24 switched operations. No action uses it yet. [Activity doc](../activities/2026-12-23-owner-action.md)
- **Status 2026-12-23, maintenance.** Database init and report re-sync (parity P6) are built and off by default. They add four operations behind `TASKBOT_API_DB_MAINTENANCE`, so the matrix covers 41 default and 22 switched operations. [Activity doc](../activities/2026-12-23-database-maintenance.md)
- **Status 2026-12-24.** Database init and report re-sync, the session export (P10) and the Rekap capture (P11) are built and off by default. The operation matrix covers all 71 published operations: 41 default and 30 behind a switch. No record says that migrations 011 and 012 are installed on the owner's PC. [Session export](../activities/2026-12-23-session-export.md) · [Rekap capture](../activities/2026-12-24-rekap-capture.md)
- **Evidence of A0–A5 (2026-11-28).** The CLI was unchanged, and the full suite had the same 55 failures, repaired later in test migration T1. The same customers through `NIK_1` and through the API give the same shop receipts, operator rows and report files. Owner answers API Q1–Q12 apply. [Activity doc](../activities/2026-11-28-operator-api-a0-a5.md) [Owner answers](2026-11-26-plan-owner-questions-and-answers.md#operator-api-plan-questions) · [First review](#review-of-the-first-draft) · [Second-revision findings](#findings-for-the-second-revision)
- **Related.** [Owner decisions](2026-11-26-plan-owner-questions-and-answers.md) · [Project structure plan](2026-11-25-plan-project-structure.md) (allowed imports, R9) · [Database plan](2026-11-25-plan-database-customer-selection.md) (Q10, Q11, Q13, DB6) · [R9 read-only API](../activities/2026-11-27-structure-r9-read-only-api.md) · [Quota crash recovery](../activities/2026-11-23-quota-crash-recovery.md)

## Waiting on the owner

### Not finished

- **A0–A5 review.** Review the implementation and its evidence. The doc lists five deliberate changes from this plan: the worker starts one child process per group of runs (no A1 seam needed), docs routes need no token, settings use `PATCH`, the intake checks every `OPERATOR_n` table, and `run_execution` holds only database steps. [Activity doc](../activities/2026-11-28-operator-api-a0-a5.md#changes-from-the-plan)
- **A6** is partly built and **A7** has no complete acceptance evidence. The worker executes A6 jobs (DEC-045). The remaining A6 work is tracked in the [parity plan](2026-12-06-plan-cli-api-gui-parity.md). [Phases](#phases-proof-and-rollback)

- **Run-all and the database switch.** See the [November 30 activity](../activities/2026-11-30-api-run-all-and-database-switch.md) for the implementation, owner decisions and verification.

### Questions

[API Q14 · GUI repository and architecture](2026-11-26-plan-owner-questions-and-answers.md#operator-api-q14--gui-repository-and-architecture) was answered on 2026-12-01 (DEC-042). The owner answered [API Q13 · Database-queue switch](2026-11-26-plan-owner-questions-and-answers.md#operator-api-q13--database-queue-switch) on 2026-11-30. The owner answered API Q10–Q12 on 2026-11-28, each as suggested. The three questions were:

- **API Q10:** a fully processed batch is deleted (API Q5), but numbers are kept 90 days (API Q4). How do the two rules fit together?
- **API Q11:** how are operator emails and PINs stored once they move into the database?
- **API Q12:** does a technical failure (error, unsolved puzzle) count as processed, or does it go back to the queue?

### Confirmations

- Implementation follows the branch model: one task branch from `forge` per phase, merged back into `forge` after approval.
- The CLI keeps working unchanged and keeps reading `.env`. Whether the CLI later reads the database settings too is a separate decision ([open items](#open-items)).
- The approved test files (API Q8) cover the larger scope of this revision: settings, operators and batches. Any further test file is asked for first.

## Why only six variables were API-facing, and what changes now

The first revision treated the API as a way to submit customer lists, so only the variables a request touches counted. API Q1 widens the goal to everything the CLI and `.env` do. That calls for a different rule. **A value moves to the database unless it is needed before the database can be reached, or it protects the database's contents.**

A correction on why `.env` changes hurt: TaskBot has no build step. `.env` is read once, when `main()` starts (`load_environment`), so a change needs a restart, not a rebuild ([F275](#f275--verified--a-change-to-env-needs-a-restart-not-a-rebuild)). For a one-shot CLI a restart is free. For a long-running API and worker it means stopping work, so database settings that are read at the start of each run are the right fit.

### All 31 variables of `.env.example`

| Group | Variables | New home | Reason |
| --- | --- | --- | --- |
| **Customer input** (2) | `NIK_1`, `NIK_2` | `taskbot_app.customer_batch` and `batch_item`, created by `POST …/batches` | Changes daily. [Batches](#customer-batches-replace-nik_n) |
| **Operators** (8) | `OPERATOR_n_ID`, `NAME_OPERATORS_n`, `EMAIL_n`, `PIN_n` | `taskbot_app.operator` and `operator_credential`, managed through operator CRUD | API Q3: a normalized registry. Email and PIN are write-only through the API, and their storage form is API Q11. |
| **Runtime settings** (6) | `URL_APPLICATION`, `HEADLESS`, `MASK`, `MAX_CONCURRENT_ACCOUNTS`, `CUSTOMER_UPDATE_MIN_INTERVAL_SECONDS`, `CUSTOMER_UPDATE_JITTER_SECONDS` | `taskbot_app.runtime_setting`, managed through `GET`/`PUT /v1/settings` | Read by the worker at the start of each run, so a change needs no restart. |
| **Per-run choices** (2) | `USE_DATABASE_CUSTOMERS`, `DB_PREVIEW_FIRST_PROCESSING_DAY` | Fields of `POST …/runs`: `source` (`batch` or `database_queue`) and `first_processing_day` | They choose what a single run does, not how the system is set up. `database_queue` stays switched off until the DB6 cutover is approved. |
| **Database connection** (6) | `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_PREVIEW_USER` | `.env` | They are needed to reach the database, so they cannot be stored in it. `DB_PASSWORD` stored in the database would sit behind itself. |
| **Logging** (5) | `LOG_LEVEL`, `LOG_FILE_LEVEL`, `LOG_ROTATION`, `LOG_RETENTION`, `LOG_COMPRESSION` | `.env` | Logging starts before the database connection, and it must still work when the database is down, to record why. They set the disk policy of the host. |
| **Developer diagnostics** (2) | `TASKBOT_INTERACTION_DEBUG`, `TASKBOT_INTERACTION_PAUSE` | `.env` | Developer tools on the machine. `PAUSE` waits for a person at the Playwright Inspector, so the worker refuses to start with it on. |

That is 16 variables to the database, 2 to run parameters and 13 kept in `.env`.

**Kept in `.env` for the same reason, not in `.env.example`.** `DB_MAINTENANCE_NAME`, `PYTHON_DOTENV_DISABLED` and `PGPASSFILE` stay. The legacy single account (`EMAIL`, `PIN`, `NIK`, `OPERATOR_ID`) is imported like slot 1 ([F271](#f271--verified--the-code-reads-variables-that-envexample-does-not-list)).

**New variables, all in `.env`, because each is needed before the database is read or protects it:**

| Variable | Default | Meaning |
| --- | --- | --- |
| `TASKBOT_API_HOST`, `TASKBOT_API_PORT` | `127.0.0.1`, `8765` | Bind address and port. A non-loopback address is refused. |
| `TASKBOT_API_TOKEN` | none (required) | The GUI's bearer token, at least 32 characters. A token stored in the database would be the thing it protects. |
| `TASKBOT_SECRET_KEY` | none (required) | Encrypts operator credentials in the database (API Q11). It must never be stored next to the data it protects. |
| `DB_API_USER` | none (required) | The API's own PostgreSQL login, with its password in the passfile (Database Q10 pattern). |
| `TASKBOT_API_DOCS` | `1` | Serves Swagger UI and the OpenAPI document. |
| `TASKBOT_WORKER_POLL_SECONDS` | `2.0` | How often the worker looks for queued runs. |

The batch limit (50,000) and the retention (90 days) are values in `runtime_setting`, not `.env` variables.

### Moving today's values

`scripts/import_env_settings.py` copies the current `.env` values into the database once. It covers runtime settings, operators and credentials, and, with `--include-customer-lists`, the `NIK_n` lists as batches. The owner runs it on their own machine. It prints counts only, never values. Agents never run it against the real `.env`. After the import, `.env` keeps the 13 bootstrap values. The CLI ignores the database and keeps reading its own `.env` values until the owner decides otherwise.

## Layers: model, controller, API

The owner's idea in API Q1 (HTTP API → controller → model) has an established name: a **layered architecture with a service layer**. Martin Fowler calls the middle layer the *Service Layer* (Patterns of Enterprise Application Architecture). Clean Architecture calls the same controllers *use cases* or *interactors*. *Ports and adapters* (hexagonal architecture) is the wider idea that HTTP is one adapter among several. In FastAPI terms, a route function is the thin “controller” of MVC, and the service layer below it holds the real work.

```text
Owner's GUI ──HTTP, 127.0.0.1, bearer token──▶ src/api/http        (adapter: routes, models, auth, Swagger)
                                                   │ calls
                                                   ▼
                                         src/controllers/          (service layer: one function per use case)
                                            settings, operators,      │ reads and writes
                                            batches, runs, recovery    ▼
                                                               src/database, src/reporting  (model: storage)
                                                   ▲
            api_worker.py ──claims queued runs──▶ src/controllers/run_execution.py
                                                   │ calls
                                                   ▼
                                    src/business_workflow, src/web_automation  (model: the sale)
```

- **Why the browser stays out of the HTTP process** (API Q2: separate processes that run side by side). The HTTP process imports `controllers`, but never `controllers.run_execution`. It therefore never loads `business_workflow`, `web_automation`, Playwright or OpenCV. Restarting the API does not interrupt a sale. A browser crash cannot take down the API.
- **Starting both.** `api_worker.py` and the API server are two processes. A small launcher (`uv run --locked taskbot_serve.py`) starts both and stops both, so starting the system is still one command.

| Service | May import | Must never import |
| --- | --- | --- |
| `api` (`src/api/http`, and R9's `run_totals.py`) | `controllers` (not `run_execution`), `shared` | `business_workflow`, `web_automation`, `database` directly |
| `controllers` | `database`, `reporting`, `shared` | `api` |
| `controllers.run_execution` | also `business_workflow` | `api`. Only the worker imports it. |
| worker and launcher | every service (the `command_line` row) | — |

These rows replace the `api` row in the structure plan's allowed-imports table once the owner approves this plan. Structure Q8's import test enforces them.

## CLI functions and their API

The owner's goal is that every CLI function is reachable through the API. Two functions stay CLI-only because of earlier owner decisions.

| Today | API | Note |
| --- | --- | --- |
| `uv run main.py` with `NIK_n` | `POST /v1/operators/{id}/batches`, then `POST /v1/operators/{id}/runs` with `source: "batch"` | [Batches](#customer-batches-replace-nik_n) |
| `uv run main.py` with `USE_DATABASE_CUSTOMERS=TRUE` | `POST …/runs` with `source: "database_queue"` | Switched off until DB6 is approved. The queue list itself is never returned (Database Q13). |
| Editing `.env` | `GET`/`PUT /v1/settings`, operator CRUD | No restart. |
| Console RUN SUMMARY, `run_meta.json` | `GET /v1/runs/{id}`, `GET /v1/runs/{id}/totals` (R9) | |
| `reports/…/items.jsonl` | `GET /v1/runs/{id}/items` | The same fields and the same masking as the report files (API Q6). |
| `recover_quota.py <op> list`, `drain`, `confirmed`, `no-sale` | `GET /v1/operators/{id}/quota-recovery`, `POST …/quota-recovery/drain`, `POST …/quota-recovery/{event_id}/confirmed`, `POST …/no-sale` | `confirmed` still needs the receipt time from Rekap Penjualan (Modernization Q12). |
| `scripts/db_management.py init` | `POST /v1/database/init` | Creates missing operator tables. That is also how a new operator's `OPERATOR_n` table appears. |
| `scripts/db_management.py sync-report <file>` | `POST /v1/runs/{id}/sync-report` | Syncs a run's own report again. It does not accept uploaded files. |
| DB2 customer-selection preview | **CLI only** | Database Q13: the preview shows real customers and never reaches the API. |
| `user_sessions.py` (session export) | **CLI only** | Exports cookies and storage state, which are credentials. The modernization plan keeps raw session exports out of any API. |

## Database schema `taskbot_app`

The schema is written as `db_query/migrations/004-taskbot-app.sql` and `004-taskbot-app.undo.sql`, numbered plain SQL rehearsed on the test instance (backup → apply → check → undo → check, Database Q11). It does not change `OPERATOR_n`, `taskbot_quota_receipts` or `taskbot_db3`.

### Settings and operators

```sql
CREATE TABLE taskbot_app.runtime_setting (              -- exactly one row
    singleton            boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    url_application      text    NOT NULL CHECK (url_application ~ '^https?://'),
    headless             boolean NOT NULL DEFAULT true,
    mask_nik             boolean NOT NULL DEFAULT true,
    max_concurrent_accounts integer CHECK (max_concurrent_accounts > 0),   -- NULL = no cap, as today
    customer_update_min_interval_seconds numeric NOT NULL DEFAULT 1.0  CHECK (customer_update_min_interval_seconds >= 0),
    customer_update_jitter_seconds       numeric NOT NULL DEFAULT 0.25 CHECK (customer_update_jitter_seconds >= 0),
    max_batch_size       integer NOT NULL DEFAULT 50000 CHECK (max_batch_size BETWEEN 1 AND 50000),
    batch_retention_days integer NOT NULL DEFAULT 90 CHECK (batch_retention_days > 0),
    database_queue_enabled boolean NOT NULL DEFAULT false,               -- DB6 switch
    version              integer NOT NULL DEFAULT 1,
    updated_at           timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE taskbot_app.runtime_setting_history (      -- old and new values, never secrets
    version integer PRIMARY KEY, changed_at timestamptz NOT NULL, changes jsonb NOT NULL
);
CREATE TABLE taskbot_app.operator (
    operator_id   text PRIMARY KEY CHECK (operator_id ~ '^[A-Za-z][A-Za-z0-9_-]{0,63}$'),
    display_name  text NOT NULL CHECK (btrim(display_name) <> ''),   -- written to "OPERATOR" (NAMA)
    legacy_table  text NOT NULL UNIQUE CHECK (legacy_table ~ '^OPERATOR_[1-9][0-9]*$'),
    active        boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX operator_id_casefold ON taskbot_app.operator (lower(operator_id));
CREATE TABLE taskbot_app.operator_credential (          -- separate table: separate grants
    operator_id      text PRIMARY KEY REFERENCES taskbot_app.operator,
    email_ciphertext bytea NOT NULL,
    pin_ciphertext   bytea NOT NULL,
    key_version      smallint NOT NULL,
    updated_at       timestamptz NOT NULL DEFAULT now()
);
```

- **Normalization.** Each operator fact is stored once. Credentials sit in their own table, because the API may write them but not read them back. Batches and runs refer to `operator.operator_id`. When DB6 adopts the normalized schema, `taskbot_db3.operator` (a `smallint` key and `legacy_table`) joins this table on `legacy_table`, so the two never hold competing operator lists ([F272](#f272--verified--a-database-operator-registry-would-duplicate-the-env-mapping)).
- **Rules the controllers enforce.**
  - `legacy_table` cannot change once the operator has a run, because the change would send quota to another table.
  - Deleting an operator with history sets `active = false`.
  - A changed `display_name` reaches the `OPERATOR` column with that customer's next newer write. The writer's upsert keeps the newest value.
  - The database queue supports only `OPERATOR_1` and `OPERATOR_2` until `select_customer_numbers` is generalized.
- **Settings writes.** `PUT /v1/settings` requires `If-Match: <version>`, so two edits cannot overwrite each other silently. A mismatch returns `412`. The URL is checked in code as well. It must use `https://`, except for a loopback host such as the local dummy shop.
- **When a change takes effect.** The worker reads the settings version each time it claims a run. If the version changed while runs are active, it finishes them first and then applies the new version. One process therefore never mixes two masking or pacing settings ([F276](#f276--verified--six-places-read-the-environment-directly)).

### Customer batches replace `NIK_n`

```sql
CREATE TABLE taskbot_app.customer_batch (
    batch_id        uuid PRIMARY KEY,
    operator_id     text NOT NULL REFERENCES taskbot_app.operator,
    idempotency_key text NOT NULL,
    request_digest  bytea NOT NULL,
    status          text NOT NULL CHECK (status IN ('open', 'finished', 'expired')),
    total_count     integer NOT NULL,          -- all comma-separated entries, including skipped ones
    pending_count   integer NOT NULL,          -- still to be processed
    counts          jsonb NOT NULL,            -- per state, skip reason and outcome; no numbers
    submitted_at timestamptz NOT NULL, last_activity_at timestamptz NOT NULL,
    UNIQUE (operator_id, idempotency_key)
);
CREATE TABLE taskbot_app.batch_item (
    batch_id        uuid NOT NULL REFERENCES taskbot_app.customer_batch ON DELETE CASCADE,
    position        integer NOT NULL CHECK (position >= 1),
    customer_number text CHECK (customer_number ~ '^[0-9]{16}$'),   -- NULL for an invalid entry
    state           text NOT NULL CHECK (state IN ('pending', 'in_run', 'done', 'skipped')),
    skip_reason     text CHECK (skip_reason IN ('invalid_format', 'empty', 'duplicate_in_batch',
                                                'already_in_database', 'already_queued')),
    outcome         text,                      -- the reporter's terminal status
    attempts        smallint NOT NULL DEFAULT 0,
    last_run_id     uuid,
    PRIMARY KEY (batch_id, position)
);
CREATE UNIQUE INDEX batch_item_queued_once
    ON taskbot_app.batch_item (customer_number) WHERE state IN ('pending', 'in_run');
```

**Intake** (`POST /v1/operators/{operator_id}/batches`, API Q5), with a synthetic example:

```json
{"customer_numbers": "0000000000000001,0000000000000002,0000000000000003"}
```

1. **Format.** The field is one string, comma-separated like `NIK_n`, with at most `max_batch_size` (50,000) entries. The body limit is 1 MiB, about 850 KB for 50,000 numbers.
2. **Each entry is checked as it is,** with no trimming: exactly 16 ASCII digits (`^[0-9]{16}$`). Any other entry is stored as `skipped` with `invalid_format`, or `empty` for `a,,b`, without its value, and processing continues. One bad entry no longer rejects the whole batch. `NIK_1=a, b` works in `.env` today because `_parse_nik_list` strips spaces. The same text sent to the API skips `" b"`.
3. **Duplicates.** A repeated number in the same batch is `skipped` with `duplicate_in_batch`. A number already pending in another batch is `skipped` with `already_queued` (the partial unique index).
4. **Already in the database.** A number found in any registered operator table (`OPERATOR_1`, `OPERATOR_2` and any added later) is `skipped` with `already_in_database`. `OPERATOR_n."NIK"` is `bigint`, so the query compares `"NIK" = ANY(%s::bigint[])` ([F279](#f279--verified--operator_nnik-is-bigint)). Those customers are served by the database queue.
5. **Storage.** Everything else is `pending`. The batch, its items and the counts commit in one transaction. The response returns `batch_id`, `total_count`, `pending_count` and the counts per skip reason, never values.

**Processing.** `POST /v1/operators/{id}/runs` with `{"source": "batch", "batch_id": "…", "max_items": 300}` queues a run over the next pending items in position order. `max_items` is optional, and without it the run takes all of them. When the worker starts the run:

- **Recheck.** Items never attempted before (`attempts = 0`) are checked against the operator tables again. A customer may have gained a row since intake. Those items become `already_in_database`. A retried item is not rechecked, because its own earlier attempt may have created its row.
- **Run.** The remaining items become `in_run` and are passed as `config.nik`. The run ends normally or at the out-of-stock stop (`process_all_niks` breaks on `OutOfSellableStockError`).
- **Results.** A reporter row for an item makes it `done`, with its outcome. An item the run never reached goes back to `pending`. Technical failures follow API Q12.
- **Counts.** The batch's counts and `pending_count` are updated in the same transaction. A batch of 1,000 with 500 left simply waits for the next run.

**Finishing and retention** (API Q4, Q5, and API Q10 for the details). Recommended until API Q10 is answered:

- When a batch has no `pending` or `in_run` item left, it becomes `finished`. Its item rows, and with them the customer numbers, are deleted at once. The counts-only batch row stays for `batch_retention_days` (90) as history, and is then deleted.
- An unfinished batch untouched for 90 days becomes `expired`, and its items are deleted.
- Per-customer results remain in the report folder, as today.

### Runs

```sql
CREATE TABLE taskbot_app.run (
    run_id           uuid PRIMARY KEY,
    operator_id      text NOT NULL REFERENCES taskbot_app.operator,
    source           text NOT NULL CHECK (source IN ('batch', 'database_queue')),
    batch_id         uuid REFERENCES taskbot_app.customer_batch ON DELETE SET NULL,
    max_items        integer CHECK (max_items > 0),
    first_processing_day boolean NOT NULL DEFAULT false,
    idempotency_key  text NOT NULL, request_digest bytea NOT NULL,
    status           text NOT NULL CHECK (status IN ('queued', 'running', 'completed',
                         'completed_with_errors', 'failed', 'needs_review', 'cancelled')),
    settings_version integer,                 -- the runtime_setting version the run used
    report_run_id    text,                    -- YYYYMMDD_HHMMSS_xxxx, read by R9
    execution_status text, persistence_status text,
    submitted_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, ended_at timestamptz,
    UNIQUE (operator_id, idempotency_key)
);
CREATE UNIQUE INDEX run_one_active_per_operator
    ON taskbot_app.run (operator_id) WHERE status = 'running';
```

**Logins and grants.**

- **`DB_API_USER` (the API process).** It has `SELECT, INSERT, UPDATE` on the settings, operator, batch and run tables. On `operator_credential` it has `INSERT` and `UPDATE`, but `SELECT` only on `operator_id` and `updated_at`. It reads only the `"NIK"` column of the `OPERATOR_n` tables, for the intake check.
- **`DB_USER` (the worker).** It keeps its writer rights and gains `SELECT, UPDATE` on `taskbot_app` and `SELECT` on `operator_credential`.

## HTTP contract

All routes sit under `/v1`. Every route except `GET /v1/health` requires `Authorization: Bearer <TASKBOT_API_TOKEN>`. Every `POST` that creates something requires an `Idempotency-Key` header. The same key with the same body returns the original resource, and the same key with a different body returns `409`.

| Resource | Routes |
| --- | --- |
| Health | `GET /v1/health` |
| Settings | `GET /v1/settings`, `PUT /v1/settings` (`If-Match`), `GET /v1/settings/history` |
| Operators | `GET /v1/operators`, `POST /v1/operators`, `GET`/`PATCH`/`DELETE /v1/operators/{id}`, `PUT /v1/operators/{id}/credentials` (write-only, returns `204`) |
| Batches | `POST /v1/operators/{id}/batches`, `GET /v1/batches?operator_id=&status=`, `GET /v1/batches/{id}`, `GET /v1/batches/{id}/items?state=&skip_reason=`, `DELETE /v1/batches/{id}` (only without an active run) |
| Runs | `POST /v1/operators/{id}/runs`, `POST /v1/runs`, `GET /v1/runs?operator_id=&status=`, `GET /v1/runs/{id}`, `GET /v1/runs/{id}/items`, `GET /v1/runs/{id}/totals`, `POST /v1/runs/{id}/cancel` (only queued) |
| Quota recovery | `GET /v1/operators/{id}/quota-recovery`, `POST …/drain`, `POST …/{event_id}/confirmed`, `POST …/{event_id}/no-sale` |
| Database | `POST /v1/database/init`, `POST /v1/runs/{id}/sync-report` |

- **Customer numbers in responses** (API Q6). Batch items and run items show numbers the way the report files do, through `display_nik` under the `mask_nik` setting, which is masked by default. Run items carry the report fields of `items.jsonl` (`status`, `nama_pengguna`, `jenis_pengguna`, times, puzzle fields, `error_label`, `reason`).
- **Errors.** Every error uses the same shape, `{"error": {"code", "message", "items"?}}`. Error responses never contain a customer number, email, PIN, token or file path.
- **Status codes.**
  - `401`: missing or wrong token.
  - `404`: unknown resource.
  - `409`: wrong state, or a reused key.
  - `412`: stale `If-Match`.
  - `413`: body too large.
  - `422`: malformed request.
  - `503`: database unavailable, with nothing stored.
- **Run states.** A run goes `queued` → `running` → `completed`, `completed_with_errors` or `failed`, or `cancelled` while still queued. It becomes `needs_review` in two cases:
  - `prepare_delivery` recovered undelivered quota first;
  - the worker restarted while the run was `running`.

  The worker never resumes a `needs_review` run on its own.

## Worker

1. **Start.**
   - It loads `.env` for the bootstrap values only, and refuses to start with `TASKBOT_INTERACTION_PAUSE` on.
   - It marks runs left `running` as `needs_review`, and their `in_run` items as `pending`, with a note for review.
2. **Claim.** In one transaction, it takes the oldest `queued` run whose operator has no `running` run (`FOR UPDATE SKIP LOCKED`) and sets it to `running` with the current settings version. It runs at most `max_concurrent_accounts` operators at once, in threads sharing one `CustomerUpdateRateLimiter`, as `main.py` does.
3. **Build the configuration in memory.** The worker builds a mapping in the shape of `.env` from the database: `URL_APPLICATION`, `HEADLESS`, `MASK`, `EMAIL_n`/`PIN_n` (decrypted), `OPERATOR_n_ID` and `NAME_OPERATORS_n`, where `n` is the number in `legacy_table`. It adds the bootstrap `DB_*` values from the environment. It passes the mapping to `AppSettings.from_env(mapping, load_env_file=False)` and `OperatorTargets.from_env(mapping, load_env_file=False)`, which already accept a mapping. `os.environ` and `.env` are never written. The run's customer list replaces `nik`, and database selection is set by `source`.
4. **Run.** It calls the CLI's `run_account` with that configuration, stores the `RunContext.run_id` as `report_run_id`, and writes `run_meta.json` like `main.py`. The reports, journal, `prepare_delivery`/`finish_delivery` and the writer behave exactly as in a CLI run.
5. **Finish.** It updates the run, the items and the batch counts in one transaction, then applies the batch finishing rule.

**The one code change in the existing code** (phase A1, behavior-preserving). Three places still read `os.environ` themselves ([F276](#f276--verified--six-places-read-the-environment-directly)):

- `DatabaseReportSyncer` calls `OperatorDatabaseManager.from_env()` and `getenv("DB_PREVIEW_USER")`;
- `main._build_customer_update_rate_limiter` reads the pacing values.

Each gets an optional `environ: Mapping[str, str] | None = None` parameter, where `None` keeps today's behavior. The golden master shows the CLI unchanged.

**The CLI and the worker on the same operator** (API Q9). This is already prevented, provided both run as the same Windows user on the same machine. Each account run holds the quota journal's exclusive lease for its database destination from `prepare_delivery`, before the browser opens, until the syncer closes ([F278](#f278--verified--the-quota-journal-lease-already-keeps-two-processes-off-one-operator)). The second process fails at start, before any sale. The worker checks the lease before it claims a run. If the lease is taken, the run stays `queued` and is retried after the poll interval. Option (a), the operating rule, remains the documented rule, and no CLI change is needed. This is the better option the owner asked for.

## Data outside the project folder (`LOCALAPPDATA`)

The owner asked to move the settings stored in `LOCALAPPDATA` into the project, unless there is a valid reason to keep them there. **No application setting lives there** ([F277](#f277--verified--localappdata-holds-state-and-the-test-instance-not-settings)). The two TaskBot folders hold runtime state and the developer test instance. Both have valid reasons to stay. **Decision: leave them where they are.**

| Folder | What it holds | Why it stays outside the project |
| --- | --- | --- |
| `%LOCALAPPDATA%\TaskBot\quota-recovery` | The quota crash journal: one folder per database destination with `pending.sqlite3` (sales not yet written to the database, including the customer number) and `owner.sqlite3` (the writer lease) | 1. **One journal per database, not per checkout.** The folder key is the database destination (host, port, database, table, operator ID), not the project path. Every checkout, git worktree and verification snapshot therefore shares one lease and one pending list. Inside the project, a second checkout would get its own lease, and the CLI–worker protection above would disappear ([F278](#f278--verified--the-quota-journal-lease-already-keeps-two-processes-off-one-operator)). 2. **It must survive the project folder.** A sale confirmed by the shop but not yet written to the database is recovered from here. Deleting, re-cloning or `git clean -fdx` of the project must not lose it. The recovery doc says “retain it when replacing or reinstalling the app”. 3. **Private per Windows user** and away from a folder that is committed, copied or synced, because it holds customer numbers. |
| `%LOCALAPPDATA%\TaskBot\phase1-pg18` | The disposable PostgreSQL 18 test cluster (`data\`, `server.log`), its DPAPI-protected test credential and the `verification\` folders of every phase | 1. **CLAUDE.md requires that tests and the golden master run where the real `.env` is unreachable.** Verification snapshots are exported here so that `load_environment` cannot find the project's `.env`. 2. A live database data directory and gigabytes of evidence do not belong in a git working tree. 3. The DPAPI credential works only for the Windows user who created it. |

`%LOCALAPPDATA%\ms-playwright` is Playwright's own browser cache, not TaskBot's.

**Existing documentation.** The locations are documented, but the reasons were not written down until now:

- the recovery activity doc ([F92](../activities/2026-11-23-quota-crash-recovery.md#f92--verified--where-the-record-lives));
- README (“Journal location”);
- the Phase 1 baseline ([F59](../activities/2026-11-23-phase-1-behavior-baseline.md) and its run procedure).

This section and F277–F278 record the reasons. The API and the worker must run as the same Windows user as the CLI, so that all three see the same journal.

## Swagger and OpenAPI

FastAPI and Uvicorn were approved in API Q7. Python 3.14 wheels are checked when the lock file is updated (UNVERIFIED today).

```python
app = FastAPI(
    title="TaskBot operator API",
    version="1.0.0",
    openapi_url="/v1/openapi.json" if docs_enabled else None,
    docs_url=None,              # our own route, with pinned assets and the token check
    redoc_url=None,
    swagger_ui_parameters={"persistAuthorization": False, "validatorUrl": None,
                           "displayRequestDuration": True},
)
```

- **Routes and access.** Swagger UI is at `/v1/docs` and the document at `/v1/openapi.json`. Both exist only with `TASKBOT_API_DOCS=1`, and both need the bearer token. The page uses `get_swagger_ui_html` with pinned `swagger-ui-dist` URLs from the CDN (API Q7).
- **Authorize.** An `HTTPBearer(auto_error=False)` dependency declares the security scheme, so **Authorize** appears in Swagger UI. The token is compared with `secrets.compare_digest`.
- **Try it out.** It is enabled. The descriptions of `POST …/runs`, `PUT /settings` and the credential and recovery routes start with a warning that **Execute** acts on the real shop or the real database. All checks use the dummy shop.
- **Models.** Typed Pydantic models with `ConfigDict(extra="forbid", strict=True)` cover each request and response. They declare examples with synthetic values only (`0000000000000001`, `operator_01`, `first.operator@example.com`). Credential fields are `writeOnly`, and their examples are placeholders.
- **No values in 422 errors.** A custom `RequestValidationError` handler replaces FastAPI's default one, which returns Pydantic's `input` and would echo a customer number or PIN ([F270](#f270--unverified--fastapis-default-422-echoes-the-rejected-value)). The OpenAPI document declares the project's error shape for `422`.
- **Documentation content.** Each operation has a summary, a description, tags (`health`, `settings`, `operators`, `batches`, `runs`, `quota-recovery`, `database`), response examples for each status code, and the `Idempotency-Key` and `If-Match` headers.
- **A committed copy.** `scripts/export_openapi.py` writes `docs/api/openapi.json`, and a test compares the two, so every contract change shows in review.
- **Tests with Playwright** (API Q8). The HTTP tests use Playwright's `APIRequestContext` from the existing `pytest-playwright` dev dependency, against Uvicorn started on loopback by a fixture. FastAPI's `TestClient` would need `httpx`, a further dependency ([F280](#f280--unverified--fastapis-testclient-needs-httpx)). A Playwright `page` test opens `/v1/docs`, uses **Authorize** and checks that the docs routes reject a request without the token.
- **Typing.** `src.api.http.*` and `src.controllers.*` join the mypy strict list once they pass. The Pydantic mypy plugin would change the shared mypy policy and is not part of this plan.

## Package layout

```text
api_worker.py, taskbot_serve.py    worker and launcher (composition roots, like main.py)
src/api/run_totals.py              R9, unchanged
src/api/http/                      app.py, auth.py, models.py, errors.py, routes/*.py
src/controllers/                   settings.py, operators.py, credentials.py, batches.py, runs.py,
                                   quota_recovery.py, database_admin.py, run_execution.py
src/database/app_store/            SQL for taskbot_app (settings, operators, batches, runs)
db_query/migrations/004-taskbot-app.sql, 004-taskbot-app.undo.sql
scripts/export_openapi.py, scripts/import_env_settings.py
docs/api/openapi.json
```

## Phases, proof and rollback

| Phase | Work | Proof | Rollback |
| --- | --- | --- | --- |
| **A0 · Decisions and dependencies** | API Q10–Q12 are answered. FastAPI and Uvicorn are added to the lock file, plus `cryptography` if API Q11 chooses it. | `uv sync --locked` passes on Python 3.14. The full suite has the same failing test IDs as before. | Revert the dependency commit. |
| **A1 · Settings seam** | An optional `environ` mapping for `DatabaseReportSyncer` and the pacing builder. | Golden-master baseline first, then the golden master and the full suite with the same IDs. The CLI is unchanged. | Revert the commit. |
| **A2 · Schema** | `004` SQL, its undo and the grants. | Test instance: backup → apply → constraint checks with synthetic rows → undo → check. The test database host and name are confirmed first. | Undo file. |
| **A3 · Read side and Swagger** | Health, `GET` settings, operators and runs, R9 totals, docs routes, auth, error handlers, OpenAPI export. | Ruff, mypy (strict for the new modules) and markdownlint pass. Every route without a token returns `401`. Totals equal `read_run_totals` on the 14 golden runs. A non-loopback host is refused. Playwright HTTP and Swagger tests pass. | Delete the new packages. |
| **A4 · CRUD and intake** | Settings `PUT`, operator CRUD, credentials, batches, `import_env_settings.py`. | Intake is checked with synthetic lists: 50,000 entries with invalid, empty, duplicate, already-queued and already-in-database cases. The counts are exact, and nothing invalid is stored. Concurrent identical requests create one batch. No response or log line contains a 16-digit number, an email or a PIN. A credential can be written but never read back. The import was tested with `.env.test` only. | Drop the test rows. Remove the routes. |
| **A5 · Worker** | `api_worker.py`, `run_execution`, recheck, claim/finish, lease check, launcher. | On the dummy shop with synthetic customers, the same list goes once through `NIK_1` (CLI) and once through the API. Both give equal business files and operator rows under the approved golden-master normalization. An unseen customer gets its row from the writer. An out-of-stock stop leaves the rest `pending`, and a second run finishes the batch, which is then deleted. A kill during a sale leads to `needs_review`, with no second sale. A CLI run on the same operator keeps the run `queued`. A settings change applies between runs. Per-run logs are separate. | Stop the worker. Queued runs stay queued. |
| **A6 · Remaining CLI functions** | Quota recovery, database init, sync-report. Later, `database_queue` after DB6. | The recovery cases of the [crash recovery doc](../activities/2026-11-23-quota-crash-recovery.md) are repeated through the API with the same results as the CLI command. | Remove the routes. |
| **A7 · Pilot** | One operator uses the GUI on normal days. `.env.example` and README list the 13 bootstrap values and mark the moved ones. | Daily comparison with the operator's reports. Rekap Penjualan spot checks follow the agreed receipt rule. | Stop the API and worker. Return the operator to the CLI, whose `.env` is unchanged. |

## Findings for the second revision

### F275 · VERIFIED · A change to `.env` needs a restart, not a rebuild

`main()` calls `load_environment(dotenv_path=…/.env)` once at start (`main.py`, `main()`), and `AppSettings.from_env` parses the values into frozen dataclasses. TaskBot is run with `uv run main.py`. It has no build or packaging step. A changed `.env` therefore takes effect at the next start. A long-running API or worker would need a restart, which the database settings avoid.

### F276 · VERIFIED · Six places read the environment directly

The following places bypass `AppSettings`:

- `src/shared/logging_utils.py:162-166` (`LOG_*`);
- `main.py:59` (`_nonnegative_env_float`, the pacing values);
- `src/database/quota_delivery/report_syncer.py:114` (`DB_PREVIEW_USER`) and `:286` (`OperatorDatabaseManager.from_env()`);
- `src/web_automation/page_observation/interaction_diagnostics.py:51` (`TASKBOT_INTERACTION_*`);
- `src/database/quota_delivery/quota_journal.py:18-19` (`LOCALAPPDATA`).

The logging, diagnostics and journal values stay in the environment anyway. Only the syncer and the pacing builder need the A1 seam, because they read values that move to the database.

### F277 · VERIFIED · `LOCALAPPDATA` holds state and the test instance, not settings

`rg "LOCALAPPDATA|XDG_STATE_HOME|user_data_dir"` over the Python code finds one TaskBot use, `recovery_directory()` in `quota_journal.py`. The session export's browser profile is under its output folder (`export_service.py:426`). The `phase1-pg18` folder is created by the documented Phase 1 procedure, not by application code. No setting is read from either folder.

### F278 · VERIFIED · The quota journal lease already keeps two processes off one operator

This was checked by reading the code. No concurrent run was made.

- **The lease.** `QuotaJournal.__init__` opens `owner.sqlite3` with `BEGIN EXCLUSIVE` and `timeout=0`, and raises `Quota journal is locked or unavailable for this operator` when another process holds it.
- **The key.** The folder key is a hash of `(host, port, database, table, operator_id)` (`report_syncer.open_journal`).
- **When it is held.** `prepare_delivery` opens the journal before the browser session starts (`AccountRunner._run_with_context`). `DatabaseReportSyncer.close()` releases it in the runner's `finally`.

A5 checks the resulting refusal with the CLI and the worker on the dummy shop. The protection depends on both processes resolving the same `recovery_directory()`.

### F279 · VERIFIED · `OPERATOR_n."NIK"` is bigint

`db_query/schema backup.sql` defines `"NIK" bigint NOT NULL` for both operator tables (lines 34 and 59). The intake check therefore casts the 16-digit strings to `bigint`. Real customer numbers start with a nonzero region code. A synthetic number with leading zeros still compares correctly as a number.

### F280 · UNVERIFIED · FastAPI's `TestClient` needs `httpx`

Starlette's `TestClient`, which FastAPI re-exports, is built on `httpx`, and `httpx` is not a project dependency. Playwright's `APIRequestContext` is already available through `pytest-playwright`. This was not run here, because FastAPI is not installed yet. A0 confirms it.

## Review of the first draft

**Verdict: PARTIAL.** The first draft got the variable split, the validation rules, idempotency, the run-local configuration and the `needs_review` rule right, and the first revision kept them. As written it could not be implemented. It contradicted a recorded owner decision, it designed for callers the owner ruled out, and it missed an existing API function, a privacy leak in the chosen framework and several project gates. The draft was never committed. The owner's answers of 2026-11-28 later changed some of these decisions. Each affected finding notes how.

### F265 · VERIFIED · The variable count and the API/environment split are correct

`.env.example` has 31 assignments. The six API-related ones are `OPERATOR_1_ID`, `OPERATOR_2_ID`, `NAME_OPERATORS_1`, `NAME_OPERATORS_2`, `NIK_1` and `NIK_2`. The other 25 control deployment, credentials, logging, pacing and the CLI input mode. *Second revision:* the count stands. API Q1 widened the goal, so 16 variables now move to the database and 2 become run parameters ([new split](#why-only-six-variables-were-api-facing-and-what-changes-now)).

### F266 · CONTRADICTED · Starting a run conflicts with Structure Q7 and the allowed-imports table

Structure Q7 (2026-11-26) states that the future API starts read-only and never starts a sale. The structure plan's table forbids `api` → `business_workflow` and says “An API read can never start a sale”. The draft proposed `POST …/runs` without naming either decision. *Resolved by API Q1 (2026-11-28):* the read-only rule protected the restructuring. The API may now do CRUD and queue sales through a controller layer ([layers](#layers-model-controller-api)).

### F267 · VERIFIED · The draft designs for several callers, but only the owner's GUI may call the API

The owner's Q7 answer: “The API is for the GUI to consume, and the GUI is for the owner to consume.” The draft's caller identity provider, per-caller operator grants and cross-operator access checks therefore have no user. This plan uses a loopback bind address and one bearer token.

### F268 · VERIFIED · The draft ignores R9's `read_run_totals`

`src/api/run_totals.py` is on `forge` (`6327470`). Its run ID must match `YYYYMMDD_HHMMSS_xxxx`, so the draft's example `r_example` could not be passed to it. This plan keeps a UUID for the API run, stores the report run ID once the worker starts and serves the totals through R9 unchanged.

### F269 · VERIFIED · Direct input fits the existing runner without touching the environment

This was checked by reading the code. No run was made.

- `AppSettings` and `AccountSettings` are frozen dataclasses (`src/shared/settings.py`), and `Config(settings=…)` builds per-account configs (`src/shared/config.py`).
- `_load_numbered_accounts` loads a slot whose `NIK_n` is empty.
- `AccountRunner._run_with_context` uses `config.nik` and clears it only in database mode.
- `TransactionProcessor.process_all_niks` loops over `config.nik`.
- No module in `src/business_workflow/customer_transaction/` imports the database layer.
- `_operator_sql.py` upserts with `INSERT … ON CONFLICT … DO UPDATE`.

A5 verifies the end-to-end result on the dummy shop.

### F270 · UNVERIFIED · FastAPI's default 422 echoes the rejected value

Pydantic v2 validation errors carry an `input` field, and FastAPI's default handler returns the error list. A bad customer number would therefore appear in the response and in any access log of the body. The draft said not to echo the value, but it did not replace the handler. FastAPI is not installed in this project, so this was not reproduced here. A3 includes the check.

### F271 · VERIFIED · The code reads variables that `.env.example` does not list

`rg "getenv|os.environ|source.get"` over `src`, `main.py` and `scripts` shows several variables that `.env.example` does not list. Some are read through `load_environment`:

- the legacy `EMAIL`, `PIN`, `NIK` and `OPERATOR_ID` (`settings.py`, `operator_targets.py`);
- `DB_MAINTENANCE_NAME` (`operator_targets.py:71`);
- `PYTHON_DOTENV_DISABLED` (`environment.py:33`);
- `LOCALAPPDATA` and `XDG_STATE_HOME` (`quota_journal.py:18-19`).

The draft did not mention them. The journal location matters most, because it ties the worker to the CLI's OS user ([F278](#f278--verified--the-quota-journal-lease-already-keeps-two-processes-off-one-operator)).

### F272 · VERIFIED · A database operator registry would duplicate the `.env` mapping

The draft moved `OPERATOR_n_ID` and `NAME_OPERATORS_n` into a database registry. Today the slot `n` binds `EMAIL_n`/`PIN_n`, the ID and the table `OPERATOR_n` together:

- `OperatorTargets.from_env` raises an error without `NAME_OPERATORS_n`, and the writer, quota recovery and `scripts/db_management.py` use it.
- `select_customer_numbers` hard-codes `OPERATOR_1` and `OPERATOR_2`.
- The DB3 rehearsal schema's `taskbot_db3.operator` uses `smallint` IDs and `legacy_table`. It is not adopted (DB6 needs separate approval).

*Second revision:* the facts stand, and API Q3 chose the registry anyway. The duplication is avoided rather than accepted. The worker builds its mapping from the registry alone and never reads the operator values of `.env` ([worker](#worker)). The registry joins `taskbot_db3.operator` on `legacy_table` at DB6 ([schema](#settings-and-operators)).

### F273 · VERIFIED · The draft misses several project gates

- The schema change method is numbered SQL with an undo file, rehearsed on the test instance (Database Q11).
- New tests need explicit approval while the temporary pytest exception applies (Structure Q13). This plan lists them in API Q8.
- Uvicorn is a second new dependency.
- New modules join the mypy strict list.
- The API's own settings (host, port, token, batch size) were not defined.
- `taskbot_db3.customer.customer_number` is `bigint`, so a design copying it would lose leading zeros.
- The draft required an “identity provider” and “operator grants” before migration, which F267 makes unnecessary.

### F274 · VERIFIED · The CLI accepts duplicate customer numbers

`AppSettings._parse_nik_list` keeps every nonempty entry, and `process_all_niks` processes each one. `AccountRunner._transaction_outcome` counts requested and processed numbers as sets. *Second revision:* following API Q5, the API skips a duplicate with `duplicate_in_batch` instead of rejecting the request. The CLI keeps processing it twice.

## Risks

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| A settings change via the API sends credentials to a wrong URL | Low | High | `https://` required except for loopback. `If-Match`, history table and a warning in Swagger. Applied only between runs. |
| The encryption key or database leaks the credentials | Low | High | The key stays in `.env`, never in the database. The API login cannot read the ciphertext. API Q11. |
| Swagger **Execute** queues a real run by mistake | Medium | High | Idempotency key and warning. A queued run can be cancelled. Checks run on the dummy shop only. |
| A large batch skips customers the owner expected to run | Medium | Medium | The intake response and `GET …/items?state=skipped` show every skip reason by position. |
| Customer numbers leak through errors or logs | Medium | High | Custom `422` handler. The report masking rule applies. A4 searches every output for 16-digit numbers. |
| The worker runs under another Windows user and misses the CLI's journal | Low | High | Documented requirement. The launcher logs the resolved journal folder at start. |
| New dependencies lack Python 3.14 wheels | Low | Medium | Checked in A0 before any code. |

## Open items

- A GUI is outside this plan. It needs its own plan once A3's contract is approved.
- Whether the CLI reads the database settings too, or becomes a client of the API, is decided after the pilot. Until then the CLI and `.env` are unchanged.
- Generalizing `select_customer_numbers` beyond `OPERATOR_1` and `OPERATOR_2` belongs to the database plan.
- Stopping a running run safely, between customers, is a later feature.
- Moving `main.run_account` and `main._write_run_meta` into a shared composition module belongs to a later structure step. The worker imports them as they are, to keep CLI behavior identical. Status 2026-12-22: this is now R13 of the [structure plan](2026-11-25-plan-project-structure.md#r11r16--revised-after-the-december-22-review), after the packages that change `api_worker.py`.
