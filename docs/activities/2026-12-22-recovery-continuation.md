# Two held sales in one run: recovery and continuation, 2026-12-22

Branch `fix/recovery-continuation` from `forge` `c650ea0`. The owner asked why recovery is
not automatic yet, why a second manual recovery was refused, and why one failed sale still
stops an operator. Local reports were read for codes and counts only, and that evidence
stays private. Nothing ran against the real shop, the real database or the real journal.

## Short answers

1. **Manual recovery was refused by a defect** (F805, fixed). It accepted a stored
   automatic hold only in a state that no hold ever reaches. Every sale that the automatic
   check had read and left unverified was therefore refused. Two events in one run is not
   the cause: each event is decided separately, in any order.
2. **Automatic recovery ran but did not match a held sale.** One cause is fixed: a single
   stray page discarded the whole check (F807). A second cause is only a hypothesis: the
   shop may give the same sale a new row ID in every answer (F806). It is **not fixed**.
   Such a sale stays held, and the next check names the case so that it can be proven.
3. **Stopping is mostly a rule, not a defect.** An operator continues after an uncertain
   sale only while the same shop session is still healthy (DEC-077, DEC-078). Changing
   that is the owner's decision: [owner questions](#owner-questions).

## Findings

### F805 · VERIFIED · The owner's answer was refused after an automatic hold

`apply_decision` and the correction path's `refusal` required the state `complete` for
an `unverified_hold`. `Settlement` leaves such a hold at `published`; only final verdicts
reach `complete`. The new `waits_for_owner` accepts an `unverified_hold` that is
`published` or, as before, `complete`. A hold still `decided` stays refused, because
publishing it later could hold the customer again. Every other verdict and state is
refused as before, including `resolved`. Both callers are tested for all 16 combinations.

A run that lost its session stores no automatic hold, so manual recovery worked there.
That is why it seemed to work once per operator.

### F806 · UNVERIFIED · Hypothesis: the shop gives one sale a new row ID in each answer

In every recent run where the exact search found a held sale, the result was
`search_attribution_ambiguous`, never a match. One of its conditions is that the day list
holds the searched row with the same `customerReportId`. A changing ID would explain the
results. No answer was inspected, so this is not proven.

The matching rules are unchanged. Two different sales can share every visible field, so
only the shop's transaction ID could join two rows with different IDs. The reader can open
only a row of the list on screen, so it cannot read that ID for the earlier day list's
row. The sale therefore stays held.

The comparison now reports `search_report_id_changed` when the day list holds the searched
row under another ID and nothing else differs. It is a diagnostic and never a match. If it
appears in a supervised run, a separate change can design a proof by transaction ID.

### F807 · VERIFIED · One failed read held every sale of the run

After `unexpected_route` the reader refused everything that followed, so the settlement
could not read at all. `BrowserReader.restart` now opens one blank guarded tab, once, in
the same session, time and request budget. It never logs in. It is refused after a
sign-out, throttling, a blocked redirect or a spent budget. If the second pass cannot
finish, the first pass counts as it did before.

A wait for one answer no longer counts the time that another request is in flight, up to
three times the usual 8 seconds. The run's read budget (120 seconds at most) still ends
every wait.

The log had no reason for the stop itself. `transaction.review_stop` now records the fixed
`stop_cause` code.

## Unchanged on purpose

- Row matching, the day reread and the one-transaction conflict check compare full rows
  and report IDs, as before.
- No sale is retried, and no second login is made for a check.
- A hold blocks its customer, and an open event blocks the operator's next run.
- The limits stay 2 holds in a row and 3 in total. Automatic no-sale stays off.
- If the comparison itself fails, settlement is skipped. `scripts.rekap_reconcile` or a
  manual decision settles those sales.

## Tests

The new tests for F805 and F807 failed on the unchanged base.

| Case | Change |
| --- | --- |
| `test_rekap_correction_review.py`, refusal `unverified_hold` / `published` → `already_settled` | **Replaced.** It asserted the defect F805. The same assertion now uses `decided`, and `sold` / `complete` was added |
| Same file, default stored state `complete` | Now `published`, the state a real hold has. The fingerprint case uses `decided` so that it still differs |

New cases cover two held sales in either order, on SQLite and on PostgreSQL; one retry, a
second failure and a refused retry; the reader's restart rules, waits and budget; and the
stop log. Negative cases for F806: a changed ID in both callers and in the browser flow,
two transactions that share every visible field, and a day reread with changed IDs. All of
them stay held.

## Owner steps after the merge

1. Restart the backend from `forge` and keep it running. A decision runs only while the
   worker runs, and one that waits over 10 minutes is refused.
2. Open **Recovery**, refresh, and check each event in the operator's Rekap Penjualan by
   customer and time.
3. Decide them one at a time: **Record verified sale** with the receipt time, or
   **Record no sale** only when Rekap proves it. Wait for the first job to finish.
4. After the next supervised run with a held sale, look for `search_report_id_changed` in
   the Rekap check. It confirms or weakens F806.

"0 need action" beside open Rekap holds is not a contradiction. "Need action" counts only
holds from an earlier day.

## Owner questions

Registered as
[Rekap pilot Q4 to Q6](../plans/2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-questions).
None of them is implemented here. Q4 was answered yes the same day and built separately
(DEC-094): [login after a hold](2026-12-22-login-after-hold.md).
