# Operation matrix for every API route, 2026-12-23

Branch `test/api-operation-matrix` from local `forge` `07698ee`. This closes W18: the 18 operations
that exist only behind a switch had no row in the matrix
([F809](2026-12-22-plan-audit.md#f809--verified--eighteen-switch-gated-operations-are-outside-the-matrix),
[F783](2026-12-21-plan-handoff-recap.md#f783--verified--the-operation-matrix-covers-the-default-spec-only)).

Only tests and documents changed. The API, its two published documents, the migrations and the GUI
are the same as in `07698ee`, so the owner has nothing to install or switch.

## What is covered now

| | Before | Now |
| --- | --- | --- |
| Operations in the matrix | 41, all switches off | 59: the same 41, and the 18 behind a switch |
| Default operations with every switch on | Not checked | Checked. All 41 give the same results |
| Request without a token | Five operations | Every operation except `GET /v1/health`, also with a wrong token |
| Switch off | Per feature, in its own test file | Every switched operation, while the other switches stay on |
| A new route without a check | Noticed only if it was in the default document | Fails without a database, also when the route is hidden from the document |

Each check sends real HTTP to a loopback server. PostgreSQL is a disposable database with the
separate API, worker and preview logins. Reports, journals, customers and tokens are synthetic. No
shop, live database or real dotenv file was used, and no sale worker runs.

For one operation the order is: no token, switch off, the refusals, the success, and then a last
refusal. If a request that was refused before the success had an effect, the success would fail.

## A new route cannot be missed

Three gates run without PostgreSQL, so a normal test run has them too:

1. **Served = documented.** The test starts the app the way `api_server.py` does and compares every
   route it answers with the published document, once with all switches off and once with all on.
2. **Documented = checked.** The test reads the matrix file itself and requires exactly one check
   for each of the 59 operations.
3. **The gates fail when they should.** A new documented, hidden, WebSocket or mounted route is
   added on purpose, and the comparison must fail and name it.

A plain loop over FastAPI's `app.routes` is not enough for gate 1. An included router is one entry
in that list, so almost every route would be skipped without an error. The gate uses
`fastapi.routing.iter_route_contexts`, which also lists routes that are hidden from the document.

## The 18 switched operations

"Refused" leaves out what every row also has: 401 `unauthorized` without a token, and 404
`not_found` while its own switch is off and the others are on. Manual correction needs the recovery
switch, so both are off for the four recovery actions. ×2 and ×3 are different wrong requests with
the same answer. `GET /v1/diagnostics/logging` takes no input and reads no database, so 401 is its
only refusal.

| Operation | Switch | Success | Refused |
| --- | --- | ---: | --- |
| `POST /v1/recovery/events/{event_id}/confirmed` | Recovery actions | 202 | 409 `conflict` ×3 |
| `POST /v1/recovery/events/{event_id}/no-sale` | Recovery actions | 202 | 409 `correction_required` |
| `POST /v1/recovery/events/{event_id}/drain` | Recovery actions | 202 | 409 `conflict` ×2 |
| `GET /v1/recovery/jobs/{job_id}` | Recovery actions | 200 | 404 `not_found` |
| `GET /v1/standalone-runs` | Standalone runs | 200 | 422 `invalid_request` |
| `GET /v1/standalone-runs/{report_run_id}` | Standalone runs | 200 | 404 `run_not_found` |
| `GET /v1/diagnostics/logging` | Diagnostics | 200 | 401 `unauthorized` |
| `GET /v1/operators/{operator_id}/db2-preview` | DB2 preview | 200 | 422 `outside_inputs_required` |
| `POST /v1/operators/{operator_id}/db2-preview/manual-comparison` | DB2 preview | 200 | 422 `invalid_customer_number` |
| `POST /v1/operators/{operator_id}/db2-preview/day-comparisons` | DB2 preview | 201 | 409 `comparison_open` |
| `POST /v1/db2-preview/day-comparisons/{comparison_id}/close` | DB2 preview | 200 | 404 `comparison_not_found` |
| `DELETE /v1/db2-preview/day-comparisons/{comparison_id}` | DB2 preview | 204 | 404 `comparison_not_found` |
| `GET /v1/recovery/corrections` | Manual correction | 200 | 422 `invalid_request` |
| `GET /v1/recovery/events/{event_id}/correction-preview` | Manual correction | 200 | 404 `recovery_event_not_found` |
| `POST /v1/recovery/events/{event_id}/corrections` | Manual correction | 202 | 428 `precondition_required`, 412 `evidence_changed`, 422 `checks_incomplete`, 409 `idempotency_key_reused` |
| `GET /v1/recovery/corrections/jobs` | Manual correction | 200 | 422 `invalid_request` |
| `GET /v1/recovery/corrections/jobs/{job_id}` | Manual correction | 200 | 404 `not_found` |
| `POST /v1/recovery/corrections/jobs/{job_id}/cancel` | Manual correction | 200 | 409 `not_cancellable` |

The matrix also compares the exact rows in `recovery_job` and `recovery_correction` at the end,
because the worker takes its orders from those two tables.

- **`no-sale` has two forms.** With the manual correction switch on, the older route answers 409
  `correction_required` and the reviewed route takes over. Its 202 is therefore checked on the
  server where only that switch is off.
- **Private data.** No reply except the customer-number reveal may contain a synthetic customer
  number, and switched operations must answer `Cache-Control: no-store`.

The 41 default operations keep the results of the
[first matrix](2026-12-20-recovery-handoff.md#default-api-operations), plus the two routes of the
[three-month rule](2026-12-23-three-month-rule.md). Returning a customer now also shows 428
`precondition_required` and 412 `stale_review`.

## Do the checks notice mistakes?

- **Deliberate mistakes.** 78 mistakes were put into copies of the code, one at a time: 55 checked
  by the matrices and 23 by the gates. Examples are an unmasked number, a check that is skipped, a router
  without the token, a switch that is always on and a hidden route. All 78 were caught, and the
  unchanged copies passed.
- **Meaningless answers.** A second probe replaced the values in each successful reply, or emptied
  its lists. It found four weak checks, all in the older default group: queue preview, daily
  recap, run evidence and Rekap holds. They now compare exact values, and the repeated probe found
  none in either matrix.

## Verification

All on commit `be1fa4c`, except the first row. Later commits change documents only.

| Check | Result |
| --- | --- |
| Red first: gate 2 before the new checks existed | Failed and named the 18 switched operations |
| Both matrices | 41 rows with 83 refusals, and 59 rows with 143 refusals. The 41 shared rows are the same |
| Full Python suite with PostgreSQL, in 35 parts, each with its own database | 4,909 passed, 0 failed, 4 skipped. The four need the Windows right to make symlinks. That is the 4,899 of `5d8b441` plus the 10 new tests |
| `ruff format`, `ruff check`, `mypy` (429 files), Markdown lint | Clean |
| Golden master | Not run again. Nothing outside `tests/` and `docs/` differs from `5d8b441`, where 7 pairs and 56 file comparisons passed |

Three of the suite's tests read archived golden folders that the scratch profile does not contain.
They were skipped there, and passed when the file was run on its own with access to the archive.

## Limits

- One success and at least one named refusal per operation is a contract check, not every rule of a
  feature. Those rules stay in the feature's own test files.
- The matrix stops when an order is stored. What the worker then does is covered by the recovery and
  settlement tests.
- The two matrices need the test cluster and are skipped without `PILOT_DB_PASSWORD`. The gates
  above are not.
- Both matrices use the current day. Between 23:57 and 00:01:30 WIB they wait up to about 4.5
  minutes, like the other tests of that kind (F817).
- P6 and any other new operation must add its document entry and its check in the same change.
