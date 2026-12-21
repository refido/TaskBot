# Keep the customer's status after a technical error

The owner approved API Q18 on 2026-12-14. Before this change, a closed browser or a page that
did not load wrote `Transaction error` over the customer's last known result.
The owner answered
[API Q28](../plans/2026-11-26-plan-owner-questions-and-answers.md#operator-api-q28--retry-on-the-same-day-after-a-technical-error)
yes on 2026-12-15 after pilot 6 (DEC-087), and this branch merged into `forge` with the others.

## What changed

[The operator-table upsert](../../src/database/operator_quota_store/_operator_sql.py) now skips
a customer who already has a row when the new result is `error` (status code 500). The legacy
and the normalized store share that statement.

| Case | Result in the operator table |
| --- | --- |
| Technical error, the customer has a row | The whole row stays, including `UPDATED_TIME`, quota and `PROBLEM` |
| Technical error, the customer has no row | A row with `Transaction error`, as before |
| The shop answers later | Replaces the row, as before |
| Unconfirmed sale | Never reaches this statement. Held for review, as before |
| Failed puzzle | Still writes `Puzzle solving failed`. Q18 covered only `error` |

`UPDATED_TIME` stays because the queue reads it together with the status. Moving it would, for
example, make a customer whose **Max kuota reached** is from last month wait another month.

The run report still shows the error with its label. No migration is needed, and rows that
already say `Transaction error` are not repaired.

## Effects to know

- **Same-day retry (API Q28).** This concerns a customer who already had a row, could be
  chosen before the error and has no other result today. The next run from the database queue
  can pick them again the same day. Customers who were blocked or waiting stay so. A customer
  whose first row comes from the error still waits until tomorrow.
- **Same place in the queue.** The [queue](../../db_query/queries/db2-customer-selection-preview.sql)
  orders by priority, then oldest update, then number. The customer keeps all three, so one
  who fails every time can keep taking a place in each limited run.
- **Daily list.** It no longer shows such a customer for a day with only a technical error. A
  first row written by the error does appear, for customers inside Lowokwaru. The run report
  shows both.
- **Counts.** `inserted_or_updated` in the sync summary and log means accepted rows. It
  includes rows that were deliberately kept.
- The debug log line `Report row upserted into database` also appears when the row was kept.

## Verification

Windows 11, PostgreSQL 18 test cluster, synthetic customers.

- `tests/contract/test_quota_receipts_postgres.py`: 11 passed. With the old statement, the three
  cases of `test_technical_error_leaves_the_known_customer_result_alone` fail.
- `tests/unit/test_operator_database.py`: 32 passed. Ruff and mypy clean on the changed files.
- **Not run yet:** the golden master and the full suite on this branch, and the normalized
  store on PostgreSQL.
