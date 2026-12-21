# Read-only recovery review

DEC-045 puts recovery actions in the worker. DEC-046 keeps the list masked and permits a per-event customer number reveal. This step adds three GET endpoints and leaves the GUI and actions for later. [Owner decisions](../plans/2026-11-23-decisions.md) · [Operator guide](../guides/operator-api-guide.md#review-an-interrupted-quota-event)

## F400 · VERIFIED · Journal inventory distinguishes observed state from unknown

The API uses the same destination key as quota delivery: the database host, port and name, registered operator table, and registered operator ID. It checks the Windows owner SID against the API process token. The API and worker launched by `taskbot_serve.py` share that account. A missing directory, owner mismatch, unreadable journal, busy SQLite reader and a readable empty journal have separate states. A root with incomplete evidence returns `has_outstanding: null` unless a visible event or other readable journal establishes that outstanding work exists.

The API opens existing rollback journals with SQLite `mode=ro` and timeout zero. It reads committed rows without opening the operator's writer lease. It rejects an unexpected WAL database because opening it can touch SQLite shared-memory files. Other journal folders are counted without exposing their hashes or attributing them to an operator. An old CLI ID that differs from the registry ID stays in this count. The counts and event state are snapshots and can change after a read. [Reader](../../src/database/quota_delivery/recovery_reader.py) · [Windows owner lookup](https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-getnamedsecurityinfow)

## F401 · VERIFIED · Detail reports each piece of local evidence

The event detail includes the timezone-aware attempt window, a safe run reference, its status when a unique registry record or matching local run metadata is available, and API-running status for the operator. A report row needs a unique match on the full customer number, operator, run and attempt time. A masked or ambiguous row is unavailable. The preview login can enrich events with the customer name and type and return the current quota, status, updated time and last sale time. The preview uses bound numbers, a quoted table identifier, a read-only transaction, and timeouts. If the preview is unavailable, the journal remains readable.

The receipt window is inclusive from the recorded start through the server time at review, with seconds precision. Under DEC-049, the detail tells the operator to leave events without a valid start open, review them with the owner and never clear them as no-sale. The delivery receipt is marked `checked_when_worker_acts`. The API uses its existing registry and preview privileges. The response directs the person to check the operator's Rekap Penjualan, which remains separate from the local evidence. [Controller](../../src/controllers/recovery_review.py)

## F402 · VERIFIED · Full customer number is confined to a single-event reveal

List and detail return the final four digits. The authenticated per-event reveal returns the full customer number even when masking is on and sends `Cache-Control: no-store`. A process-wide limit allows ten reveal requests per minute for the API's bearer token. The access logger omits recovery request URLs. A successful reveal adds a count-only log line. Interrupted `needs_review` runs are grouped separately with their reason and API link. [API contract](../api/openapi.json)

## F403 · VERIFIED · Read-only filesystem checks and access times

The synthetic before-and-after comparisons cover names, sizes, creation times, last-write times, metadata change times and SHA-256 digests. Windows also updates last-access times on journal files and parent folders during a read. The coordinator accepted that filesystem effect as the only timestamp excluded from the comparison (`st_atime_ns`). A normal scan creates no SQLite sidecars. An existing rollback journal and the WAL and shared-memory files of an unexpected WAL database retain their names, metadata and contents during the read. The live writer can stage a terminal row while the reader processes its committed snapshot.

## F404 · VERIFIED · Contract and regression checks

At `8502b71`, Ruff formatting and lint, mypy, 55 focused checks and the serial default suite passed. Baseline `4960138` had 1,586 passes and 43 skips. The candidate had 1,600 passes and the same 43 skips. The test-ID comparison found 14 added cases, zero missing cases, and zero changes to existing outcomes. The new tests use synthetic journals and an isolated Windows profile. They cover the Win32 owner check for the current test profile, a simulated mismatched owner, contention, a writer holding its lease mid-transaction, a stage during snapshot processing, temporary-path isolation, report ambiguity, authentication, masking and no-store. The PostgreSQL preview contract uses a guarded connection double and checks the bound values, preview identity, readonly session and timeouts. This dispatch did not use the shared PostgreSQL cluster.

The regenerated OpenAPI document adds the three recovery paths and their schemas. All existing path objects and component schemas compared equal with the baseline. Swagger uses the synthetic event-ID placeholder.

```powershell
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked python -m pytest --basetemp <pytest-temp> --junitxml <candidate-xml> -q
uv run --locked python scripts/compare_junit.py <baseline-xml> <candidate-xml>
```

In isolated copies of the candidate, replacing `event.customer_number[-4:]` with `event.customer_number` in `_summary` failed `test_inventory_all_event_states_and_other_cli_id_without_writes`. Replacing `True if outstanding else False if complete else None` with `True if outstanding else False` in `list_events` failed four incomplete-state cases in `test_inventory_distinguishes_empty_from_incomplete_reads`. Both mutations were restored. JUnit and mutation output are in `%TEMP%\taskbot-recovery-review-api`.

### Read-only and unknown-state review tests

The hot-journal fixture launches a child on a synthetic database with a one-page cache. The child spills uncommitted pages and exits before commit. The API read must report unreadable and preserve the database and rollback journal. A subsequent normal writer open rolls back the spill. The mid-transaction test checks that the API reader uses SQLite's read-only URI with zero wait, sees only committed data, and preserves both database and sidecar files while the writer holds its lease.

Ruff, mypy and 63 focused checks passed. The serial default suite passed 1,608 tests with 43 skips. The comparison uses the retained `8502b71` suite, which has the same test and runtime source as the reviewed `3b2c69c` revision. Pytest IDs show eight added cases and no changes to existing outcomes. The comparison exited 1 for the added IDs. The JUnit comparison and individual mutation logs are under `%TEMP%\taskbot-recovery-review-mutation-gaps`.

The mutation check substitutes one expression at a time in a scratch copy, runs `python -m pytest tests/contract/test_recovery_review.py -q -k <test>`, and restores the expression before the next run. The changes reproduce the review's nine surviving mutations.

- **R1.** In the reader, replace the read-only URI with `sqlite3.connect(path, timeout=0)`. Run `test_recovery_read_does_not_roll_back_a_hot_journal` and `test_reader_ignores_uncommitted_row_while_writer_holds_lease`.
- **U2.** Return `empty` for a SQLite error other than busy or locked. Run `test_recovery_inventory_preserves_uncertain_operator_states` with `missing-schema`.
- **U3.** Return `empty` when a listed folder disappears before its metadata can be read. Run the uncertain-operator-states test with `missing-folder-after-listing`.
- **U5.** Skip a malformed row without marking the journal unreadable. Run `test_recovery_inventory_marks_a_journal_with_a_malformed_row_incomplete`.
- **U6.** Return `empty` when a listed folder lacks `pending.sqlite3`. Run the uncertain-operator-states test with `missing-pending-file`.
- **U7.** Remove the unreadable-other-journal check from completeness. Run `test_unreadable_other_journal_alone_makes_inventory_incomplete`.
- **U8.** Compute outstanding work using registered operators alone. Run `test_outstanding_other_journal_alone_counts_and_prevents_a_not_found`.
- **U9.** Remove the other-journal count from the event lookup's unavailable check. Run the same other-journal test and check the detail response.
- **U13.** Bypass the owner check on the journal file alone. Run the uncertain-operator-states test with `wrong-file-owner`.

All nine mutations failed their targeted checks. R1 missed the required read-only connection arguments during the live transaction and returned `(empty, files changed)` for the hot journal. U2, U3 and U6 reported empty for unreadable journals. U5 reported outstanding for a partly unreadable journal. U7 changed unknown outstanding work to false. U8 hid outstanding work in the other-journal group. U9 returned 404 instead of 503. U13 exposed events from a file with a simulated ownership mismatch. Both scratch source files matched the originals after the run.
