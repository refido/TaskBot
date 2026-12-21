# SQL layout and customer search API

Branch `refido/db-query` started at forge `ba3161c`. The SQL layout is in `07b9970` and the API is in `c7fd4da`. The checks used synthetic records and the disposable test environment. Deployment to the owner's live folder is pending.

## F302 · VERIFIED · SQL layout and file identity

Git identifies all nine moved files as 100% renames. The committed `maintenance/deduplicate.sql` preserves the owner's original bytes, including CRLF, with SHA-256 `EA56EBCDC6E52C1E69A02C62B38680C5945F08AE0FF733307827B25045059C6A`. It was copied without execution. `git check-ignore --no-index` confirmed that the local query notebook, an arbitrary new root SQL file, `backup/x.sql`, a nested dump and a nested SQL backup are ignored. The same check found zero ignored paths among the tracked SQL files, the README and the maintenance script. [SQL layout](../../db_query/README.md)

For deployment, allow active runs to finish and stop the API, worker and CLI processes using DB2 before updating the checkout. The DB2 SQL path is resolved by the running process and the file is read on each call. An old process operating during the move would fail to read the classifier. Restart against the updated tree. Search and counts use the existing read-only preview login and require no additional migration or grants. [Operator API guide](../guides/operator-api-guide.md#search-customer-records-and-count-statuses) · [Preview SQL loader](../../src/database/customer_selection_preview.py)

## F303 · VERIFIED · HTTP contract and test comparison

`POST /v1/customers/search` filters one or both operator tables by area, status, quota, WIB update dates and JSON-body customer numbers. It returns a total, a page of daily-list fields and the source table per row. The controller applies `mask_nik`, including to exact lookups. `GET /v1/customers/status-counts` returns per-table totals and groups by source, stored operator, conflict, numeric status code and description. The per-table customer number primary key already prevents same-table duplicates. The saved-query mapping records the original heading discrepancies. [API contract](../api/openapi.json) · [Saved-query mapping](../guides/operator-api-guide.md#search-customer-records-and-count-statuses)

- Individually running `python -m pytest -q --basetemp <scratch> --junitxml <report>` on the isolated forge archive and `uv run --locked python -m pytest` with the same options on `c7fd4da` returned 1,558 passed and 43 skipped, then 1,589 passed and 47 skipped. Both used the locked environment and `PYTHON_DOTENV_DISABLED=1`.
- `uv run --locked python scripts/compare_junit.py <base.xml> <candidate.xml>` reported 35 added IDs, four opt-in additions skipped by default, and zero vanished IDs, new failures or changed statuses among existing cases. Its exit code was 1 because the case ID set grew.
- The HTTP tests observed the real Uvicorn access record for body lookups, checked the request path and confirmed the synthetic customer number and name were absent from captured logs. Validation errors omitted submitted values and unknown JSON keys. Swagger showed its search-body placeholder, and the generated OpenAPI matched the committed snapshot. Comparing the parsed JSON against forge found two additive paths and no changes to any existing path or schema.
- Temporarily forcing masking off failed `test_customer_search_uses_body_and_keeps_customer_data_out_of_access_log[True]`. Temporarily allowing a limit of 101 failed `test_customer_search_validation_keeps_request_values_private[body1]`. Both mutations were restored before the full suite.
- `uv run --locked ruff format --check .` checked 330 files, `uv run --locked ruff check .` passed and `uv run --locked mypy .` checked 324 modules without errors. The Python implementation extends modules that are already in the strict list. `npm exec --offline -- markdownlint-cli2 <changed Markdown files>` passed. The relative-link audit found no new broken links and four links broken on both forge and the candidate.

## F304 · VERIFIED · PostgreSQL customer views and migration consumers

The tests verified the cluster name, data directory and port, and provisioned database names matched the test allow-list at `127.0.0.1:55432`. The preview and count paths use the existing read-only repeatable-read snapshot, check the preview login's privileges and apply a five-second statement timeout. The PostgreSQL cases exercised both tables, the area and quota rules, both status fields, WIB midnight edges, source tagging, ties, paging, aggregate grouping and refusal of a writable preview role. [Read queries](../../src/database/operator_customer_views.py) · [Opt-in fixtures](../../tests/contract/test_operator_customer_views_postgres.py)

With a disposable database from `tests/harness/isolation.py`, the cluster's test credentials supplied in process and `PYTHON_DOTENV_DISABLED=1`, run the following from the isolated checkout. This returned 97 passes. The database and role inventory matched its initial state after teardown.

```powershell
uv run --locked python -m pytest -q --tb=short --basetemp <scratch> --junitxml <report> `
  tests/contract/test_operator_customer_views_postgres.py `
  tests/contract/test_api_app_store_postgres.py tests/contract/test_api_http.py `
  tests/contract/test_db1_customer_queue_example.py tests/contract/test_quota_receipts_postgres.py
```

The moved 004 apply and undo paths were exercised by the app-store and real-HTTP suites. The upgrade test exercised 005 and its undo. Both the SQLite and PostgreSQL DB1 tests loaded the moved example, and the DB2 tests loaded the moved classifier and compared results with the CLI capture. [Migration contract](../../tests/contract/test_api_app_store_postgres.py) · [DB1 contract](../../tests/contract/test_db1_customer_queue_example.py)

`tests/harness/run.ps1 -Case api_db_inside -Artifact <verification output>` passed. The case applied the moved 004 schema and grants, read DB2 through the preview role and compared the database queue against the manual CLI. The two runs agreed on customer order, the shop ledger, the journal, normalized database rows and CSV and JSONL report bytes. The harness dropped its disposable database, API role and preview role. [Harness parity assertions](../../tests/harness/database_cases.py)

## F305 · VERIFIED · External golden master

`tests/harness/replay_external.ps1 -Mode golden -Output <verification output>` exited 0 with seven reference/candidate pairs and 56 business-file comparisons. Both operator tables, receipts and diagnostic signatures matched. Each pair passed the raw file comparison, and a second recovery drain was identical. The replay reported dropping all 14 disposable databases. [External replay entry point](../../tests/harness/replay_external.ps1)

After the checks, `pg_ctl -m fast -w stop` stopped the test cluster. `pg_ctl status` found no server in the data directory and `pg_isready -h 127.0.0.1 -p 55432` returned no response. Live rollout and endpoint verification remain open.

Verification artifacts are under `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/db-query-ba3161c`.

## F306 · VERIFIED · Pre-existing error response echo on other routes

Agent C's independent review of `b7da2fd` found two validation probes where unknown JSON keys came back to the authenticated caller. The affected routes were batch creation and run-all. The same behavior existed before customer search. Search validation removes unknown keys from its error locations. The other routes retain their prior behavior under this review's scope. [Validation handler](../../src/api/http/errors.py)

## F307 · VERIFIED · Review corrections to SQL tracking and search

The SQL directory now ignores every file by default and tracks only exact file paths in the allow-list. `git check-ignore --no-index` ignored 24 private or arbitrary example paths, including nested notebooks, CSVs and SQL under a new subdirectory. All 12 tracked paths remained eligible. The November 29 handoff and the owner's answer match their historical wording again. [SQL tracking rules](../../db_query/README.md)

Customer search accepts `exclude_statuses`, with exclusions taking precedence over inclusion. The guide maps the saved status and quota filters, distinguishes access-log privacy from PostgreSQL's own timeout logging, and documents the masking behavior. The OpenAPI status-count response no longer advertises 422. The shared DB2 reader in `customer_selection_preview.py` was untouched in this follow-up, so the external golden replay from F305 was retained. [Operator guide](../guides/operator-api-guide.md#search-customer-records-and-count-statuses)

The focused API and contract run had 49 passes and 12 skips. Temporarily logging the synthetic submitted number on `uvicorn.error` failed the privacy test. The mutation was reverted. The full default run returned 1,591 passes and 48 skips. Comparing `review-full.xml` with `candidate.xml` found three added IDs and no changed or vanished existing IDs. Ruff format, Ruff lint, mypy, Markdown lint and the relative-link audit passed. The statement-timeout and two-table exclusion case requires the shared PostgreSQL slot.
