# DB3 · Customer-selection schema copy

DB3 copies the two operator tables into a separate PostgreSQL schema for rehearsal. Each customer number has one identity, each source record keeps its operator, and only an unambiguous customer receives an assignment on import. DB4 will use this copy to compare writers and recovery. [Apply SQL](../../db_query/migrations/003-customer-selection-copy.sql) · [Undo SQL](../../db_query/migrations/003-customer-selection-copy.undo.sql) · [Database plan](../plans/2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback)

## Relationships

```mermaid
erDiagram
    OPERATOR ||--o{ OPERATOR_CUSTOMER_STATE : records
    CUSTOMER ||--o{ OPERATOR_CUSTOMER_STATE : identifies
    OPERATOR_CUSTOMER_STATE ||--o| CUSTOMER_ASSIGNMENT : supports
    OPERATOR_CUSTOMER_STATE ||--o{ CUSTOMER_MONTH : summarizes
```

- The stable operator keys `1` and `2` map to the two existing table suffixes. The stored operator label stays on each source record.
- The existing bigint customer number is the shared key. The copy preserves its stored value. The legacy bigint format has no representation for a leading zero.
- The state primary key is `(operator_id, customer_number)`. A separate assignment has one row at most per customer and references the matching state row. The overlap view flags customers with records under both operators. These records retain their individual names, types, timestamps and quotas, with assignment pending the owner's review.
- The monthly summary is keyed by operator, customer and the first day of a WIB month. It keeps a maximum-quota flag and a nonnegative confirmed-sales count. The rehearsal starts it empty. Populating it requires confirmed event history and belongs with the DB4 writer.

## Mapping and reader compatibility

The copy reads all values by name. Its two comparison views return the 14 original names in the export's column order. The fresh-table layout uses a different column order and was exercised as the second source. [Fresh-table DDL](../../src/database/operator_quota_store/_operator_sql.py#L37)

- `NIK` becomes `customer_number`, a bigint with no default. It was the primary key in each source table and now keys the shared identity and the operator's state.
- `OPERATOR` becomes `operator_label`. The exported field is required with no default. Fresh tables and the copied schema use required text with an empty-string default.
- `NAMA_KONSUMER`, `JENIS_PENGGUNA`, `STATUS_CODE_DESCRIPTION` and `PROBLEM` become `customer_name`, `customer_type`, `status_description` and `problem`. All are required text with empty-string defaults.
- `KUOTA`, `MAX_KUOTA` and `STATUS_CODE` become `quota`, `max_quota` and `status_code`. All are required integers with zero defaults. `CONFLICT` becomes `conflict`, a required boolean defaulting to false.
- `LAST_TRANSACTION_TIME` and `PREVIOUS_TRANSACTION_TIME` become `last_transaction_at` and `previous_transaction_at`. Both are nullable timestamps without time zone and have no default.
- `UPDATED_TIME` and `CREATED_TIME` become `updated_at` and `created_at`. Both stay required timestamps without time zone. The copy preserves existing wall times and defaults future timestamps explicitly to Asia/Jakarta. Legacy table defaults derive the wall time from the PostgreSQL session.

The public tables serve DB2, the saved SQL notebook, startup and monthly reset, and quota report delivery. The delivery ledger is `public.taskbot_quota_receipts`. It has a UUID primary key `event_id` and required fields `operator_table` (text), `nik` (bigint), `event_time` (timestamp with time zone) and `status` (text). It stays in the public schema for the existing writer and recovery entry point. DB4 must compare its rows alongside the customer state. [DB2 preview](../../src/database/customer_selection_preview.py#L86) · [Startup and receipt DDL](../../src/database/operator_quota_store/operator_table_setup.py#L118) · [Writer and replay guard](../../src/database/operator_quota_store/operator_store.py#L324) · [Recovery CLI](../../src/database/quota_delivery/recover_quota.py)

## Rehearsal and rollback

Both files enforce the local `taskbot_phase1` cluster on `127.0.0.1:55432` and the disposable `taskbot_quota_test_db3_*` database name. Back up the synthetic source and restore it into a separate empty database before applying the copy. The example uses PostgreSQL client tools on `PATH` and the local test account's passfile.

```powershell
$source = 'taskbot_quota_test_db3_source'
$restored = 'taskbot_quota_test_db3_restored'
$argsForPg = @('--host=127.0.0.1', '--port=55432', '--username=postgres', '--no-password')
foreach ($database in $source, $restored) {
    $identity = psql @argsForPg --dbname $database -XAt -c "SELECT current_setting('cluster_name'), current_database(), host(inet_server_addr()), inet_server_port()"
    if ($LASTEXITCODE -ne 0 -or $identity -ne "taskbot_phase1|$database|127.0.0.1|55432") {
        throw "Unexpected fixture database: $database"
    }
}
pg_dump @argsForPg --dbname $source --format=custom --file db3-fixture.dump
if ($LASTEXITCODE -ne 0) { throw 'Fixture backup failed' }
Measure-Command {
    pg_restore @argsForPg --dbname $restored --exit-on-error db3-fixture.dump
    if ($LASTEXITCODE -ne 0) { throw 'Fixture restore failed' }
}
psql @argsForPg --dbname $restored -X -v ON_ERROR_STOP=1 -f db_query/migrations/003-customer-selection-copy.sql
```

Run comparisons between apply and undo. Compare the two directions of `EXCEPT ALL` by column name for each operator, then compare the two unions with `UNION ALL` to verify duplicate counts. Save schema-only exports before apply and after undo with the same `pg_dump --restrict-key` so the files can be compared byte for byte. The undo transaction drops the copy's named objects and requires an empty schema before removing it. An unrelated object blocks the undo and rolls the whole operation back.

```powershell
psql @argsForPg --dbname $restored -X -v ON_ERROR_STOP=1 -f db_query/migrations/003-customer-selection-copy.undo.sql
```

## Evidence

The reference is DB2 at `dae6aa3`. The only executable additions to the DB3 snapshot are the two SQL files. The fixture launcher and the golden-master and pytest logs are in `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\database-db3-6f39d2cd`. The launcher verified the test server's cluster name, data directory, IPv4 address, port, database name and PostgreSQL major version before each command. All fixture rows were synthetic.

- Before applying the SQL, a 6,143-byte full backup took 0.230 s and the restore took 0.172 s. The source and restored schemas matched byte for byte. Both operator tables and all three receipt rows also matched. See `db3-prepare.log`.
- Each operator retained four rows. The two directions of `EXCEPT ALL` returned zero differences for each operator and for the combined multiset. One exact duplicate across operators retained its multiplicity. Six customer identities produced four assignments and two overlaps for review. The fixtures covered conflicting operator records, an empty name, NULL sale timestamps, a stale status event and microsecond timestamps. See `db3-verify.log`.
- The copy preserved every source row and all three delivery receipts. The rehearsal checked the unique assignment, its matching-state foreign key, the WIB timestamp defaults in a UTC session, and monthly date/count checks.
- A second apply was rejected atomically. An unrelated object blocked undo and the copy still matched. After removing the fixture object and undoing the copy, the 3,487-byte schema export and all original rows and receipts matched the pre-migration state exactly. Both scripts rejected a disposable database name outside the DB3 prefix.
- Both the pre-edit golden master and the DB3 snapshot replay passed seven case pairs, 56 business-file comparisons, both operator tables and diagnostic signatures. Receipt columns matched in each case. Recovery moved quota, receipts and pending from `[2, 0, 1]` to `[3, 1, 0]`. A second drain produced the same result. The raw comparisons and the command output are in `goldens.log`, `compare-receipts.log` and `verify-raw.log`.
- Ruff format, Ruff check, mypy and Markdown lint passed. Before and after DB3, the focused selection produced 32 passes and 9 failures, and the full suite produced 1,444 passes and 55 failures. The comparison found zero changed test IDs, outcomes or failure causes. `db3-pytest-comparison.log` and the four JUnit reports record the existing failures. The message comparison accounts for temporary paths, process addresses and the order of one assertion's set members.

## Open acceptance items

DB2's operator-only before-and-after comparison and the live schema comparison remain open. DB4 covers writer parity and recovery on the copied schema, including concurrent writes and durable monthly history. Overlap resolution and daily cutover have separate owner decisions.
