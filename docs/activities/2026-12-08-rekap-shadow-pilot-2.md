# Rekap shadow pilot 2 (2026-12-08)

The owner ran the second Rekap shadow pilot on the real shop on Monday
2026-12-08, after RS1 (F650, F651, F656–F659) merged into `forge` at `dd602ee`.
The run was `…_7d86`, from 08:59 to 09:25, with two operators and
`TASKBOT_REKAP_SHADOW=1`. Both operators sold out at 100. Agents did not
contact the shop. They read the run folder under `reports/` with scripts that
print counts, codes and route paths only.

**Result.** RS1 fixed the receipt count but not the Rekap read:

- The Rekap comparison still did not run. Both comparisons stopped in the
  dashboard step, so every attempt is `not_checked`.
- Receipts are now counted on the sale receipt route: 97 of 100 confirmed sales
  for operator_01 and 98 of 100 for operator_02. Every missed receipt belongs to
  a sale that needed a second puzzle attempt.
- Stock matched the confirmed sales exactly, all the way to 0.

Phase 2 merges wait for a third pilot after the fixes below.

## Evidence

| Operator | Confirmed | Verdicts | Run reasons | `failed_step` | `ui_reads_refused` | `sale_struk` receipts | `stockAvailable` | `sold` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| operator_01 | 100 | error 100 | `not_checked`, `shadow_failed` | `dashboard` | 0 | 97 | 100 → 0 | 600 → 700 |
| operator_02 | 100 | error 100 | `not_checked`, `shadow_failed` | `dashboard` | 0 | 98 | 100 → 0 | 600 → 700 |

- `stock.fields.stockAvailable.matches_confirmed` is `true` for both
  operators; `receipts.matches_confirmed` is `false` for both.
- `visible_after_seconds`: none recorded, because no Rekap read happened.
- No `days` entry was written.
- Other outcomes:
  - operator_01: 4 `skipped_max_kuota`, 2 `skipped_need updated customer data`,
    1 `skipped_out_of_stock`;
  - operator_02: 6 `skipped_max_kuota`, 2 `skipped_need updated customer data`,
    2 `skipped_nik_mismatch`, 1 `skipped_out_of_stock`.
- No sale was recorded as unconfirmed, so F652 did not recur.

## F670 · PARTIAL · The shadow still fails in the dashboard step, and the cause is not recorded

In pilot 1 the reader failed about 8.4 seconds after the last sale, waiting
for the report tile (`navigation_control_missing`). In pilot 2 it failed in
the step before, `page.goto` on the dashboard, about 2.6 seconds after the
out-of-stock event:

- operator_02's `account.rekap_shadow` event is at 09:22:38;
- operator_01's is at 09:25:22.

The artifact names only `shadow_failed`. `RekapShadowRun._run` in
`src/business_workflow/operator_run/rekap_run.py`:

- adds the code of a `RekapError`;
- adds only `shadow_failed` for any other exception;
- never adds `BrowserReader.failure`.

The log has no exception for either comparison.

- **VERIFIED:**
  - the failure is inside the `dashboard` step;
  - no UI read was refused;
  - the run gives no other cause.
- **Not verified:** the cause. The likeliest path is in `BrowserReader.route`.
  When a page GET is let through (`_send(route, ui=True)`) and its
  `route.fetch` raises, `route` sets `failure = "guarded_request_failed"`.
  The `goto` then leaves the sale page while its own requests are still in
  flight, so such a fetch can be cancelled. Every later request, including the
  dashboard document, is then aborted, and `goto` raises a Playwright error.

The fix has two parts:

- record the reader's failure code and a safe exception class name;
- let a cancelled or failed page GET end only that request, counted, not the
  comparison.

## F671 · VERIFIED · After a puzzle retry, the sale can finish without the receipt route

Eleven sales needed a second puzzle attempt: seven for operator_01 and four
for operator_02. All were completed. At **Transaction outcome observed** the
page was:

| Operator | Puzzle attempts | Outcome route | Sales |
| --- | --- | --- | --- |
| operator_01 | 1 | `/merchant/app/sale/struk` | 93 |
| operator_01 | 2 | `/merchant/app/sale/struk` | 4 |
| operator_01 | 2 | `/merchant/app/sale` | 3 |
| operator_02 | 1 | `/merchant/app/sale/struk` | 96 |
| operator_02 | 2 | `/merchant/app/sale/struk` | 2 |
| operator_02 | 2 | `/merchant/app/sale` | 2 |

The five sales on `/merchant/app/sale` are exactly the five missed receipts:

- operator_01: positions 22, 77 and 99;
- operator_02: positions 14 and 85.

In each, the **KEMBALI KE HALAMAN UTAMA** button was visible while the route
was still `/merchant/app/sale`. TaskBot clicked it at once, so the receipt
route was never opened, or opened too late to be seen. The stock shows all
five sales happened: `stockAvailable` fell by exactly the 100 confirmed sales
for each operator.

So the sale receipt route is not on every confirmed sale. DEC-067 makes it
sale evidence for reconciliation and settlement. Its absence after a retry must
not count against a sale that the button and the stock confirm.

The fix: the pilot evidence keeps counting the receipt route, and also counts
confirmed sales without it, split by puzzle attempts. P2 must treat a missing
receipt as "no receipt evidence", not as a failed sale.

## F672 · VERIFIED · Stock follows the confirmed sales through sell-out

For both operators, `stockAvailable` went from 100 to 0 and `sold` from 600 to
700: a delta of exactly the 100 confirmed sales. The first snapshot came
before the first sale, so `stock.fields.stockAvailable.matches_confirmed` is
`true`. With F653, stock has now matched in all six artifacts of both pilots.

## Next steps

1. **Shadow fixes (RS2)**, on a new branch from `forge`:
   - **F670.** Record the reader failure code and a safe exception class.
     Keep a failed or cancelled page GET from ending the comparison. The fake
     shop gains a sale page whose in-flight GETs are cancelled by the dashboard
     `goto`. Tests must fail before the fix.
   - **F671.** Count confirmed sales without a receipt route, by puzzle
     attempts. The fake shop gains a retry sale that shows the button before
     the receipt route.
2. **P2 receipt branch:** a missing receipt route is not evidence against a
   confirmed sale (F671).
3. **Third pilot:** after RS2 merges, the same steps as pilot 2.
