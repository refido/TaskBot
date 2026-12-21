# Plan · Customer status from the shop answer to the queue

**Status: built on 2026-12-16.** The owner approved Status Q1 to Q4 as suggested (DEC-090), and
P1 to P5 are built as described in the [activity note](../activities/2026-12-16-status-rules.md).
The owner asked on 2026-12-16 which statuses keep a customer out of the queue, which mappings
are ambiguous, and for a plan to tidy them, and set two target rules (DEC-089, below). The
chain, inventory and ambiguities below describe `forge` at `bc3d723`, before the change; the
Target column is what is built now.

## The chain

A customer's result passes four places. Each place has its own list.

1. **Run report.** The customer loop records an item status such as `completed`,
   `failed_puzzle_solve`, `error` or `skipped_<type>`. `skipped_<type>` comes from
   `TransactionReportCoordinator.skip` in
   [`transaction_report_coordinator.py`](../../src/reporting/transaction_report_coordinator.py),
   called by [`transaction_report_skips.py`](../../src/reporting/transaction_report_skips.py)
   and [`precheck_modal_handlers.py`](../../src/business_workflow/customer_transaction/precheck_modal_handlers.py).
   The skip types are defined in
   [`classification.py`](../../src/reporting/run_summaries/classification.py), some as
   literals at the call site.
2. **Operator table.** The report sync lowercases the status (`_normalize_status`) and maps it
   with `_map_report_status` in
   [`report_payload_records.py`](../../src/database/operator_quota_store/report_payload_records.py),
   in this order:
   1. an exact entry of `_STATUS_MAPPINGS`;
   2. any other status that starts with `skipped_` becomes `400 Transaction skipped`;
   3. any other status that contains `error` becomes `500 Transaction error`;
   4. anything else becomes `520 Unknown transaction status`.

   The upsert in [`_operator_sql.py`](../../src/database/operator_quota_store/_operator_sql.py)
   then writes the row, with one guard: `WHERE EXCLUDED.status_code <> 500` (API Q18,
   DEC-086). Every result that maps to code 500 leaves an existing row unchanged, including
   the substring fallback of step 3. For a customer without a row, it inserts the 500 row.
3. **Database queue.** [`db2-customer-selection-preview.sql`](../../db_query/queries/db2-customer-selection-preview.sql)
   reads only the stored description and its time. An `IN` list blocks a customer for good.
   Three statuses wait for a time. Every other result waits until the next day
   (`Outcome already recorded today`).
4. **Settlement re-queue.** After a sale is settled as not sold, `REQUEUE_BLOCKED_STATUSES` in
   [`batch_store.py`](../../src/database/app_store/batch_store.py) decides whether the customer
   returns to the batch (DEC-082, DEC-083).

Two more places touch the same statuses. `TransactionProcessor` treats
`skipped_nik_parsing_failed` and `skipped_registration_request_limited` as not definitive for
its recovery path. Batch intake, and the step that takes a batch run's next items
(`batch_store.take_items_for_run`), skip a customer who already has an operator-table row.
An item that was attempted before is skipped there only after a sale since intake.

## Inventory

"Never" means the queue's `IN` list blocks the customer until the row changes. Counts of real
rows are unknown; agents do not read the real database.

| Item status (report) | Stored code and description | Queue today | Re-queue after not sold today | Target |
| --- | --- | --- | --- | --- |
| `completed` | 200 `Transaction successful` | Waits until the next day; quota rules apply | Not applicable | Same |
| `success`, `successful` | 200 `Transaction successful` (aliases; no current producer writes them) | As `completed` | Not applicable | Same |
| `skipped_max_kuota` | 409 `Max kuota reached` | Waits until next month | Allowed | Same |
| `skipped_out_of_stock` | 409 `Sellable stock unavailable` | Waits until the next day | Allowed | Same |
| `skipped_registration_request_limited` | 429 `Consumer registration request limit reached` | Waits until the next day | Allowed | Same |
| `skipped_not_registered` | 404 `Consumer not registered` | Never | Blocked | Same |
| `skipped_fraud` | 409 `NIK blocked due to suspected fraud` | Never | Blocked | Same |
| `skipped_cannot_transact` | 409 `Unable to perform transaction` | Never | Blocked | Same (DEC-083) |
| `skipped_need updated customer data` | 422 `Consumer data needs update` | Never | Blocked | Same |
| `skipped_nik is not yet 17 years old` | 422 `Consumer is under 17` | Never | Blocked | Same |
| `skipped_The registered customer's NIK is invalid` | 422 `Registered consumer NIK is invalid` | Never | Blocked | Same |
| `skipped_Customers Cannot Transact at This Base` | 409 `Consumer cannot transact at this base` | Never | Blocked | Same |
| `skipped_<the shop's unusual-transaction sentence>` | 409 `Unusual transaction at another base` | **Waits until the next day** | **Allowed** | **Never, and blocked (DEC-089)** |
| `skipped_nik_parsing_failed` | 422 `NIK parsing failed` | **Waits until the next day** | Allowed | **Held for the owner's check, released only by `nik_parsing_release` (DEC-089, DEC-090)** |
| `skipped_nik_mismatch` | 400 `Transaction skipped` (no own entry) | Never | Blocked | 400 `Consumer NIK mismatch`, never (DEC-090) |
| Any other `skipped_*`, also one that contains `error` | 400 `Transaction skipped` (step 2 comes before step 3) | Never | Blocked | 400 `Unknown skip, needs owner check`, held for the owner (DEC-090) |
| `error` | 500 `Transaction error` | See [code 500](#code-500-results) | Not applicable | Same |
| Other status containing `error`, not `skipped_*` | 500 `Transaction error` (substring fallback) | See [code 500](#code-500-results) | Not applicable | Same, counted as `error_text` (DEC-090) |
| `failed_puzzle_solve` | 422 `Puzzle solving failed` | Waits until the next day | Allowed | Same |
| Anything else | 520 `Unknown transaction status`. Replaces an existing row, because only code 500 is guarded | Waits until the next day | Allowed | Same, counted as `unknown_status` (DEC-090) |
| `sale_unconfirmed` | Not written. Held in the quota journal or a Rekap hold | Never retried automatically | Settlement decides | Same |

The producer writes some skip types in mixed case. They match only because the sync
lowercases them first.

### Code 500 results

- **Customer without a row:** a new row `500 Transaction error` is written. Its update time is
  today, so the queue offers the customer again the next day.
- **Customer with a row:** the row stays exactly as it was, with its old status and time. If
  that row is eligible, for example an old `Sellable stock unavailable`, the customer can be
  offered again the same day (API Q28, DEC-087). If it is ineligible, for example blocked or
  waiting for next month, it stays ineligible.

## Ambiguities

- **A1 · One label for unknown skip types.** `nik_mismatch`, and any skip type the producer
  records without its own entry, become `Transaction skipped`, which the queue blocks for
  good. A shop that rewords a dialog does not by itself create a new status. It does so only
  if the producer then records a different skip type, for example after a code change.
- **A2 · Long keys kept in two places.** The unusual-transaction entry is the full shop
  sentence, copied from the producer's constant in `classification.py` and lowercased. If one
  copy changes without the other, the status falls to A1.
- **A3 · Fallbacks by substring and default.** A status that contains `error`, and is not
  `skipped_*`, becomes `Transaction error`: it is written only for a customer without a row.
  Anything else becomes `Unknown transaction status` and replaces an existing row, because
  the guard covers only code 500.
- **A4 · Similar labels, different rules.** `Unable to perform transaction`,
  `Consumer cannot transact at this base` and `Unusual transaction at another base` read alike
  but are treated differently today.
- **A5 · Lists kept by hand.** The queue's `IN` list and `REQUEUE_BLOCKED_STATUSES` hold the
  same eight descriptions today, maintained separately. Neither holds
  `Unusual transaction at another base`.
- **A6 · A validation failure stored as a customer status.** `NIK parsing failed` is written
  when `parse_nik` raises `NIKValidationError` ([`nik_parser.py`](../../src/shared/nik_parser.py)).
  That happens for a number that is not 16 digits, a province, regency or district code
  missing from `nik_region_mapping`, an invalid birth-day code, an invalid birth date, or a mapping file
  that cannot be loaded. None of them is a shop answer. Today the customer is tried again every
  day and, unless the cause changed, fails the same way.

## Approved target rules (DEC-089)

- **T1 · Unusual transaction at another base:** never queued again, also after a not-sold
  settlement. Add the description to the queue's `IN` list and to
  `REQUEUE_BLOCKED_STATUSES`.
- **T2 · Customer number parsing failed:** these customers need the owner's manual review. Status Q1 decided
  the queue treatment: P3 below (DEC-090).

## Proposed changes

- **P1 · One table for every status.** A Python table lists each item status with its code,
  description and queue rule (`never`, `next_day`, `next_month`, `owner_review`). The mapping,
  the queue list and the re-queue list are checked against it by tests. No behavior change.
- **P2 · Build T1** on top of P1.
- **P3 · T2, accepted with Status Q1 (DEC-090).** Hold the customer until an explicit
  release. While held:
  - the queue does not offer them and shows a review reason such as
    `NIK parsing failed needs owner check`;
  - the settlement re-queue does not return them to a batch;
  - batch intake already skips them, because they have a row.

  Fixing `nik_region_mapping` alone would release nobody: the stored status stays
  `NIK parsing failed`. Suggested release: an owner-reviewed step that parses the number again
  with a freshly loaded mapping, and releases the customer for the queue only if it passes.
  `load_region_mapping` is cached with `lru_cache`, so a running process keeps the mapping it
  loaded first; the check must load the corrected file. Built as
  `src/database/operator_quota_store/nik_parsing_release.py`: a dry run by default, then
  `--apply <token>`, which changes only the description to
  `NIK parsing failed, released after owner check`. No new table or column.
- **P4 · Give `nik_mismatch` its own description** (Status Q2, DEC-090): `Consumer NIK mismatch`. The old
  `Transaction skipped` stays in both lists, so stored rows stay blocked.
- **P5 · Unknown skip types go to owner review** instead of a permanent block (Status Q3,
  DEC-090): `Unknown skip, needs owner check`. Status Q4 adds the end-of-run counts (console line and `status_fallbacks.json`).

## Migration safety

- **No schema change is planned.** Descriptions are text. P1, P2, P4 and P5 change Python and
  the queue SQL only. The release of P3 stores only a new description in the existing column.
- **Stored rows keep their old description.** A new rule must match the strings already in
  the tables. Never rename a description without keeping the old one in both lists. T1 and
  T2 then apply at once to rows already stored, which is intended.
- **Before and after.** The owner runs one read-only count per description on each operator
  table and shares only the totals. The SQL goes in the change's guide section.
- **Backup and rollback.** A database backup before the first run on the new rules.
  Rollback reverts the commit. No data is rewritten.
- **Golden master.** No golden-master harness case produces the unusual-transaction or
  parsing statuses (search of `tests/harness`), so the comparison should not change. It still
  runs as the gate.

## Test cases

- Every skip type a producer can write (constants in `classification.py` and literals in
  `precheck_modal_handlers.py` and `transaction_report_skips.py`) has a mapping entry. Only
  the cases Status Q3 allows fall to the catch-all.
- Mixed-case producer statuses map to the same entry as their lowercase form.
- `success` and `successful` map like `completed`.
- Precedence: `skipped_x_error` maps to `Transaction skipped`, not `Transaction error`. A
  non-skip status containing `error` maps to `Transaction error`. Anything else maps to
  `Unknown transaction status`.
- Code 500 on PostgreSQL: for a customer with a row, `error` and a substring-fallback error
  leave the row unchanged. For a customer without a row, they insert `Transaction error`. A
  520 result replaces an existing row.
- Queue after a code 500 result: a kept eligible row is offered the same day, a kept blocked
  or waiting row is not, and a new `Transaction error` row waits until the next day.
- The queue's `IN` list and `REQUEUE_BLOCKED_STATUSES` equal the `never` rows of P1.
- `test_db2_preview.py`: a row with `Unusual transaction at another base` is never offered,
  also on later days. If Status Q1 accepts P3, a row with `NIK parsing failed` gets the
  review reason on every day until released.
- P3 release, if accepted: fixing the mapping alone leaves the customer held. The release
  check reads the corrected mapping file in a process that had already loaded the old one,
  so the `lru_cache` of `load_region_mapping` cannot hide the fix. A number that still fails
  to parse cannot be released. After a release the queue may offer the customer.
- Settlement: a not-sold customer with `Unusual transaction at another base` does not return
  to the batch. Under P3, neither does one held for `NIK parsing failed`.
- PostgreSQL: `test_operator_customer_views_postgres.py` and the batch fence tests show the
  same for stored rows, including old `Transaction skipped` rows.
- Existing tests keep their assertions (`test_operator_database.py`,
  `test_quota_receipts_postgres.py`, `test_reporter_aggregation.py`,
  `test_transaction_processor.py`), and the golden master stays unchanged.

## Open questions

Registered in the [owner questions file](2026-11-26-plan-owner-questions-and-answers.md#status-mapping-questions)
as Status Q1 to Q4, all answered on 2026-12-16 (DEC-090).
