# DB6 · Daily-input comparison and fallback rehearsal

The owner scheduled the DB2 operator comparison for November 28, 2026 WIB. DB6 preparation includes the manual-list comparison and the isolated restart, recovery, fallback and restore exercise. The daily-input switch requires the operator evidence and explicit cutover approval. [DB2 operator instructions](2026-11-27-db2-customer-selection-preview.md#compare-one-processing-day) · [Database phases](../plans/2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback)

## Compare the manual list

Before processing, use the [read-only preview command](2026-11-27-db2-customer-selection-preview.md#run-the-preview) for the same operator and area, adding `--compare-manual`. Paste the comma-separated customer numbers from the prepared manual list into the hidden prompt. The command holds the queue and manual list in memory and prints aggregates for the operator to share.

The comparison uses an eligible preview prefix equal to the number of manual entries, or the whole eligible queue if it is shorter. The summary includes duplicate entries, shared customers, counts unique to each list, reasons for manual-only entries and relative order among shared customers. An eligible customer beyond the compared prefix has a separate reason. This comparison length is for reviewing the queue. The daily run uses its own stop rules.

Use the standard preview locally to investigate differences. Review them against confirmed outcomes before approving an input switch. For DB2's opening and closing capture, use `--compare-day` separately on the same normal processing day.

## Synthetic rehearsal

The reference was `5bd9fcf`. The rehearsal used disposable PostgreSQL databases and the existing dummy shop, with snapshots isolated from operational configuration.

- **Matched input.** The harness ran the same routes with the manual order and with the order read from the DB2 query. Both lists had six inputs and produced five confirmed dummy sales and one skip. All eight business files were byte-identical. The saved operator rows, all receipt fields and the shop ledger matched.
- **Current restart behavior.** Restarting the existing app with an already completed dummy customer still present in its configured list submitted a second dummy sale. The two submissions had distinct delivery IDs and two committed receipts. This reproduced the restart concern in Database Q20.
- **Recovery before fallback.** A dummy sale was confirmed and its database write was interrupted before commit. The journal kept one pending item, and the preview still included that customer. Two fresh recovery CLI processes drained one committed receipt. The new preview offered only the untouched customer. Running the restored manual tail submitted only that customer. At the end, both customers had one quota increment each, there were two receipts, and the journal was empty.
- **Restore.** A backup of the fallback database restored to another disposable database. Both operator tables and every receipt field matched, and both copies produced the same empty eligible queue. Restart and recovery kept the original database name and journal fingerprint. The separate restore verified PostgreSQL state.
- **Operator terminal mode.** The SELECT-only fixture verified the prefix, exact and reordered matches, review reasons, duplicates, validation and aggregate-only output. It also replayed the existing DB1 queues and DB2 same-day comparison through the normal preview command.

The synthetic application run is recorded under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\database-db6-pilot-4742ecd4`. Run `rehearse-db6.py` with the isolated Phase 1 launcher configuration and its adjacent fixture scripts to repeat it on fresh disposable databases. `verify-db6-ledger.log` records the independently checked six-input, five-sale and one-skip counts. The interactive comparator fixture is `verify-db6-manual-comparison.py` in the sibling `database-db6-7b66a322` folder. Both suites use synthetic records.

The pre-edit and post-edit golden masters passed all seven case pairs and 56 business-file comparisons, including both operator tables, receipt columns, diagnostic signatures and the raw comparisons. The focused suite reproduced 41 passes and 9 baseline failures. The full suite reproduced 1,444 passes and 55 baseline failures. `db6-pytest-comparison.log` and the four JUnit reports identify the matching test IDs, outcomes and failure causes. Ruff format, Ruff check, mypy and Markdown lint passed.

## Proposed first switch and fallback

Start with the daily input source as a separate cutover decision. Preserve the current operational database and delivery identity during the first pilot so the quota journal and receipt lookup stay paired. A normalized-writer cutover has its own decision and state transfer.

For fallback, the owner authorizes the return to the configured list and the operator restores it at the verified next customer. Pause new runs, reconcile pending receipts, and review any uncertain shop result before resuming. Restore just the remaining manual list after the last confirmed outcome. A change in database name, endpoint or operator mapping changes the journal fingerprint. Reconcile the original journal before any such change. [Recovery CLI](../../src/database/quota_delivery/recover_quota.py) · [Journal setup](../../src/database/quota_delivery/report_syncer.py#L64)

## Open acceptance items

- Complete the November 28 DB2 comparison and review an actual manual list against the preview for the operator's planned area.
- Account for the existing-table preview's history limits. The three-month anomaly rule needs verified monthly outcomes, and outside selection uses confirmed monthly totals and the closure state.
- Confirm the scope of the first switch and obtain the owner's explicit daily-input approval.
