# Deduplicate through the operator API worker

Implementation branch `refido/dedupe` starts from `b7da2fd` and includes the reviewed SQL layout. DEC-047 covers the backend and synthetic verification. The owner controls live maintenance. [Operator instructions](../guides/operator-api-guide.md#deduplicate-across-operator-tables)

## F360 · VERIFIED · Deduplication admission and lock order

This finding records the initial admission design. F367 records the revised lock order.

Run submission, run claiming and batch intake take the existing transaction-scoped intake advisory lock. The maintenance worker first performs non-locking plan and registry reads. It then takes every existing quota-journal lease and both mapped registry leases in sorted order, with no wait on a held lease. With the leases held, it opens a new READ COMMITTED transaction and takes the intake lock, then the registry lock and both operator table locks in numeric order. It rechecks active runs, pending affected batch items, plan expiry, registry identity and locked rows. The terminal write and commit complete before any journal lease is released. [Run submission](../../src/controllers/runs.py) · [Run claiming](../../src/controllers/run_execution.py) · [Maintenance execution](../../src/controllers/dedupe_execution.py)

The claim path may hold the intake lock while probing a lease, but its SQLite probe is nonblocking. It can skip a locked operator and release admission while maintenance waits. Intake and run submission hold admission before reading operator rows, and maintenance holds admission before requesting operator table locks. Journal startup drain and report delivery acquire the same journal lease before database writes. Supervisor recovery of interrupted API runs updates database records without taking journal leases. These orders avoid a cycle between maintenance and the participating paths.

A previously unseen CLI identity can create a new journal after the scan. Its operator-table writes still wait for the database locks, and a subsequent sale can recreate an overlap. Owner confirmation requires the CLI to stay stopped. Active leases or outstanding events for any known folder, including another destination, prevent execution. Incomplete or unreadable folders fail closed. [Journal checks](../../src/database/deduplication_journals.py)

## F361 · VERIFIED · Recovery and approval checks

The lease tests use temporary recovery roots. They cover an alternative CLI ID, both missing registry leases, a locked unrelated folder, open and undelivered events across folders, an unreadable SQLite file, an incomplete folder and a missing recovery root. Six deliberate mutations failed their intended tests: releasing an existing lease guard, ignoring outstanding events, treating a missing directory as empty, treating unreadable state as empty, bypassing an operator approval and accepting owner confirmation while the CLI is active. All mutations were reverted. [Recovery tests](../../tests/contract/test_deduplication_journals.py) · [HTTP tests](../../tests/contract/test_api_http.py)

The work touches the supervisor poll in `api_worker.py` and the admission calls in the run controllers. The quota journal, recovery command, report writer and sale path keep their existing code. [Worker entry point](../../api_worker.py)

At `9490f68`, Ruff format checked 337 files, Ruff lint passed and mypy checked 331 source files without errors. The focused journal and HTTP run had 13 passes, including a masked preview over real Uvicorn HTTP. The default suite ran alone with `uv run --locked python -m pytest -q --basetemp <scratch> --junitxml <report>` and returned 1,599 passed and 74 skipped. Compared by ID with `1fbe140`, 34 tests were added and every existing outcome was preserved. Markdown lint and relative-link checks passed. Verification files `dedupe-full2.xml`, `dedupe-compare2.txt` and the mutation logs are under `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/db-query-ba3161c`.

## F362 · VERIFIED · Archive, restore and PostgreSQL guards

Migration 006 adds the immutable plan ledger, queued and terminal job results and a restricted archive. The worker verifies the planned deletions while preserving unselected or held rows. The archive, deletions and terminal success share one PostgreSQL transaction. The migration gives the worker INSERT access to the archive and the API role access to the two ledgers. It leaves operator-table grants unchanged. The owner restore function refuses if the source row has been recreated. [Migration 006](../../db_query/migrations/006-deduplication.sql) · [Restore and rollout](../guides/operator-api-guide.md#install-the-job-tables-and-restore-an-archived-row)

The opt-in run returned 128 passes, including 26 deduplication cases. It used the repository isolation helpers at `127.0.0.1:55432`, explicitly allow-listed database names and per-case scratch recovery roots. It returned the database and role inventory to the starting state. The two-pair case matched the final rows from the owner's unchanged SQL script on a separate disposable database with identical input. The suite also verified drift and refusals, concurrent confirmation and replay, both process-crash boundaries, reappearing overlaps, archive restore and undo. [PostgreSQL cases](../../tests/contract/test_deduplication_postgres.py)

The synthetic writer owned both operator tables and had DELETE rights. It could insert into the archive and could not select from it. The API role could read the legacy customer number column through the pre-existing grant, with no access to `UPDATED_TIME`, DELETE, or archive reads. Migration 006 adds no operator-table grant. A live writer with only INSERT or UPDATE may need DELETE on both operator tables. The live role and deployment remain unverified.

Five independent runs each selected 100 pairs with 10,000 rows per operator. From acquisition of both table locks through commit and connection close, the observed times were 46.76, 41.05, 50.41, 51.77 and 53.35 ms. The median was 50.41 ms. These are test-cluster timings, including connection close.

The opt-in JUnit and command log are `dedupe-opt-in.xml` and `dedupe-opt-in.log` in the same verification directory as the default suite. The opt-in command ran pytest with `-q -s --tb=short --basetemp <scratch> --junitxml <report>`, the isolated PostgreSQL fixture credentials, and the following contract files.

- `tests/contract/test_deduplication_postgres.py`
- `tests/contract/test_operator_customer_views_postgres.py`
- `tests/contract/test_api_app_store_postgres.py`
- `tests/contract/test_api_http.py`
- `tests/contract/test_db1_customer_queue_example.py`
- `tests/contract/test_quota_receipts_postgres.py`

## F363 · VERIFIED · Worker harness and blocking golden replay

`tests/harness/run.ps1 -Case <case> -Artifact <verification output>` passed for `api_db_inside`, `api_sequence`, `operator_01_first` and `operator_02_first`. `tests/harness/replay_external.ps1 -Mode golden -Output <verification output>` completed seven reference/candidate pairs and 56 business-file comparisons. Both operator tables, receipts, diagnostic signatures and raw comparisons matched. The recovery replay's second drain was identical, and the replay dropped its 14 disposable databases. The saved logs contain the terminal PASS and cleanup records. [Worker harness](../../tests/harness/run.ps1) · [External replay](../../tests/harness/replay_external.ps1)

After resuming on December 3, I verified the cluster identity and checked for subprocesses and disposable database sessions. None from the verification remained. The inventory contained the same five disposable-pattern databases identified before this work. Their ownership was unverified, so the checks left them in place. I stopped PostgreSQL with `pg_ctl -m fast -w stop` and confirmed that port 55432 no longer responded.

## F364 · VERIFIED · Supervisor isolates deduplication failures

This finding records the interim supervisor repair. F367 records the later change to lock admission and discovery retries.

The review follow-up moves ordinary claims ahead of deduplication on every dispatch loop. The shared admission lock has become a try-lock for claims and maintenance execution, with a two-second wait and `intake_busy` for API submissions. The worker maps errors to refusal codes around the complete deduplication attempt. A first read denied by the database means the feature is unavailable. The PostgreSQL version and job-write permissions are checked before taking journals or table locks. If the worker cannot persist a result, it logs only the exception type once and pauses deduplication until restart. The ordinary claim loop continues. Owners can cancel queued jobs without giving the HTTP role general job-update privileges. [Supervisor](../../api_worker.py) · [Failure cases](../../tests/contract/test_dedupe_supervisor.py)

## F365 · VERIFIED · Scoped cleanup and archive restore checks

The corrected migration retains a keyed fingerprint for each unselected pair and keeps customer numbers only for selected pairs in the plan payload. The worker purges expired unused plans and clears terminal execution payloads after at least 30 days. Job outcomes, idempotency summaries and the permanent archive survive cleanup. Restore compares the current table and archived column sets before insertion, and reports only the differing column names. Reload stale preview and pair IDs from the first page after API restart. The operator guide includes read-only checks for server version, ownership and writer rights. [Migration 006](../../db_query/migrations/006-deduplication.sql) · [Operator guide](../guides/operator-api-guide.md#deduplicate-across-operator-tables)

## F366 · PARTIAL · Review follow-up database gates

At `0a31b5a`, Ruff format, Ruff lint, mypy, Markdown lint and the relative-link audit passed. The focused run had 21 passes, including eight supervisor failure cases. The default suite ran alone and passed 1,607 tests with 89 skips. Compared with `068d97e` by test ID, it added 23 cases with 15 new opt-in skips, no vanished IDs and no changed existing outcomes. The JUnit and comparison files are `dedupe-review-full.xml` and `dedupe-review-compare.txt`.

Agent C independently reviewed `683609d` on PostgreSQL 18.4 and reported 54 passes and one failure. The failing test shortened `transaction_timeout` after its initial setting, so its intended timeout did not fire and that synthetic job succeeded. Separate probes with the first timeout shortened rolled back before deletion but returned `database_error` because the driver lost the original SQLSTATE. The review found no wrong deletion or partial change. The repair adds a deadline case after the deletes. On December 3 the owner settled the quota policy in DEC-050. Quota values remain visible and quota differences do not hold a pair.

## F367 · VERIFIED · Separate maintenance lock and reviewer regressions

The two-integer maintenance advisory key uses a different PostgreSQL key space from the existing one-key intake lock. Sales transactions take the maintenance lock shared before their existing lock order. Single submission retains its original settings and operator order. Run-all takes settings before intake only when inline numbers require intake. Batch intake takes its original intake lock. Ordinary claims take maintenance shared without waiting, then use their existing settings and journal probes. Deduplication takes its journals first, tries the exclusive maintenance lock and never waits on the intake lock. Claims that probe a held journal fail immediately. The dedicated plan ledger lock serializes plan requests and purge without using intake or settings locks. These rules leave no reverse dependency from maintenance to an old intake or settings lock. [Maintenance lock](../../src/database/app_store/maintenance_lock.py)

Jobs defer up to ten times on a busy maintenance lock or transient journal race. Job-row reads skip externally locked rows. Registry and operator-table lock waits are capped at 500 ms per lock. A discovery timeout retries after five seconds without holding up ordinary claiming. The deadline test sets the shorter timeout first, stalls after archive and delete, then checks a rollback and a truthful connection-loss or timeout result code.

Fingerprints and the rule version back the execution held-state guard, since any approved row change invalidates its signature. Request validation and the immutable API plan protect the approval bits and prescribed deletion side. The execution check also refuses altered plan data. The post-delete comparison protects unselected rows even if early baseline validation misses drift. The second expiry check guards the actual archive-and-delete boundary. The new tests check these guards, the table and job row locks, counts, folder changes, stale previews, confirmation conditions and retention.

At `967bb61`, Ruff format, Ruff lint, mypy, Markdown lint and relative links passed. The focused offline suite returned 23 passes. The isolated default suite returned 1,609 passes and 106 skips. Compared by ID with `683609d`, it added 19 cases with no changed or vanished existing outcomes. The default JUnit and comparison are `dedupe-lock-review-full.xml` and `dedupe-lock-review-compare.txt`.

In the earlier-lock probe on `683609d`, 3 of 40 claim polls reached the settings check while four submission threads completed 181 batches. In the revised probe on `ff5cb5f`, all 40 reached settings while four threads completed 194 batches. With a 50,000-entry batch holding the intake lock, the earlier poll returned in 33.08 ms and skipped settings. The revised poll reached settings and returned in 42.87 ms. The old intake returned `intake_busy` to the competing batch. The revised intake let it finish after the first batch released its lock. These are observed runs with synthetic fixtures and no claimable sales. The revised poll took 124.73 ms with an externally locked job row and 742.77 ms with an externally locked operator table.

The initial revised probe at `54c0c3c` also reached settings 40 times and found two fixture assertions that expected empty run-all responses. Commit `ff5cb5f` checks the existing refusal codes after verifying that the calls wait or proceed at the appropriate lock boundary. The baseline and initial revised logs are `lock-review-baseline.log` and `lock-review-targeted.log`.

At `ff5cb5f`, the six opt-in contract files listed under F362 returned 160 passes, including 58 deduplication cases. The deadline case interrupted the transaction after archive and delete, preserved both rows and recorded a refusal. Across five new 100-pair runs with 10,000 rows per operator, the median from acquisition of both table locks through commit and connection close was 50.31 ms. The opt-in report is `dedupe-lock-review-opt-in.xml` and its command output is `lock-review-opt-in.log`. Ruff format, Ruff lint and mypy also passed at `ff5cb5f`.

The worker harness passed `api_db_inside`, `api_sequence`, `operator_01_first` and `operator_02_first` at `ff5cb5f`. The command logs are named `lock-review-<case>.log`. The blocking replay at the same revision passed all seven pairs and 56 business-file comparisons, both operator tables and diagnostic signatures. All seven raw comparisons passed, the second recovery drain was identical, and the replay dropped its 14 disposable databases. See `lock-review-external-golden.log`.

The test processes used scratch `LOCALAPPDATA` and the verified loopback cluster. The first final inventory attempt failed to import the helper, then stopped the cluster. I restarted the test cluster briefly and reran the read-only inventory with the correct import path. The before and after lists contain the same five databases of unverified ownership. All five predated this turn and were left in place. The lists are in `lock-review-inventory-before.txt` and `lock-review-inventory-after.txt`. After `pg_ctl -m fast -w stop`, `pg_ctl status` exited 3 and `pg_isready` on `127.0.0.1:55432` exited 2. See `lock-review-cluster-stop.log`.
