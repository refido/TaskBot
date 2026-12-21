# Queue preview and daily customer updates

The API exposes two authenticated read-only views for an operator mapped to `OPERATOR_1` or `OPERATOR_2`. Both use an independent PostgreSQL preview login and the current `mask_nik` policy. [User guide](../guides/operator-api-guide.md#preview-the-queue-and-list-daily-updates) · [OpenAPI contract](../api/openapi.json)

## API contract

- `GET /v1/operators/{operator_id}/queue-preview` accepts `limit` (1–100, default 100) and `first_processing_day` (default false). The body has `business_day`, `first_processing_day`, `eligible_count`, `total_count` and `rows`. Both counts cover the entire inside-area queue in one snapshot. Each row has `position` and `reason` along with the customer fields.
- `GET /v1/operators/{operator_id}/daily` accepts `day` (YYYY-MM-DD, default current WIB day), `limit` (1–500, default 100) and `offset` (default 0). The body has `day`, `limit`, `offset`, `total` and `rows`.
- The customer fields are `nik`, `name`, `updated_at`, `status_description`, `status_code`, `last_transaction_at` and `quota`. Both routes require the bearer token and return a structured `503 preview_unavailable` when the preview login cannot be used. [Routes](../../src/api/http/routes.py)

## F295 · VERIFIED · DB2 order and WIB boundaries

**VERIFIED.** The queue uses the existing DB2 classification SQL, including the stored description `Max kuota reached` and the priority associated with the first processing day. The legacy writer defines `NAMA_KONSUMER`, `KUOTA`, `MAX_KUOTA`, and `UPDATED_TIME` and `LAST_TRANSACTION_TIME` as `timestamp without time zone`. Daily comparisons use the stored WIB clock from midnight inclusive to the next midnight exclusive. The HTTP contract serializes times as UTC instants. [DB2 classification](../../db_query/queries/db2-customer-selection-preview.sql) · [Legacy schema](../../src/database/operator_quota_store/_operator_sql.py) · [Read queries](../../src/database/operator_customer_views.py)

The queue caps the combined eligible and review list at 100. Its position, customer number and reason match the run path on the same synthetic table. The daily list orders by update time then customer number and gets its total and page in one read-only snapshot. Offset pagination keeps customer number values out of pagination parameters. A customer changing after one page can shift offsets on later requests. The views read current legacy rows, including blocked records, and names remain visible under masking. The role check rejects table write rights, and the API login's grants stay unchanged. [PostgreSQL cases](../../tests/contract/test_operator_customer_views_postgres.py) · [Role guard](../../src/database/customer_selection_preview.py)

## Verification

Compared feature revision `c44cbfd` from its worktree with forge baseline `9309f9e` from an isolated archive. Both ran with `PYTHON_DOTENV_DISABLED=1`. PostgreSQL verification used disposable test databases on the verified `taskbot_phase1` loopback cluster at port 55432 and a synthetic passfile login. The JUnit reports and harness artifacts are under `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/queue-preview-9309f9e`.

- `uv run --locked python -m pytest -q tests/contract/test_operator_customer_views_postgres.py tests/contract/test_api_http.py tests/contract/test_api_openapi.py -k 'customer_view or test_queue or test_daily or needs_the_token or test_committed_document' --basetemp <scratch>` returned 17 passed and 22 deselected with the test-cluster fixture enabled through `PILOT_DB_PASSWORD`.
- Temporarily removing the database queue limit clamp made `test_queue_hard_limit_with_more_than_100_eligible` fail with one extra row, position 101. The clamp was restored.
- `uv run --locked python -m pytest -q --basetemp <scratch> --junitxml <report>` ran on its own for the baseline and candidate. The baseline had 1,546 passed and 38 skipped. The candidate had 1,557 passed and 42 skipped. `uv run --locked python scripts/compare_junit.py <baseline.xml> <candidate.xml>` found 15 added cases, zero vanished cases, zero new failures and zero status changes among existing cases. The four new PostgreSQL cases skipped by default passed in the opt-in suite.
- `uv run --locked ruff format --check .` reported 326 formatted files. `uv run --locked ruff check .` passed, and `uv run --locked mypy .` reported zero issues in 323 source files. `npm exec --offline -- markdownlint-cli2 <changed Markdown files>` reported zero issues. Importing `api_server` loaded no Playwright, browser-automation or sale-workflow modules.
- `uv run --locked python scripts/export_openapi.py` generated the 18-path contract. Comparing with the baseline showed two new paths and four new schemas, with all baseline entries equal.
- `tests/harness/run.ps1 -Case api_db_inside -Artifact <verification scratch>` passed. The database-queue run and the manual CLI consumed the same customer order and agreed on the shop ledger, journal, normalized database rows, and CSV and JSONL report bytes.
- `tests/harness/replay_external.ps1 -Mode golden -Output <verification scratch>` passed seven case pairs and 56 business-file comparisons, both operator tables, diagnostic signatures and the raw comparisons. The recovery replay's second drain was identical. The replay dropped all 14 disposable databases it created.

Verification covered synthetic fixtures and the isolated dummy shop. Live deployment and live endpoint checks were outside this task. No owner decision remains open for these two API routes.

## December 2 review follow-up

Revision `e4ee8e0` adds the queue counts, clarifies the Swagger descriptions for the daily date and unsupported operator tables, and logs one startup warning if the preview login is unset or shared. The read-only preview connection identifies itself as `taskbot-preview`. The queue computes both counts over the same DB2 result that supplies the capped rows, including zero counts for an empty queue. The DB2 run path still returns its original rows.

- The three API and PostgreSQL contract files ran together with `PILOT_DB_PASSWORD` enabled and returned 26 passed and 15 skipped. All five opt-in customer-view PostgreSQL cases passed, including the real `capture_preview` call compared with `read_preview` on the same fixture. The 15 pre-existing HTTP cases require the separate `TASKBOT_QUOTA_TEST_DB` fixture.
- The queue prefix matched DB2 at limits 1, 50 and 100 on 120 eligible rows whose position order differs from customer number order, two held rows including a cross-operator overlap, and two excluded outside-area rows. Mutation M2 replaced the pre-limit ordering with `ORDER BY customer_number`. The test failed at limit 1 because it received a held row in place of position 1. The source was restored byte for byte.
- `tests/harness/run.ps1 -Case api_db_inside -Artifact <verification scratch>` passed again after setting the application name. The test cluster was stopped and confirmed down. The external golden-master results above cover the initial feature revision.
- `uv run --locked ruff format --check .`, `uv run --locked ruff check .`, `uv run --locked mypy .` and the five-file Markdown lint passed. The regenerated 18-path OpenAPI contract passed its equality check.
- The first default-suite run exposed a test-order dependency when an earlier Uvicorn test configured logging. The warning reached stderr but bypassed pytest's root log capture. Revision `a3335da` attaches the capture handler to the named logger for the duration of the test.
- The final default suite at `a3335da` ran alone with `uv run --locked python -m pytest -q --basetemp <scratch> --junitxml <report>`. It returned 1,558 passed and 43 skipped. Comparing the reports with `scripts/compare_junit.py` against forge `9309f9e` found 17 added cases, including five PostgreSQL cases skipped by default, with zero new failures, vanished cases or changes in the outcomes of existing cases.

The follow-up artifacts are under `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/queue-preview-review-d62a252`.
