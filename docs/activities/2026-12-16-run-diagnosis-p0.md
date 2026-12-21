# Why a run ended, the worker and the daily evidence (P0)

On 2026-12-16 the owner asked to build P0 of the recommendation after the
[December 16 handoff](../handoff/2026-12-16-handoff.md): show clearly why a run failed;
tell transaction errors, skipped customers, out of stock and the remaining queue apart; show
the real worker state; show the settlement state and the held customers; keep the error
name when a run's preparation fails; and automate the daily run evidence. Technical
statuses and compatibility stay as they are. Task `task_59b6a4fccfd1`, branch
`feature/run-diagnosis-p0` from `forge` at `48b5569`. Nothing ran against the real shop or
its database, and no shop request was added (DEC-092).

## What changed

| Part | Change |
| --- | --- |
| Preparation failure | `api_worker._execute_owned` records the error class on each claimed run (`run_execution.record_preparation_failure`): status `needs_review`, as before, with `status_reason` `preparation_failed:<ExceptionName>` instead of the supervisor's `worker_stopped_during_run`. Nothing ran, so no item is released. If the write fails, the supervisor recovers the runs as before. See F776. |
| Rekap facts per account | With settlement or the fence on, the account outcome (`run_meta.json`, `account_outcomes`) gains `rekap_fence`: customers left out at the selection and during the run (before their lookup or just before the sale), whether the hold check could not be read, and the in-run settlement state. These are the facts the log carries as `rekap_hold_skipped`, `rekap_fence_failed` and `account.rekap_settlement`. With both off, the outcome is unchanged. `CustomerFenceError` moved to `src/shared/transaction_outcome.py` so the runner can name it without importing the browser workflow; a selection read error now raises it too (same outcome, `failed`). |
| Run detail | `GET /v1/runs/{id}` adds `diagnosis` (`src/api/run_diagnosis.py`): a fixed `cause`, the `error_type`, the `factors`, the outcome split (requested, processed, remaining, completed, transaction errors, customers skipped without out of stock, out of stock, unconfirmed), `rekap_fence` and the shadow verdicts. `status` and `status_reason` are unchanged. A value that cannot be read is `null`, never `0`. A live run reads no file. |
| Worker | `GET /v1/worker` reads whether a supervisor holds its database lock in `pg_locks` (`supervisor_lock` `held` or `absent`) and counts running and queued runs. It takes no lock and does not call a held lock healthy. |
| Daily evidence | `GET /v1/run-evidence?day=` (`src/api/run_evidence.py`) gives one WIB day's runs, at most 500 with `partial`, and per operator the sums, the unreadable counts and how many runs each Rekap sum covers. No customer number, raw reason or file name. A day that overflows the calendar is `422 invalid_day`. |
| Terminal client | `taskbot_api runs worker` and `taskbot_api runs evidence [--day]` read the two new routes ([CLI guide](../guides/taskbot-api-cli.md)). |
| GUI | The run detail has **Why the run ended**, folded for a clean run. The Dashboard shows the supervisor lock instead of "Worker status unknown" and a **Today's run evidence** card with **Copy evidence**. An older backend without the routes keeps "Worker status unknown" and says the evidence is unavailable. No text suggests starting a run again. |

### Reading rules

- Every value comes from the run's own operator: its row, `account_outcomes[operator]` and
  `operators/<operator>/`. A report folder shared by several operators is never mixed.
- Report files are read only inside the run's report folder. A link that leads outside is
  not followed (tested with a junction).
- The cause codes, the settlement states and the exception name are allow-listed or checked
  against a class-name pattern; anything else becomes `review_required`, `null` or `Error`.
- A `rekap_fence` block is read whole or not at all: the three counts must be non-negative
  integers, `fence_failed` a boolean and the state `null` or allow-listed. A malformed block
  is `null` for that run only; the day's other runs still count.
- Status counts are sparse: a status absent from a valid map is `0`. A present value that is
  not a non-negative integer, or a map without `total`, makes the split `null`.
- Each shadow verdict is read on its own; a malformed or missing one is `null`, and that run
  is left out of the day's shadow sums.

## F776 · VERIFIED · A refused preparation left no error name on the run

`_execute_owned` printed `Could not prepare the runs: <Name>` to standard error and
returned exit code 1. The supervisor then marked the runs `needs_review` with `worker_stopped_during_run`, the
same reason as a worker killed mid-sale. On December 16 the afternoon refusal
(`SettlementSourceUnsupportedError`) could only be inferred. Evidence: the existing test
`test_child_that_cannot_prepare_leaves_the_review_to_the_supervisor` shows the child wrote
nothing. Fixed as above; the stderr line stays.

## Verification

All runs used `PYTHON_DOTENV_DISABLED=1`, the local test cluster `taskbot_phase1` and
disposable `taskbot_quota_test_rdp0_*` databases that were dropped afterwards. Nothing touched
the real shop or its database.

| Check | Result |
| --- | --- |
| `ruff format --check .`, `ruff check .`, `mypy .` | clean (391 source files) |
| Full `pytest` | 3911 passed, 244 skipped. The first run failed `test_command_table_covers_every_schema_operation`, because the terminal client had no command for the two new routes; `runs worker` and `runs evidence` were added. |
| `tests/contract/test_run_diagnosis.py` | 51 passed: causes, factors, null versus `0`, malformed fence blocks, counts and shadow verdicts, one malformed run in a day, path confinement through a junction, HTTP detail, worker and evidence |
| PostgreSQL contracts | `test_run_diagnosis_postgres` 3, `test_api_http` 66, `test_api_app_store_postgres` 29, `test_worker_ownership_postgres` 10, `test_settlement_normal_runs_postgres` 14, `test_rekap_settlement_run_postgres` 3, `test_rekap_holds_http` 7, `test_status_rules_postgres` 22, `test_rekap_batch_fence_postgres` 35, all passed |
| Mutation checks | 6 of 6 caught: path confinement, the fence state allow-list, the fence boolean, a malformed count read as valid, unreadable outcomes as `0`, and a preparation failure that is not recorded |
| Golden master (`replay_external.ps1 -Mode golden`) | PASS: 7 pairs, 56 business-file comparisons, both operator tables, raw checks, recovery second drain identical, 14 disposable databases dropped |
| Harness cases | `api_direct`, `api_crash`, `api_db_settlement`, `api_input_settlement`, `api_db_run_all` PASS |
| GUI | `cargo fmt --check`, clippy `-D warnings` with no features, `bench` and `fixture`, and `cargo test --locked` 341 passed, 5 ignored |
| OpenAPI and drift | `docs/api/openapi*.json` and `gui/contract-projection.txt` regenerated; `test_api_openapi` 10 passed and the drift test passes |
| markdownlint | 0 issues |

## Open points

- The daily evidence covers runs by submission day. A run that ends after midnight counts
  on the day it was submitted.
- `GET /v1/run-evidence` reads each run's report files. The Dashboard asks for it on each
  poll with an 8-second limit; on a timeout the card says the evidence is unavailable.
- Publication preparation stays with a separate task, as the owner asked.
