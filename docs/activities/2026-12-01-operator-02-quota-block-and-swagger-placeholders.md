# Operator 02 quota block and Swagger placeholders

On 2026-12-01 the owner queued today's run for `operator_01` and `operator_02` through `POST /v1/runs` in Swagger UI. `operator_01` ran and `operator_02` did not. This note records the diagnosis, the owner's fix and a related Swagger UI change: the parameter inputs now show example values instead of the parameter name. [Operator API plan](../plans/2026-11-28-plan-operator-api.md) · [Usage](../guides/operator-api-guide.md)

## Diagnosis

The evidence comes from the report folders under `reports/2026/`. These are local files and git does not track them. No database, dotenv file or shop session was opened during the diagnosis. Customer numbers were redacted from every command output.

- **Today's runs.** Two runs, `20261201_095928_c84c` and `20261201_100351_e7b6`, both included `operator_02`. In each run the account stopped within one second, with `account.run.fatal_error` and this error:

  ```text
  RuntimeError: Quota event bfaba425-d31e-471f-bb4d-a6443cddd1b5 has no recorded outcome.
  Check the shop receipt and use the quota recovery command.
  ```

  `operators/operator_02/summary.json` records zero customers, and the account status is `failed`. `operator_01` has no open event and processed its customers.
- **Origin.** A full-text search of `reports/` for the event ID first finds it in run `20261130_112223_baf4`. In that run `operator_02` submitted sales at 11:22:38 and 11:23:33. At 11:24:20 a navigation failed with `Page.goto: NS_BINDING_ABORTED` before the shop's confirmation was read. The [quota journal](../../src/database/quota_delivery/quota_journal.py) keeps such an event open (`ready=0`), because TaskBot cannot tell whether the sale took place. `require_resolved` refuses every later sale for that quota destination until the owner settles the event. See F292.
- **Recovery path.** The owner settles the event with the existing [recovery command](../../src/database/quota_delivery/recover_quota.py). The agent did not run it, because it reads the real `.env` and database ([AGENTS.md](../../AGENTS.md#safety-first)).

  ```powershell
  uv run --locked python -m src.database.quota_delivery.recover_quota operator_02 list
  # after checking the shop's transaction history for that customer:
  uv run --locked python -m src.database.quota_delivery.recover_quota operator_02 confirmed <event_id> <receipt_time_with_+07:00>
  uv run --locked python -m src.database.quota_delivery.recover_quota operator_02 no-sale <event_id>
  ```

- **Outcome.** The owner reported that the run is normal after the fix. This note does not record which action the owner chose (`confirmed` or `no-sale`) and the agent did not observe the run afterwards.

## F292 · VERIFIED · An unconfirmed sale on 2026-11-30 blocked operator\_02 until the owner settled it

Quota event `bfaba425-d31e-471f-bb4d-a6443cddd1b5` was opened in run `20261130_112223_baf4`. A navigation error at 11:24:20 on 2026-11-30 left it without an outcome. Both runs on 2026-12-01 stopped `operator_02` at account start with the `has no recorded outcome` error, and `operator_01` was not affected. This is the intended safety behaviour: one unconfirmed sale must never lead to a second sale. The only cost is that the operator does no work until the owner checks the shop receipt. Evidence: `account.run.fatal_error` in both runs' `application.log`, zero customers in each run's `operator_02/summary.json`, and the first occurrence of the event ID in `20261130_112223_baf4/application.log`. The owner reported normal runs after settling the event.

## F293 · VERIFIED · A quota event left open mid-run fails each remaining customer instead of stopping the account

In run `20261130_112223_baf4`, the event was opened during the run, so the account-start check had already passed. Between 11:26:35 and 11:26:58, `operator_02` logged 1,255 `transaction.unhandled_error` lines with the same quota event error, one for each remaining customer. Then `account.report_write_error` and `account.thread.crashed` reported the same error. No sale was attempted, so quota was not at risk. However, the run spent its whole queue on immediate failures and ended with a crashed thread instead of a clean stop. A run that starts with an open event stops cleanly at account start (F292). This note records the mid-run case only. Changing it is a separate behaviour decision for the owner.

## F294 · UNVERIFIED · Later operator\_02 runs on 2026-11-30 were not blocked by the open event

Runs `20261130_153145_b04e` and `20261130_163111_abac` processed `operator_02` customers after the event was opened. Neither log contains the quota event error. The journal is keyed by database host, port, database name, operator table and operator ID ([`DatabaseReportSyncer.open_journal`](../../src/database/quota_delivery/report_syncer.py)), so those runs most likely wrote to a different quota destination. This was not checked, because doing so means reading the configuration each run used.

## Swagger UI placeholders

Swagger UI 5.17.14 shows the parameter's name as the placeholder of an empty input, for example `Idempotency-Key`. The owner asked for an example input instead.

- [`src/api/http/app.py`](../../src/api/http/app.py) adds `PARAMETER_PLACEHOLDERS` and a small script to the `/v1/docs` page. A `MutationObserver` sets each input's placeholder and tooltip by parameter name. A `"<path> <name>"` key overrides the name for one operation. `{today}` becomes the viewer's local date.

  | Parameter | Placeholder |
  | --- | --- |
  | `Idempotency-Key` on `POST /v1/runs` | `e.g. 2026-12-01-run-1` |
  | `Idempotency-Key` on `POST /v1/operators/{operator_id}/runs` | `e.g. 2026-12-01-operator_01-run-1` |
  | `Idempotency-Key` on `POST /v1/operators/{operator_id}/batches` | `e.g. 2026-12-01-operator_01-batch-1` |
  | `If-Match` | `e.g. 7 (version from GET /v1/settings)` |
  | `operator_id` | `e.g. operator_01` |
  | `run_id`, `batch_id` | an example UUID |
  | `status` (free-text run filter) | `e.g. running or needs_review` |

- **Placeholder only, by design.** The inputs stay empty. If a dated example key were pre-filled and sent again the next day, the API would replay yesterday's run with `200` instead of queuing a new one.
- [`src/api/http/routes.py`](../../src/api/http/routes.py) rewrites the `Idempotency-Key` description to explain how to choose a key. [`docs/api/openapi.json`](../api/openapi.json) was regenerated with `scripts/export_openapi.py`. The contract changes only in that description.
- [`tests/contract/test_api_http.py`](../../tests/contract/test_api_http.py) adds `test_swagger_ui_shows_example_placeholders`. It opens `POST /v1/runs` in Swagger UI against the no-database server, clicks Try it out and checks the placeholder and the empty value. No existing test was changed.
- The first version of the placeholders included a longer explanation in brackets, which the input width cut off. A Playwright screenshot showed the problem, and the placeholders were shortened. The parameter description carries the explanation.

## Verification

Implementation commit `5bc7af7` on `refido/swagger-placeholders`, merged into `forge` as `4cda222`. The merge ran in a separate worktree because the main folder had the task branch checked out. The task branch was then deleted at the owner's request, and the main folder was switched back to `forge`.

- `uv run --locked ruff format --check .`, `uv run --locked ruff check .` and `uv run --locked mypy .` passed on the merged `forge` (323 files formatted, 320 source files type-checked).
- `uv run --locked python -m pytest -q --basetemp <scratch folder>` passed with 1,546 tests and 38 skips, both on the task branch and on the merged `forge`. The new test and `test_api_openapi.py` passed.
- A first full run without `--basetemp` reported 338 errors with the same cause: `PermissionError: [WinError 5] Access is denied` on `%TEMP%\pytest-of-user`. That is an environment problem with pytest's default temporary folder, not a test failure. A temporary folder in the agent's scratch directory removed it.
- `uv run --locked pytest` (without `python -m`) failed at collection with `ModuleNotFoundError: No module named 'src'` on these two contract modules. `python -m pytest` puts the repository root on the path.
- A Playwright check against the no-database server read the placeholders of `POST /v1/operators/{operator_id}/runs`, `GET /v1/runs/{run_id}` and `PATCH /v1/settings`, and a screenshot confirmed they are not clipped.

## Open items

- **F293.** Decide whether a quota event left open mid-run should stop the account at once.
- **Unfinished run metadata.** At the time of the diagnosis, neither 2026-12-01 run log had a `run.completed` line, and `run_meta.json` still said `running`. The worker was either still running or had been stopped. The owner later reported normal runs. The two folders were not rechecked.
- **Pytest temporary folder.** `%TEMP%\pytest-of-user` on this machine is not writable for the agent. Full-suite runs need `--basetemp` until the folder's permissions are fixed.
