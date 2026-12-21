# Run-all and the database switch

The API can queue multiple operators in one request. The runtime settings row selects input or database mode. The worker uses the existing CLI account runner and quota journal. [API plan](../plans/2026-11-28-plan-operator-api.md) · [Usage](../guides/operator-api-guide.md#queue-all-operators)

## Owner decisions

- **D1, API Q13.** When the switch goes from on to off, cancel queued database runs in the same transaction. The worker also cancels queued database runs it finds while the switch is off. Both set the reason to `database_queue_disabled`. Runs already marked running finish.
- **D2, Database Q17.** The caller supplies confirmed inside and outside sales for the operator and the current WIB month, plus the outside closure state. DB2 checks for eligible inside customers, consults that closure state and caps the outside queue at 50%. The worker logs a warning when the projected share for its selected queue reaches 30%.
- **D3.** In input mode, the caller can submit an inline comma-separated list per operator. An operator without an inline list can use its one open usable batch.

[Owner answers](../plans/2026-11-26-plan-owner-questions-and-answers.md#operator-api-q13--database-queue-switch)

## Design and affected files

- [Runs and batches](../../src/controllers/runs.py) share the settings-row lock with [worker claims](../../src/controllers/run_execution.py) and [settings changes](../../src/database/app_store/settings_store.py). Run-all also locks each candidate's operator row. Input mode reuses [batch intake](../../src/controllers/batches.py) and rolls back all children and inline batches if any explicitly named operator cannot run.
- The authenticated [HTTP route](../../src/api/http/routes.py) and [strict models](../../src/api/http/models.py) return `202` for a new request and `200` on replay. The persisted child keys in the [run store](../../src/database/app_store/run_store.py) identify the original runs even when the switch or operator list changes. The digest covers the submitted run-all body after empty maps are omitted. Replays return current run records and the original mode. Only the initial response carries skip history. A request that queues zero runs does not reserve its key. Single-run digests are preserved for requests that omit the new fields.
- [Migration 005](../../db_query/migrations/005-run-area.sql) adds nullable area and sales columns and a check constraint. The current [004 schema](../../db_query/migrations/004-taskbot-app.sql) has the same columns and constraint. Table-level grants already cover them. A legacy database run with null area selects inside.
- The [worker](../../api_worker.py) gives area, confirmed sales and the per-run cap to each [account runner](../../src/business_workflow/operator_run/account_runner.py). [The selector](../../src/database/quota_delivery/report_syncer.py) passes outside sales to the existing DB2 preview and the runner truncates the result in order. Area and sales do not affect worker process grouping. Source and `first_processing_day` still have to match. The CLI defaults to inside and retains its existing selection call.
- [PostgreSQL tests](../../tests/contract/test_api_app_store_postgres.py) cover switch-off, claim-time cancellation, legacy digest replays, schema parity under a non-superuser table owner, and account selection with a stubbed preview. [HTTP tests](../../tests/contract/test_api_http.py) cover both modes, replay, rollback, skips, strict validation and stored area and sales. The only existing test edit adds the new POST route to the bearer-token coverage loop.

## Verification

Implementation revision `54d1f78` on `refido/api-run-all`.

- `uv run --locked ruff format --check .` reported 297 files already formatted.
- `uv run --locked ruff check .` reported all checks passed.
- `uv run --locked mypy .` found no issues in 294 source files.
- `uv run --locked python scripts/export_openapi.py` generated the [OpenAPI contract](../api/openapi.json). The OpenAPI contract test compared it with the runtime schema.
- The suite used a byte-identical copy of the existing `suite.ps1` in a separate verification folder to preserve the earlier snapshots. No dotenv was present in the source worktree or its parents, the test snapshot or its parents. The runner verified the identity of the loopback Phase 1 PostgreSQL cluster on port 55432, created a disposable `taskbot_quota_test_*` database for each invocation and set `PYTHON_DOTENV_DISABLED=1`.

```powershell
$verification = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification"
$baseline = "$verification/api-a0a4-a632230"
$result = "$verification/api-run-all-93237e7"
powershell -NoProfile -File "$result/suite.ps1" -Stage current -Label run-all-focus-final tests/contract/test_api_app_store_postgres.py tests/contract/test_api_http.py tests/contract/test_api_openapi.py
powershell -NoProfile -File "$result/suite.ps1" -Stage current -Label run-all-full
python "$baseline/compare_junit.py" "$baseline/full-final-junit.xml" "$result/run-all-full-junit.xml"
```

The focused API suite passed all 30 tests. The full suite collected 1,529 tests. It reported 1,474 passes and the same 55 failing IDs as the November 29 baseline. All eight added cases passed. The comparison had zero new failures, vanished tests or skips. Ten displayed failure messages changed with the snapshot path or generator address. The failure causes are the same. The local verification folder contains the JUnit, `run-all-full-compare.txt` and `run-all-full-failing-ids.txt` with the exact failing IDs. See the [baseline failure inventory](../plans/2026-11-29-plan-playwright-test-migration.md#the-55-baseline-failures).

The five changed Markdown files passed `npm exec --offline -- markdownlint-cli2 <files>`.

## Review

Agent C approved with fixes and identified no blockers.

- **(1) and (2).** The worker test drives `_run_accounts` with a stubbed CLI and checks each account's area, sales and cap. The warning test shows that five offers trigger the 30% warning and capping the same queue at one suppresses it.
- **(3).** Migration 005 undo checks for queued and running outside runs under an exclusive table lock. The PostgreSQL test checks that either status blocks rollback and that rollback succeeds after cancellation. The 004 undo removes the entire API schema.
- **(4).** Run-all now propagates inline intake validation errors as `422`. The HTTP test compares the full body with the batch endpoint and checks rollback.
- **(5).** The usage guide explains that an inline list can create a second open batch. After the active job finishes, automatic batch choice is ambiguous while both stay open.
- **(6), accepted.** A large inline request can hold the settings lock until commit. A switch-off PATCH or claim waits, and cancellation still applies to queued database runs.
- **(7).** The guide documents single-run error precedence and the digest change from adding explicit `area: "inside"` to a retry.
- **(8), accepted.** Run-all replay scans run history for child keys. The current table size does not warrant an additional index.
- **(9).** The open-batch check is unchanged. An open batch with zero pending items has an active run. Run-all detects that first as `operator_busy`.

The follow-up reran the three focused API files through the same `suite.ps1` snapshot under label `run-all-review-focus`. All 32 tests passed. Ruff formatting, Ruff lint, mypy and Markdown lint passed. Regenerating OpenAPI produced no diff. The earlier full-suite comparison applies to the implementation before this focused review commit.

## Open items

- Configure the separate preview login and verify the first successful live database run. [Database switch setup](../guides/operator-api-guide.md#database-switch)
- Verify database and outside runs through the actual supervisor against the dummy shop. The owner said they will try it. [DB6 acceptance](../plans/2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback)

## Live follow-up 2026-11-30

- The owner reported applying migration 005 to the live database. [Migration SQL](../../db_query/migrations/005-run-area.sql)
- The owner said “Approved” for DB6 daily cutover to database-queue runs through the API and gave no further scope. At 11:07 WIB the first live `POST /v1/runs` request used database mode, `area: inside`, `operator_ids: [operator_01, operator_02]`, and `max_items: 5000`. Outside remains dependent on the caller's confirmed monthly sales and closure state under D2. [DB6 approval](../plans/2026-11-26-plan-owner-questions-and-answers.md#db6-daily-cutover-approval)
- The request queued two runs. Both accounts immediately logged `account.run.fatal_error` with `ValueError: Set DB_PREVIEW_USER to a separate SELECT-only PostgreSQL login.` Both runs selected and processed zero items and made zero sales. The worker had no usable `DB_PREVIEW_USER`, meaning it was unset or matched `DB_USER`. The owner needs to create or choose a separate SELECT-only login, add its PostgreSQL passfile entry, set `DB_PREVIEW_USER` in `.env`, and restart `taskbot_serve.py`. [Required privileges and setup](../guides/operator-api-guide.md#database-switch)
- The owner requested the empty-map fix. In `248f402` on `refido/api-empty-maps`, run-all treats an empty `customer_numbers` or `outside_sales` map as omitted for mode checks and the digest. A non-empty map in an incompatible mode still returns `409 field_not_allowed_in_mode`. Older input runs with a digest computed from an empty customer map still replay. Swagger shows a synthetic inside database request with `max_items: 1`. [Controller](../../src/controllers/runs.py) · [OpenAPI](../api/openapi.json) · [HTTP tests](../../tests/contract/test_api_http.py)

### Empty-map verification

On `248f402`, the focused snapshot suite passed all 35 tests with zero failures, errors or skips. The counts were 19 PostgreSQL store tests, 13 HTTP tests and 3 OpenAPI tests. The new cases verified replay in both directions for inside database and input modes, plus replay of an older stored input digest. Non-empty maps in incompatible modes still returned 409.

The runner copy changes only its project path so it uses the isolated worker worktree's locked virtual environment. It verified the Phase 1 PostgreSQL cluster at `127.0.0.1:55432`, created a disposable `taskbot_quota_test_*` database, and ran from a snapshot with `PYTHON_DOTENV_DISABLED=1`. The cluster was stopped after verification. The local JUnit evidence is `empty-maps-248f402-junit.xml`.

```powershell
$result = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification/api-empty-maps-6b62a48"
powershell -NoProfile -File "$result/suite.ps1" -Stage current -Label empty-maps-248f402 tests/contract/test_api_app_store_postgres.py tests/contract/test_api_http.py tests/contract/test_api_openapi.py
```

`uv run --locked ruff format --check .` reported 297 files already formatted. `uv run --locked ruff check .` passed and `uv run --locked mypy .` found no issues in 294 source files. `uv run --locked python scripts/export_openapi.py` regenerated the committed schema, and the suite verified that it matches the API. Markdown lint passed for all five changed Markdown files.
