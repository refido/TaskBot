# Rekap shadow pilot 3 (2026-12-09)

The owner ran the third Rekap shadow pilot on the real shop on Tuesday
2026-12-09, after RS2 (F673–F679) merged into `forge`. There were two runs with
two operators each and `TASKBOT_REKAP_SHADOW=1`:

- run 1 (`…_8302`, from 08:21);
- run 2 (`…_c3b6`, from 08:59). Both operators sold out.

Agents did not contact the shop. They read the run folders under `reports/` with
scripts that print counts, codes, route paths, time offsets and stock deltas
only. One script echoed log `trace_context` fields, which carry customer
numbers, into the coordinator's session before it was caught. No customer value
was copied into this note, the repository or any message, and later scripts
drop that field.

**Result.**

- The Rekap comparison still did not run. Every comparison stopped in the
  dashboard step with a plain Playwright `Error` (F693).
- In run 2, operator_02 recorded one confirmed sale that the shop never made:
  no receipt route, and no stock change, at a sell-out where the shop's stock
  fell by 89 against 90 confirmed sales (F694). The sale check accepts the
  return-home button on any page (F695).
- Every confirmed sale that took a second puzzle attempt and skipped the
  receipt route did move stock, as in pilot 2 (F696).
- The two unconfirmed sales of run 1 did not move stock (F697).
- Stock snapshots are labelled with the attempt they precede, not the attempt
  they follow (F698).

Phase 2 merges keep waiting: the Rekap read has not worked once.

## Evidence

Counts come from `python -m scripts.rekap_shadow_evidence --day 2026-12-09`
(owner's run) and from the run folders.

| Run · operator | Confirmed | Unconfirmed | Other rows | `sale_struk` receipts | `stockAvailable` delta | `matches_confirmed` |
| --- | --- | --- | --- | --- | --- | --- |
| 1 · operator_01 | 64 | 1 | 3 | 62 | −64 | true |
| 1 · operator_02 | 11 | 1 | 0 | 11 | −11 | true |
| 2 · operator_01 | 36 | 0 | 3 | 34 | −36 | none (F698) |
| 2 · operator_02 | 90 | 0 | 9 | 87 | −89 | false |

- `failed_step` is `dashboard`, and `failure_class` and `step_failure_class`
  are `Error`, in all four. `guard_failure_request` is none, and
  `ui_reads_refused` and `ui_reads_failed` are 0.
- `receipts_missing.by_puzzle_attempts`:
  - run 1 operator_01: 2 with two attempts;
  - run 2 operator_01: 2 with two attempts;
  - run 2 operator_02: 1 with one attempt and 2 with two attempts. This is the
    first `missing_only_after_retry: false`.
- Run 2 ended at stock 0 for both operators, with a final
  `skipped_out_of_stock` row.

## F693 · PARTIAL · The dashboard step fails with a plain Playwright Error that the guard does not record

**VERIFIED.** All four comparisons have:

- `failed_step: dashboard`;
- `failure_class` and `step_failure_class: Error`, which is neither
  `TimeoutError` nor `TargetClosedError`;
- no `guard_failure_request`;
- no refused or failed UI read.

The dashboard step is one `page.goto` of the dashboard
([rekap_reader.py `_open_report`](../../src/business_workflow/operator_run/rekap_reader.py#L592)).
So F677's question is narrowed: the goto raised a generic Playwright `Error`,
and no guard branch that records a failure ran.

**UNVERIFIED leads.** `_route` aborts some requests without recording anything:

- a request with `redirected_from`;
- a request that is not a GET;
- a request from another frame;
- any request while `blocked` or `failure` is set.

A dashboard document that answers with a redirect would be fetched with
`max_redirects=0`, fulfilled as the redirect, and its follow-up request
aborted silently. Playwright then reports a generic `net::ERR_…` `Error`. A
client-side navigation that interrupts the goto would also give a generic
`Error`.

In run 1, a stock snapshot was taken about 140 seconds after each operator's
last row, which may be the shadow's own dashboard load. That would mean the
dashboard loaded even though goto failed.

**Next:** record which silent abort branch fired (a fixed list of counters), and
an allow-listed category of the goto error message (for example
`net::ERR_ABORTED`, `net::ERR_FAILED`, interrupted navigation, detached frame,
other), never the message itself.

## F694 · VERIFIED · One confirmed sale is missing from the shop's stock

Run 2, operator_02, row 93 of `items.csv` (outcome at about 09:19:31 WIB):

- **TaskBot:** `completed` on the first puzzle attempt.
- **Outcome route:** `/merchant/app/sale`, not the receipt route
  `/merchant/app/sale/struk`.
- **Receipt:** none.
- **Stock:** no change across that attempt. Read with F698's alignment, every
  other completed row moved `stockAvailable` by exactly −1, and every
  non-completed row by 0.
- **Totals:** the run started at a stock 89 above zero and sold out at zero
  with 90 completed rows. `sold` moved +89, and no snapshot shows a restock or a
  −2 step.

The shop sold 89; TaskBot recorded 90. The customer of row 93 is recorded as
served and quota-charged, but the shop holds no sale. Its event and log trail
match the other rows, including row 95, which also passed the consent prompt
and was a real sale. Only the outcome route differs.

## F695 · VERIFIED · The sale check accepts the return-home button on any page

`wait_for_transaction_outcome`
([sales_check_page.py](../../src/web_automation/pages/sales_check_page.py#L91))
returns `completed` as soon as a `KEMBALI KE HALAMAN UTAMA` button is visible.
It first excludes the known blockers and the customer-update modal, but it does
not check the route or the dialog that holds the button.

Every pilot run since 2026-12-04 has 0 to 7 such completions on
`/merchant/app/sale` instead of the receipt route. Most were real sales
(F696); F694 shows one was not. Why the button was visible in F694 is not
known. **PARTIAL** as the cause of F694.

## F696 · VERIFIED · Second-attempt sales without the receipt route were real

In pilot 3, six completed rows skipped the receipt route after two puzzle
attempts:

- run 1 operator_01: rows 31 and 48;
- run 2 operator_01: rows 19 and 32;
- run 2 operator_02: rows 27 and 38.

Each moved stock by −1. Pilot 2 showed the same for five such sales (F671,
F672). A missing receipt after a puzzle retry is therefore not evidence against
the sale. A missing receipt on the first attempt was, once (F694).

## F697 · VERIFIED · The two unconfirmed sales of run 1 did not move stock

Both `sale_unconfirmed` rows were the operator's last row, because the operator
stops after an unconfirmed sale (DEC-053). For each, the snapshot about 140
seconds after the row started shows no stock change against the snapshot at
the start of the row. These two open events can be checked in Rekap Penjualan
and, if no sale shows there, closed as no-sale.

## F698 · VERIFIED · Stock snapshots carry the number of the attempt they precede

`observed_process` raises `pilot.position` before it processes a customer
([rekap_run.py](../../src/business_workflow/operator_run/rekap_run.py#L443)).
So a snapshot labelled `after_attempt: k` is the dashboard read at the start of
attempt k, before its sale. In run 2, the first snapshots labelled 1 were taken
0.2 to 1.8 seconds after row 1 started, with no change until label 2.

Consequences:

- `stock.attempts[k]` gives the effect of attempt k − 1, not attempt k.
- The run-level comparison ends at the start of the last attempt. It never sees
  that attempt's effect, which is where an unconfirmed sale sits (F697).
- Run 2 operator_01 has no snapshot labelled 0, so `matches_confirmed` is none
  even though its stock fell by exactly its 36 confirmed sales.

The field name, not the data, is wrong. Fixing it changes the artifact's
meaning, so it belongs with the Phase 2 stock projection.

## Owner actions

Status 2026-12-09, from the owner's own check in Rekap Penjualan:

- **Row 93, run 2, operator_02.** The owner confirmed that Rekap shows no sale for that customer, so F694 is owner-confirmed. TaskBot's quota and report for that customer still count the sale; agents may not write the real database or `reports/`, and no recovery command reverses a confirmed sale yet. The correction is open.
- **The two run 1 unconfirmed sales.** Rekap shows no sale for either, and the owner closed both as no-sale, as F697 predicted.
- **Decisions.** P1 option b is DEC-073 and RS3 is DEC-074. Both wait for the owner's go.

Status 2026-12-10:

- **Row 93.** The owner chose a new `void-sale` recovery verb (DEC-076), merged to forge at `fa37336`. The owner runs it with the procedure in [How to use TaskBot](../guides/how-to-use-taskbot.md) ("Procedure for the F694 sale"). Until then the correction stays open.
- **DEC-073.** The design and its follow-up choices are DEC-075, merged to forge at `606f0ee`. Mode 1 needs `TASKBOT_QUOTA_DEFERRED_EVENTS=1` in the owner's config.
- **RS3.** Merged to forge at `f730d4f`. Pilot 4 can test lead (b).
