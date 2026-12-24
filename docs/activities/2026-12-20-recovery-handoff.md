# Recovery activation rehearsal and pre-push tests, 20 December 2026

Base `9c18b0e` includes the [recovery changes](2026-12-19-recovery-actions.md).
This work covers the two technical priorities in the
[17 December handoff](../handoff/2026-12-17-handoff.md#9-prioritas-18-desember)
and the [19 December activation request](../handoff/2026-12-19-handoff.md).
No changes to production navigation, sale or decision logic.

## F779

The Firefox interruption test assumed that every `NS_BINDING_ABORTED`
error carries Playwright's optional detach hint. Using separate worktrees
without dotenv, we alternated 12 isolated POST tests on each revision.
Each run used a fresh pytest base directory, the loopback shop and
`uv run --locked pytest -vv --tb=long --show-capture=all` on
`tests/integration/test_rekap_shadow.py::test_interrupting_post_navigation_is_named_by_its_silent_branch`.

| Revision | Passed | Failed | Failed repetitions |
| --- | ---: | ---: | --- |
| `d7a8f24` | 11 | 1 | 12 |
| `6812b12` | 10 | 2 | 7, 10 |

All three failures were `False is True` for `goto_error_detach_hint`.
All 24 payloads named the same `non_get` branch and
`ns_binding_aborted` category. Process and listening port snapshots
showed both failures with no other Firefox at start and a failure with
a concurrent browser probe. No causal claim about load follows from this.
The failure occurs on the base. The old December 17 traceback was unavailable.

A separate probe on the base observed the browser's first line with and
without `; maybe frame was detached?`. The latter failed. Playwright's
Firefox `ffPage.js` can relay a navigation abort directly. Its
`ffNetworkManager.js` reports a cancelled failed request via
`frames.js`, which adds the hint. The two arrival orders explain why
assuming a fixed suffix was unreliable.

The integration tests now observe the original `Page.goto` exception,
recognize exactly the two prefixes, and compare the emitted boolean
by identity. They keep the request, guard, log, outcome and submit assertions.
The unchanged unit cases in `test_rekap_rs3_goto_diagnostics.py` pin both
messages. Six GET/POST pairs passed, including a POST without the suffix.
A temporary mutation inverting the reader hint failed both tests at the
new comparison, once in each direction. The whole integration file passed
45 tests. No mutation was retained.

## F780

The first full suite run passed both F779 tests but exposed another race.
Of 4182 tests, 3931 passed, 250 skipped and
`test_failed_sale_page_reads_do_not_end_the_comparison` failed. The fake shop
counted sale-page GETs before the reader was active. An immediate dashboard
response could replace the old document before the guarded reader fetched
even one poll. The comparison still matched but `ui_reads_failed` was zero.

A test-only probe changed the synthetic poll interval from 5 to 150 ms
and counted actual Playwright fetches for the fixture path. This reproduced
the same assertion failure with zero guarded fetches. The F670 integration
case now holds the dashboard route until a real poll arrives during navigation.
The same slow-poll probe on the final test observed two guarded fetches,
both failing as intended. The new assertion requires a poll during navigation.
The existing match, UI failure count, log, dashboard read and submission
assertions remain in place. The poll interval in the repository is unchanged.
The [original F670 assessment](2026-12-08-rekap-rs2-shadow-fix.md)
remains separate from this test setup issue.

## Default API operations

[Issue 19](https://github.com/refido/TaskBot/issues/19) covers the
[default spec](../api/openapi.json). The matrix reads the method and path
pairs from that file, exercises real HTTP on loopback with isolated
PostgreSQL roles, and checks success data, error status and error code.
A new HEAD operation without checks fails the coverage assertion. The
OpenAPI tests also compare the committed spec to the generated spec.
The health error uses a closed database connection. Reports and journal
data are synthetic. The matrix queues requests with no executing sale worker.
No shop or live database was involved.

The [matrix](../../tests/contract/test_api_operation_matrix.py) writes
`operation-matrix.json` under the test's temporary folder. The 39 rows
below come from that file. All 78 checks passed.

**Since 2026-12-23** the matrix covers all 59 operations, including the 18 behind a switch. See the
[current matrix](2026-12-23-api-operation-matrix.md). The table below is the record of 20 December.

| Operation | Success | Error | Error code |
| --- | ---: | ---: | --- |
| `GET /v1/health` | 200 | 503 | `database_unavailable` |
| `GET /v1/settings` | 200 | 401 | `unauthorized` |
| `PATCH /v1/settings` | 200 | 412 | `version_mismatch` |
| `GET /v1/settings/history` | 200 | 422 | `invalid_request` |
| `GET /v1/operators` | 200 | 401 | `unauthorized` |
| `POST /v1/operators` | 201 | 409 | `operator_exists` |
| `GET /v1/operators/{operator_id}` | 200 | 404 | `operator_not_found` |
| `PATCH /v1/operators/{operator_id}` | 200 | 404 | `operator_not_found` |
| `DELETE /v1/operators/{operator_id}` | 200 | 404 | `operator_not_found` |
| `PUT /v1/operators/{operator_id}/credentials` | 204 | 422 | `invalid_request` |
| `GET /v1/operators/{operator_id}/queue-preview` | 200 | 422 | `invalid_request` |
| `GET /v1/operators/{operator_id}/daily` | 200 | 422 | `invalid_request` |
| `POST /v1/customers/search` | 200 | 422 | `invalid_request` |
| `GET /v1/deduplication/preview` | 200 | 422 | `invalid_request` |
| `POST /v1/deduplication/plans` | 201 | 422 | `invalid_request` |
| `POST /v1/deduplication/plans/{plan_id}/confirm` | 202 | 422 | `invalid_request` |
| `GET /v1/deduplication/jobs/{job_id}` | 200 | 404 | `dedupe_job_not_found` |
| `POST /v1/deduplication/jobs/{job_id}/cancel` | 200 | 404 | `dedupe_job_not_found` |
| `POST /v1/operators/{operator_id}/batches` | 201 | 409 | `idempotency_key_reused` |
| `GET /v1/batches` | 200 | 422 | `invalid_request` |
| `GET /v1/batches/{batch_id}` | 200 | 404 | `batch_not_found` |
| `DELETE /v1/batches/{batch_id}` | 204 | 404 | `batch_not_found` |
| `GET /v1/batches/{batch_id}/items` | 200 | 404 | `batch_not_found` |
| `POST /v1/operators/{operator_id}/runs` | 202 | 409 | `idempotency_key_reused` |
| `POST /v1/runs` | 202 | 409 | `idempotency_key_reused` |
| `GET /v1/runs` | 200 | 422 | `invalid_request` |
| `GET /v1/rekap-holds` | 200 | 422 | `invalid_request` |
| `GET /v1/runs/{run_id}` | 200 | 404 | `run_not_found` |
| `GET /v1/worker` | 200 | 401 | `unauthorized` |
| `GET /v1/run-evidence` | 200 | 422 | `invalid_request` |
| `GET /v1/runs/{run_id}/items` | 200 | 404 | `run_not_found` |
| `GET /v1/runs/{run_id}/totals` | 200 | 404 | `run_not_found` |
| `GET /v1/runs/{run_id}/summary` | 200 | 404 | `run_not_found` |
| `GET /v1/runs/{run_id}/summary/customers` | 200 | 404 | `summary_group_not_found` |
| `POST /v1/runs/{run_id}/cancel` | 200 | 404 | `run_not_found` |
| `GET /v1/customers/status-counts` | 200 | 401 | `unauthorized` |
| `GET /v1/recovery/events` | 200 | 401 | `unauthorized` |
| `GET /v1/recovery/events/{event_id}` | 200 | 404 | `recovery_event_not_found` |
| `GET /v1/recovery/events/{event_id}/customer-number` | 200 | 404 | `recovery_event_not_found` |

## Owner workflow

The [activation guide](../guides/recovery-activation.md) links the psql
preflight. The rehearsal used the existing Phase 1 fixture guard for
PostgreSQL 18 on loopback and disposable databases only. Use a clean
worktree, verified Phase 1 cluster, isolated test credentials and the
PostgreSQL client tools on PATH. Never run these tests from a checkout
that can reach installation dotenv files. For the opt-in database checks
the existing fixture needs `PILOT_DB_PASSWORD` in the test process only.
A skipped database test is not a pass.

```powershell
uv run --locked pytest -q tests/contract/test_api_openapi.py tests/contract/test_api_operation_matrix.py tests/contract/test_recovery_activation.py
```

All 14 tests passed. The [activation tests](../../tests/contract/test_recovery_activation.py)
cover a database before 007 and one with 007 already present. They check
a dry preflight, wrong address, port, database, swapped roles, queued run,
backup and archive listing, migration reruns, and refusal during a pending
recovery. A switched HTTP no-sale request reached the real worker handler
under the writer role. Replaying the request returned the same succeeded
job. Reapplying the grants preserved that history. The worker handler ran
directly in the test. There was no desktop click or supervisor process.
A separate rehearsal executed the three PowerShell blocks in the guide
against another disposable database with scripted synthetic inputs.
The backup listing passed. No restore was performed.

## Other checks

- The final `uv run --locked pytest -q` run on the code in `877712d`
  passed 3932 tests with 252 skipped, including passes for all 45
  cases in the shadow file. JUnit comparison with the first run shows
  only F780 changing result among shared IDs. The new operation discovery
  test in `3ccdab8` got a more precise name and an explicit failure
  assertion during the first run. Both newly added opt-in activation
  cases skipped on the default run and passed separately on PostgreSQL.
- `uv run --locked ruff format --check .`, `uv run --locked ruff check .`,
  `uv run --locked mypy .` and the six-file offline Markdown lint passed.
  All 27 local links checked in the new or updated documentation resolve.
- `tests/harness/replay_external.ps1 -Mode golden` passed all seven
  pairs and 56 raw business file comparisons in `golden-handoff20-0149`.
- In a separate disposable database, all 22 cases in
  `test_api_recovery_actions.py`, `test_settlement_normal_runs_postgres.py`
  and `test_rekap_settlement_run_postgres.py` passed. The test cluster
  had no other clients at shutdown and was stopped.
- The Windows release executable matched the ZIP for `63602c2`. The
  previous local build was backed up. No operational configuration,
  journal or database was opened. No push or live run.
