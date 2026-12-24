# Parallel runs of named batches, 2026-12-22

Branch `feature/batches-parallel-run` from `forge` `5fa4ba5`. The owner asked that **Run batch**
work for several operators in parallel, like the usual multi-operator run (DEC-095). Nothing ran
against the real shop, the real database or the real journal.

## Cause

The worker already runs operators in parallel, but only runs that it claims together. It starts
one process for the claimed runs and claims again when that process ends. **Run batch…** queued
one run for one operator. A second operator's run was queued later, so it usually waited for the
first. `POST /v1/runs`, which queues several operators together, could not name a batch. With the
database switch on it could not run batches at all.

## What changed

| Part | Change |
| --- | --- |
| `POST /v1/runs` | Takes `batch_ids`, one open batch per operator. Same transaction, idempotency, locks and replay as before. Single and multi-operator runs share one batch check, `runs._batch_problem` |
| Batches page | A tick beside **Run batch…**, at most one per operator, and **Run ticked batches…** |
| Run form | **Batch** also for **Multi-operator**, with a batch choice per operator. The single and multi-operator forms use one map from operator to batch and one picker |
| Review | Each operator's batch, and how many operators can run at the same time |
| Terminal client | `runs start-all --batch OPERATOR=BATCH_ID`, repeatable |

The worker, the database schema and the switches are unchanged.

## How a wrong batch is prevented

- The form offers each operator only its own open batches. A second tick for the same operator is
  disabled until the first is cleared.
- The GUI reads the batches again at the review and once more before it submits. A changed batch
  sends nothing.
- The API locks each batch and checks that it belongs to that operator, is open, has pending items
  and has no active run. One refusal queues nothing.
- `batch_ids` refuses `operator_ids`, `customer_numbers`, `area`, `first_processing_day` and
  `outside_sales`. An empty `customer_numbers` or `outside_sales` map counts as omitted, as before.
- `batch_ids` sent as `null` or as an empty map is refused, so it cannot become a run of all
  operators. Leaving it out works as before, and the stored request digests do not change.

## Limits

- The account limit in Settings still applies. With a limit of 1 the runs follow each other, and
  the review says so.
- The worker claims again only when its current process ends, so new runs wait for a group that is
  already running. This is unchanged.
- An operator with a held quota journal keeps its run queued while the others run, as before.

## Proof that the runs overlap

Harness case `api_batches_parallel` uses the real API, supervisor, worker process and Firefox with
a dummy shop for two accounts. The shop serves neither customer page until both operators have
asked for one, so runs that follow each other cannot pass. operator_01 also has an older open
batch, which must stay untouched. Each operator sells once, from the named batch. With the account
limit changed to 1, the same case fails.

In `api_batches_isolated` operator_02 cannot log in. operator_01 still completes, and the batch of
operator_02 keeps its pending customer.

## Verification

On `0c4cb0a`, with synthetic records and no `.env` file in the worktree or above it. The later
commit changes this note only.

| Check | Result |
| --- | --- |
| `ruff format --check`, `ruff check`, `mypy .` | Clean, 414 files typed |
| Full suite without a database, in nine parts | 4429 passed, 270 skipped, 0 failed |
| 17 PostgreSQL contract files, each on its own disposable database | 321 passed |
| Ten harness cases: both new ones, `api_direct`, `api_crash`, `api_sequence`, `api_run_all_input`, `api_db_run_all`, `api_db_switch_claim`, `api_db_settlement`, `api_input_settlement` | All PASS |
| Golden master, `replay_external.ps1 -Mode golden` | PASS |
| GUI: `cargo test`, `cargo fmt --check`, Clippy with default, `bench` and `fixture` features | 367 passed, 5 ignored; clean |
| Nine mutations, one at a time: five in the API, four in the GUI | Each failed at least one test |

The GUI tests use the GUI's own fixture API. They compare the exact request body with the one the
API tests send. The GUI program itself was not started against the real API and worker.
