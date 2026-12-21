# DB4 · Writer and recovery rehearsal

DB4 runs the legacy writer and the normalized writer from identical synthetic data in separate PostgreSQL databases. The normalized manager is selected by the rehearsal harness. Switching daily input or the operational writer requires DB6 approval. [DB4 manager](../../src/database/operator_quota_store/normalized_operator_store.py) · [DB3 copy](2026-11-27-db3-customer-selection-schema-copy.md) · [Database plan](../plans/2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback)

## Startup, writes and replay

- DB3 SQL provisions the normalized schema and the operator projections. The normalized manager verifies the dedicated loopback PostgreSQL cluster, disposable database name, and permanent state table before it writes. It uses the existing startup quota reset through the operator projections.
- Both managers use the same quota, historical maximum, status and sale-time rules. The normalized writer maps those rules to the operator and customer composite key. It locks the shared customer identity while checking or creating the assignment.
- The report syncer owns the connection lifecycle and initiates each delivery. The manager owns the PostgreSQL transaction. For a journaled delivery the receipt, operator state, assignment, and monthly summary commit together with synchronous commit enabled. The journal records completion after PostgreSQL acknowledges that transaction. A replay matches the existing receipt before applying any effects. [Transaction and receipt contract](../../src/database/operator_quota_store/operator_store.py#L203) · [Journal delivery path](../../src/database/quota_delivery/report_syncer.py#L162)
- The monthly summary counts a confirmed sale and records maximum-quota hits once per new receipt. The receipt's instant determines its Asia/Jakarta calendar month, including late arrivals. The legacy report-import path preserves its existing state rules. The tested monthly summary starts with DB4 deliveries.
- The normalized writer applies exclusive ownership. It rejects a delivery to a different owner's customer and leaves existing overlaps for review. A first-delivery race between operators produces one owner, state row and receipt. This is an intentional difference from the separate legacy tables.

## Verification

The reference was `8606b82`. The DB4 code snapshot adds the normalized manager, shares the upsert rules, and adds a storage hook after a new receipt. It also includes DB2 comparison commit `1bfae02`. The two harnesses use dotenv-free snapshots and the verified local `taskbot_phase1` cluster on `127.0.0.1:55432`.

- `verify-db4-writer.py` restored the same DB3 fixture dump twice, applied DB3 SQL to the candidate, and compared all 14 reconstructed columns, receipt rows and DB2 output for both operators in both areas. The result matched through concurrent deliveries for both operators, successes, a maximum-quota skip, a stock skip, separate sales at the same timestamp, and a late WIB-month sale. The normalized monthly rows matched the expected counts and flags.
- A fail-before-commit probe observed quota 3 inside the writer and quota 2 from an independent connection. Rollback restored the starting rows and receipts and left the monthly summary untouched. A fresh manager delivered the pending result once. Two replays left the post-delivery rows and summary identical. A conflicting receipt ID and a caller-owned connection to the wrong fixture were rejected. A race on one previously unseen customer committed exactly one assignment.
- The normalized-writer dummy-shop replay passed seven matched case pairs. All 56 business files were verified byte for byte. Both operator projections, every delivery receipt field, the shop ledger and intermediate fault observations matched. The daily startup diagnostics follow the selected manager's setup path. See `writer-parity.log` and `writer-raw-files.log`.
- The real recovery CLI ran in fresh processes for both writers after the dummy-shop write-failure case. Each went from quota 2, zero receipts and one pending item to quota 3, one receipt and zero pending items. A second drain gave the same state. The result included one confirmed sale in the normalized monthly summary.
- The approved normal-path golden master passed all seven case pairs and 56 business-file comparisons on the DB4 snapshot. Both operator tables, receipt columns, diagnostic signatures and the raw comparisons matched.
- Focused pytest produced 41 passes and 9 baseline failures before and after. Full pytest produced 1,444 passes and the same 55 failures. Comparison by test ID, outcome and cause found no changes. Ruff format, Ruff check and mypy passed.

The direct rehearsal, normal-path golden master and pytest reports are in `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\database-db4-30d28974`. Run `verify-db4-writer.py <verification-folder> <PostgreSQL-bin-folder>` with the isolated test launcher configuration to repeat the restored-backup exercise. The normalized dummy-shop replay and CLI drains are in the sibling `database-db4-candidate-58c702fd` folder. The scripts there are `writer-parity.py` and `recovery-parity.py`. Both use the same cases and timing as the existing harness.

## Rollback

Retire the candidate fixture as a unit. Start a new rehearsal from the original DB3 backup so its customer state and delivery receipts begin together.

## Open items

The DB2 comparison mode is ready for the next normal processing day. Its operational before-and-after result remains open. DB5 covers index measurement. DB6 requires a separate decision about daily rollout and any ownership resolutions.
