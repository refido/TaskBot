# The queue rule after a not-sold settlement

Branch `refido/rekap-queue-rule`, based on local `forge` at `68ac67d`. It builds
DEC-082 and DEC-083 behind `TASKBOT_REKAP_SETTLEMENT`, which is off. F758 also fixes a
fault that is live today.

## F756 · VERIFIED · `Unable to perform transaction` can mean a deceased customer

This corrects F753, which said the status shows no permanent problem and may queue
again.

- **The reason is known for one of the six rows.** The [note of 28 November](2026-11-28-db2-db6-operator-comparison.md#modal-mapping-follow-up)
  read that day's screenshot: the shop said `NIK teridentifikasi dengan status
  MENINGGAL`. The other five reasons are unknown.
- **The reason text was already fixed** at `023b2e9` on 28 November at 19:29. Five rows
  are older. The row of 30 November comes from a run that started two minutes after the
  main folder was switched to `development`, which does not have the fix. No such skip
  has happened since.
- **What is saved now.** TaskBot saves the warning when it starts with `NIK
  teridentifikasi dengan status`. Any other text in the dialog with customer details
  gives the dialog title, never a customer field. A browser test now covers both.

DEC-082 allowed this status once its cause was checked. The check gives a permanent
cause, and the owner then blocked it together with `Transaction skipped` (DEC-083).

## F757 · VERIFIED · A customer settled as not sold returns to the queue by status

`batch_store.held_customer_numbers` now decides by the customer's holds:

| Hold | Customer |
| --- | --- |
| Open, or settled as sold | Stays out of every queue |
| Settled as not sold, not acknowledged yet | Stays out until the settlement's effects are final |
| Settled as not sold and acknowledged | Queues again, unless an operator table has one of the blocked statuses |

- **The item returns by itself.** `acknowledge_settlement` puts a not-sold item back to
  `pending` in its own batch, as the manual no-sale does. The batch's next run sells to
  it. With a blocked status the item ends as `done` with outcome `no_sale`.
- **Blocked statuses.** The owner's six, `Transaction skipped` and `Unable to perform
  transaction`. The test lists every status TaskBot writes, so a new one needs a decision.
- **Any operator table counts**, as in the existing `already_in_database` check.
- **One queue at a time.** The returned customer is `already_queued` for another batch.
- **Replays are safe.** A late replay of the old decision does not touch the new attempt.
- **Recovery after an interrupted run follows the same rule.**
- **Manual no-sale needs no change.** It already returns the item to its batch. A blocked
  status means the customer has an operator row, and that check skips such an item when
  it is taken for the first time.

## F758 · VERIFIED · A retry sold just before a crash could be sold again

Agent B found this on `120b6ab`. It also exists on `forge`, with every switch off.

- **Cause.** Items never attempted are checked against the operator tables when a run
  takes them. Retried items were not. If a retry was sold and delivered and the worker
  then died before storing the outcome, recovery returned the item to `pending` and the
  next run took the customer again. A technical error followed by such a crash is enough.
- **No such second sale is known.** The fault was shown with PostgreSQL tests only.
- **Fix.** A retried item is now skipped as `already_in_database` when any operator table
  has a sale for that customer since the batch was submitted. A row without a new sale,
  such as an earlier error, still allows the retry.
- **Second fault, only with settlement on.** Recovery of an item with a published hold did
  not count the attempt. After a not-sold settlement the item then looked never attempted
  and any operator row stopped it. The attempt now counts once.

`test_retry_sold_before_a_crash_is_not_taken_again` and
`test_a_returned_no_sale_is_sold_once_across_interrupted_runs` failed before the fix.

## Test mapping

| Test | Change | Reason |
| --- | --- | --- |
| `test_settlement_releases_the_item_but_never_requeues_the_customer` | Renamed to `test_settlement_ends_a_sold_item_and_returns_a_no_sale_to_its_batch`. The not-sold item is `pending` instead of `done`, so its batch stays open and takes it again. The fence check moves to the sold customer | DEC-083 |

No other existing assertion changed.

## Checks

- PostgreSQL contracts: batch fence 27, settlement and app store 31, all passed.
- `tests/unit` and `tests/contract`: 3493 passed, 174 skipped (with the dialog tests).
- `tests/integration/test_cannot_transact.py`: 13 passed.
- Ruff and mypy are clean.
- Not run: the golden master and the full browser suite. No switched-off path changed.
