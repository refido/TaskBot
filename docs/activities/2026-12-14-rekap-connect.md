# Connecting Rekap settlement to a run

Branch `refido/rekap-connect`, based on local `forge` at `df6a2e7`. It closes the open
points of F752. Every switch stays off.

## Progress

- Done. `recover_quota` settles a batch item that Rekap settlement holds (F759).
- Done. `scripts.rekap_reconcile` has its run state, sale history, engine factory and
  policy (F760, F761, F763).
- Done. A run can settle its own held sales after the last customer (F762).
- Open. The owner has not approved the matching limits. Until then both callers refuse
  to settle anything. Pilot 6 supplies the evidence.

## How the parts connect

| Part | Where | What it does |
| --- | --- | --- |
| Policy | `rekap_settlement.APPROVED` | `None` until the owner approves the limits. The one place to set them. A run with other limits than the approved ones also settles nothing. |
| Sale history | `rekap_history.ReportHistory` | Reads the attempts of the affected days from the report folders. Missing or damaged evidence holds the sale. |
| Evidence | `rekap_observation` | The same Rekap checks for both callers. |
| In the run | `rekap_in_run.RunSettlement`, called by `ShadowRun` | Uses the same login, reader and read budget as the Rekap check. Batch runs only. |
| After the run | `controllers/rekap_recovery.py`, used by `scripts.rekap_reconcile` | For a run that was stopped, or lost its login or dashboard. |

- There are two run IDs. The report run ID is the folder under `reports/`. Batch items
  and settlement commands use the application run UUID. `StoppedRun.settlement_run_id`
  joins them.
- In-run settlement needs `TASKBOT_REKAP_SHADOW`, `TASKBOT_REKAP_SETTLEMENT` and
  `TASKBOT_QUOTA_DEFERRED_EVENTS` set to 1, and the approved policy. No switch was added.
- Only the rule for a sale found in Rekap can act. A not-sold verdict also needs
  `TASKBOT_REKAP_NO_SALE=1` and two rules the owner has not approved.
- Confirmed sales are not written to the settlement store. The day check already needs a
  Rekap row for each of them before a held sale of that day can be settled.
- If a run stops at an unconfirmed sale, its last event may not be marked deferred. The
  command treats it as held, and writes that mark only when it settles the event.

## F759 · VERIFIED · Manual settlement can release a held customer

With settlement on, an unconfirmed sale is kept in state `held`. `recover_quota confirmed`
and `no-sale` looked only for `pending` and `in_run`, so the owner's answer closed the
quota event and left the customer held for good.

- `settle_review_item` now also settles a held item and its hold row, in one transaction.
- Confirmed ends the item. No-sale returns it to its batch by the DEC-083 status rule.
- If Rekap settlement already decided the sale, a different answer is refused and the
  same answer waits for that settlement's own last step.
- Without held items, which is every run with the switch off, nothing changes.

No existing assertion changed. PostgreSQL contracts: batch fence 31, settlement and app
store 31, all passed.

## F760 · VERIFIED · The recovery command and the real engine did not fit

The command had been tested only against stand-ins. With the real engine:

- It passed `canonical_id`, which the real `Observation` did not have, so the first sale
  found in Rekap would have raised a `TypeError`.
- It never supplied the customer's attempts of the day, so every sale would have been
  held as `count_evidence_missing`.

Both are fixed, and the tests now use the real engine, store and reports.

## F761 · VERIFIED · The time before the click existed only in memory

Matching a sale needs the moment just before its click. TaskBot kept it in memory, so a
stopped run had no evidence and could never be settled.

With the Rekap check on, TaskBot now appends the event ID and two times to
`rekap-attempts.jsonl`, beside the report rows. It holds no customer data. If writing
fails, the sale continues and is later held. Sales made before this change have no such
record. They hold as `attempt_boundary_unavailable`, and so do other held sales of the
same day.

## F762 · VERIFIED · Settling in the run emptied the batch counts

In-run settlement can finish a batch before the run itself ends. The end of the run then
recounted the finished batch and set its counts to zero. `refresh_counts` now updates only
an open batch. With the fix removed, the PostgreSQL test fails with 0 done instead of 1.

## F763 · VERIFIED · Masked reports hid the attempt

With masking on, report rows hold masked customer numbers and every sale was held as
`attempt_identity_unavailable`. `ReportHistory` now compares masked numbers too. The
browser test with masking on found this.

## F764 · VERIFIED · Settlement trusted evidence it had not cross-checked

Agent B's reviews of `52a07b3`, `1c0a75d`, `56759dc` and `82e4bc0` found these defects. All are fixed, with a
regression test for each:

- Only the attempt log linked an event to its report row. With two event IDs swapped, a
  sale could settle the customer's other attempt. The run, customer and start time must
  now match the quota journal (`ReportHistory.held_sale`).
- Two Rekap rows whose details named the same shop transaction settled two customers. Now
  both are held. The settlement store also keeps a digest of the transaction, so a later
  session cannot use it again. Other spellings of the same ID count as the same one.
- A Rekap sale from before TaskBot's click could settle the attempt, for example when the
  owner had just served that customer by hand. It is now held, as the Rekap check does.
- The customer search and the day's rows were compared only by report ID. A row that changed
  between the two reads is now held, also as the Rekap check does.
- A report row with an unclear status or error label was ignored, although it could be
  another attempt. It now makes the history unavailable, and so do clicks logged out of
  order.
- A dry run repaired an incomplete journal (a missing lock file or index). It now refuses.
- When the last settlement step failed, the run could still end without review. Only a
  finished settlement ends the review now.

## F765 · VERIFIED · The test shop can get a port that Firefox blocks

Windows on this computer gives out ports from 1024 to 15000. Firefox refuses 19 of them,
such as 6000 and 6665 to 6669. When the dummy shop gets one, the login page never opens
and the browser test fails at login. This happened in 3 tests over two full runs.

- Forcing a blocked port reproduced each failure with the same symptoms. Avoiding those
  ports made the tests pass. The ports of the original failures were not recorded.
- Only tests are affected. The real shop does not use a random port.
- Not fixed here. Proposal: let `bind_loopback` in `tests/harness/loopback.py` skip these
  ports, as it already skips port 8765, and use it in `test_rekap_capture.py`.
- **Fixed later on December 14** after the owner's approval (Test migration Q15). It skips the
  19 ports and refuses one that is asked for by number. The browser tests in
  `test_rekap_capture.py` and `test_interaction_diagnostics.py` use it too, also for IPv6. No
  assertion changed, and four harness tests were added. The timing failure of F755 remains.

## Verification

- Full default suite on `204cc50`, without the ports of F765: 3714 passed, 187 skipped and
  1 failed. The failure is `test_interrupting_get_navigation_gives_the_pilot_3_shape`, the
  known timing case of F755. Run alone 20 times, it failed 6 times on `forge` at `df6a2e7`
  and 2 times on this branch, so it also fails without load. Two earlier runs on the same commit failed only in tests that
  F765 explains.
- Golden master on `1c0a75d`: 56 business files identical. Later commits change only code
  that needs the settlement switches or the recovery command.
- Agent B: PASS on `204cc50`.
- PostgreSQL contracts: settlement in a run 3, batch fence 31, settlement 2, app store 29,
  all passed.
- Ruff and mypy are clean. The new source modules are on the strict list.
- No existing test changed. Nothing here ran against the real shop or its database.
