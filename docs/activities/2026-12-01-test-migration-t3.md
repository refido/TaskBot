# Test migration T3 HTTP contract verification

Source base `4101e6a` on `refido/tests-t3`. T3 added seven cases to the existing loopback HTTP contract module. [Migration plan](../plans/2026-11-29-plan-playwright-test-migration.md#phases-with-proof-and-rollback) · [HTTP contract tests](../../tests/contract/test_api_http.py)

## Reproduce the checks

Use the T0/T1 snapshot runner with its project path set to this isolated worktree. Check that `.env`, `.env.local` and `.env.backup.prod` are absent from the worktree root and its ancestors. The runner sets `PYTHON_DOTENV_DISABLED=1` and verifies the Phase 1 PostgreSQL cluster on `127.0.0.1:55432` and the disposable database allow-list before pytest. Each run gets a fresh test database and temp directory. The cluster was accepting connections at resume and was left running for shared verification. [Runner and baseline procedure](2026-12-01-test-migration-t0-t1.md#reproduce-the-suite)

The saved teardown and intake JUnit reports are in `tests-t3-4101e6a`, and the resumed concurrency reports are in `tests-t3-37ee41d`, under the same local verification root. The baseline is the final T0/T1 `review-full-junit.xml` with 1,539 passing IDs. To replay, use the runner for the batch revision and substitute a fresh label for each run.

```powershell
$env:PYTHON_DOTENV_DISABLED = '1'
$v = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification"
$r = "$v/tests-t3-37ee41d"
$baseline = "$v/tests-t0t1-0cbe93a/review-full-junit.xml"
uv sync --locked
& "$r/suite.ps1" -Stage current -Label replay-focus -TestPaths @('-p','no:html','tests/contract/test_api_http.py')
& "$r/suite.ps1" -Stage current -Label replay-full -TestPaths @('-p','no:html')
uv run --locked python scripts/compare_junit.py $baseline "$r/replay-full-junit.xml"
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm exec --offline -- markdownlint-cli2 docs/plans/2026-11-29-plan-playwright-test-migration.md docs/activities/2026-12-01-test-migration-t3.md
git diff --check
git diff --stat forge -- . ':!tests' ':!docs'
```

## Batch results

All full runs passed with pytest exit 0. The comparator returned exit 1 for each full run because the listed passing IDs were added. Each comparison had zero new failures, errors, vanished IDs, skips, status changes or failure-message changes. The IDs below share the pytest path `tests/contract/test_api_http.py`.

### Teardown · `dfa6f61`

**VERIFIED.** `teardown-final-focus` passed 14 cases and `teardown-full` passed 1,540. The new ID was `test_loopback_fixture_releases_client_thread_and_port`.

The existing loopback fixtures use `_Server` for listener ownership, bounded startup and thread join, and `_client` for disposal of each request context. The regression case checks disposal after an injected exception, confirms the first thread exited, serves OpenAPI on the same port with a replacement, and confirms the replacement thread exited.

### Intake limits · `37ee41d`

**VERIFIED.** `intake-final-focus` passed 17 cases and `intake-full` passed 1,543. Three IDs were added in this batch.

- `test_batch_accepts_configured_maximum_entries` checks acceptance at the configured 50,000 entries, count and last-item readback, and a 422 `too_many_entries` error for one extra entry.
- `test_batch_customer_numbers_field_length_boundary` checks acceptance at 900,000 characters with a multibyte character, and a 422 validation envelope with `string_too_long` for one extra character.
- `test_batch_body_at_one_mebibyte_and_one_byte_over` keeps the field fixed and uses JSON whitespace to test acceptance at exactly 1 MiB and a 413 `too_large` error one byte over.

Each rejection leaves the batch list empty. The first field-length draft omitted the API's `position: null` entry from its expected envelope. The passing case checks the full item shape.

### Concurrent idempotency · `6e7eb69`

**VERIFIED.** `concurrency-final-focus` passed 20 cases and `concurrency-final-full` passed 1,546. Three IDs were added in this batch.

- `test_concurrent_idempotent_posts_create_one_resource[batch]` posts batch creation.
- `test_concurrent_idempotent_posts_create_one_resource[operator-run]` posts to the operator-scoped run queue with a seeded batch.
- `test_concurrent_idempotent_posts_create_one_resource[run-all]` posts to the global run queue with inline intake and verifies that it also created one batch.

Each uses two Playwright request contexts, one per worker thread, with a barrier immediately before the identical POSTs. The assertions require one creation, a matching 200 replay or a 409 with a structured error from the other request, a list containing exactly the created resource and an exact 200 replay afterward. The tests exercise synthetic loopback requests and create no browser page fixtures.

## Quality and open items

Ruff format and lint and the configured mypy check passed for all three batches. The resumed verification also ran the quality checks against archives of the first two commits. Ruff format checked 299 files and mypy checked 296. Markdown lint and whitespace checks passed. The product-path diff against `forge` was empty. No new test module was introduced, and the strict list stayed fixed. The external golden master was outside this test-only gate because the product paths are unchanged. It remains blocking when applicable.

**Proposed retirements.** None. The seven cases supplement the existing HTTP and direct-controller cases. No existing ID was removed.

The existing CDN-based Swagger smoke remains in place under Q5. Offline Swagger assets and A6 routes remain outside this batch. Phase acceptance is pending with the coordinator.

## Independent review follow-up

Agent C approved `6075fba` with two findings addressed before merge.

- **F2 · Concurrent replays.** All three routes require exactly one creation (`201` for a batch or `202` for a run) and one `200` with the same complete response body. The HTTP list and subsequent replay checks still verify that exactly one resource was created.
- **F3 · Fixture teardown.** Uvicorn uses `SO_REUSEADDR`, so a second bind can succeed on Windows while a listener is still active. The regression case now checks that the original listener descriptor is closed, an independent TCP connection to the former port is refused, the Uvicorn thread has exited, and the fixture leaves no additional threads. It still checks request context disposal after an injected exception.

**Mutation check.** In an export of `6075fba` with the revised test overlaid, changing the operator lookup in `src/controllers/runs.py::create_run` from `for_update=True` to `for_update=False` made the `[operator-run]` case reject `202` plus `409 batch_in_use` in two of three natural schedules. The remaining run returned a valid replay. The scratch-only `lock_overlap_probe` plugin synchronized both requests after their missing-key lookups. All three forced overlaps failed on `202` plus `409 batch_in_use`. With the original controller restored, all three concurrency cases passed in each of three runs. The worktree's controller remained untouched.

The scratch export, its runner and JUnit files are in `%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/tests-t3-6075fba`. Use the runner and selector below with fresh labels. For the forced-overlap variant, remove the lock in the export and add `'-p','lock_overlap_probe'` to the selection. Restore the file before the normal variant and omit the plugin.

```powershell
$r = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification/tests-t3-6075fba"
$case = 'tests/contract/test_api_http.py::test_concurrent_idempotent_posts_create_one_resource'
& "$r/scratch-suite.ps1" -Stage current -Label replay-overlap -TestPaths @('-p','no:html','-p','lock_overlap_probe',"$case[operator-run]")
& "$r/scratch-suite.ps1" -Stage current -Label replay-restored -TestPaths @('-p','no:html',$case)
```

**VERIFIED.** `review-focus` passed all 20 HTTP cases and `review-full` passed all 1,546 cases. Against the final T0/T1 JUnit, the same seven passing additions were the only differences. No failures, skipped cases or vanished IDs were reported. Ruff, mypy, Markdown lint and whitespace checks passed. The product diff was empty, and the shared test cluster was left running.
