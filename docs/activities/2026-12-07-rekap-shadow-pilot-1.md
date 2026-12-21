# Rekap shadow pilot 1 (2026-12-07)

The owner ran the Rekap shadow pilot on the real shop on Sunday 2026-12-07,
one day before the planned Monday date, with `TASKBOT_REKAP_SHADOW=1`. The
owner also ran two read-only Rekap captures. This note records what the
evidence shows. Agents did not contact the shop; the owner ran everything.
Agents read the run folders under `reports/` with the owner's permission of
2026-12-07, using scripts that print counts, codes and route paths only.

**Result.** The Rekap comparison did not run. All three comparisons that
reached Rekap stopped with `navigation_control_missing`, so every attempt is
`not_checked`. The stock evidence works and matches the confirmed sales
exactly. Receipts were not counted. One sale that TaskBot recorded as
unconfirmed did happen. Phase 2 merges wait for a second pilot after the fixes
below.

## Evidence

Two runs, two operators each. Counts come from `rekap-shadow.json` and the
`account.rekap_shadow` log event.

| Run | Operator | Verdicts | Run reasons | Confirmed | Unconfirmed | Pre-submit failures | Positions observed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `…_377b` | operator_01 | error 33 | `navigation_control_missing` | 32 | 1 | 151 | 184 |
| `…_377b` | operator_02 | none | `stopped_by_owner` | 23 | 0 | 168 | 191 |
| `…_edf7` | operator_01 | error 67 | `navigation_control_missing` | 67 | 0 | 342 | 413 |
| `…_edf7` | operator_02 | error 77 | `navigation_control_missing` | 77 | 0 | 220 | 298 |

- `visible_after_seconds`: none recorded, because no Rekap read happened.
- `receipt_attempts` is 0 in every artifact, so `receipts.matches_confirmed`
  is false.
- `observation_complete` is true and `unclassified_attempts` is 0 in every
  artifact.
- Each artifact kept the cap of 256 stock snapshots, with 89 to 570 dropped.
  None was undecodable.

## F650 · PARTIAL · The Rekap reader blocks the dashboard's own reads

The shadow reader opens the dashboard and waits for the **Laporan Penjualan**
tile. It failed with `navigation_control_missing` in all three comparisons,
about 8 seconds after the last sale attempt ended.

While the reader is installed, `BrowserReader._route` in
`src/business_workflow/operator_run/rekap_reader.py` lets through only:

- allowed document navigations;
- the three Rekap data reads;
- `/_next/static/` files.

It aborts every other request, including GET requests. The owner's capture
script, which reached the report and Rekap pages on the real shop on 2026-12-05
and again twice on 2026-12-07, blocks only non-GET requests
(`route_request` in `scripts/rekap_capture_browser.py`).

The captures show that the dashboard issues four GET requests of its own
before the tile is used:

- the user profile;
- notifications;
- the products list;
- the manual-transaction status.

The report page adds one more merchant GET.

- **VERIFIED:** the reader aborts those GET requests.
- **Not observed:** that the tile waits for them. No screenshot of the moment
  exists, and the failure records no step.

The fix is to let GET requests on the shop and API origins through, as the
capture does, and to record which control was missing.

## F651 · VERIFIED · The receipt observer watches the wrong route

`PilotObserver._navigation` in
`src/business_workflow/operator_run/rekap_run.py` counts a receipt only on
`/merchant/app/transaction-detail` with `receipt=true` and a `transactionId`.
That route is the receipt opened from the customer history (F535), not the one
a sale opens.

After a sale, the real shop opens `/merchant/app/sale/struk` with a single
`transactionId` query key. The `…_edf7` run log names that route 423 times for
144 confirmed sales. The observer counted 0 receipts in 1,086 observed
positions.

The same rule is in `rekap_receipt.py` on `refido/rekap-p2-receipt`
(Phase 2 P2). It must accept the sale receipt route before that branch
merges.

## F652 · VERIFIED · A sale on the receipt page was recorded as unconfirmed

In run `…_377b`, operator_01's last attempt is recorded as `error` with
`sale_unconfirmed` and reason `confirmation_timeout`. Its recorded page is
`/merchant/app/sale/struk` with a `transactionId`. The attempt took 34 seconds
against about 8 for a normal sale.

The stock shows the sale happened:

- The last snapshot of run `…_377b`, taken when that attempt started, shows
  68 available.
- The first snapshot of run `…_edf7`, about 20 minutes later, shows 67 available,
  and `sold` went from 532 to 533.
- No TaskBot run for operator_01 ran in between.

`CekPenjualan.wait_for_transaction_outcome` in
`src/web_automation/pages/sales_check_page.py` accepts only the
**KEMBALI KE HALAMAN UTAMA** button as success evidence, within 10 seconds. It
does not look at the page route.

This is the case Phase 2 settlement exists for: Rekap would have shown the row.
Whether the receipt route should also count as success evidence is a sale-path
change and waits for the owner (Rekap pilot Q1 in the owner questions).

## F653 · VERIFIED · Stock follows the confirmed sales exactly

In all four artifacts, the products field `stockAvailable` fell by exactly the
number of confirmed sales: −32, −23, −67 and −77. `sold` rose by the same
number. `stockAvailable + sold` stayed at 600, equal to `stockRedeem`. No
other integer field changed.

In run `…_377b`, operator_01's unconfirmed attempt is not in the delta,
because the last snapshot came before that sale; F652 covers it.

In run `…_edf7`, the first snapshot is at position 0, so
`stock.fields.stockAvailable.matches_confirmed` is `true`. In run `…_377b`,
the first snapshot is at position 1, so that comparison is `null` by design,
although the numbers agree.

## F654 · VERIFIED · Rekap sends all of a day's rows in one response

The owner's captures for operator_01 on 2026-12-04 and operator_02 on
2026-12-05, both sold-out days, show:

- the summary total is 100 tabung;
- Rekap lists 100 rows;
- the selected range is verified;
- the summary matches the list.

This confirms Q24: 100 rows equal a total of 100.

Rekap does not page:

- The report request carries only `startDate`, `endDate`, `search` and
  `sort`.
- The response's only paging-like field is `total`.
- Scrolling the list from 100 rows made no request and left 100 rows.

The two blocked non-GET requests on the dashboard did not affect any page
(`possible_blocked_load_dependency` is false).

## F655 · VERIFIED · Screenshot file names contain the full customer number

The puzzle screenshots under `artifacts/screenshots/<operator>/` in a run
folder are named with the full 16-digit customer number, the date and the
time. The run folder is private, but the file name copies the number wherever
the folder is listed, zipped or shared. This predates the pilot. A masked
number or the event ID would identify the attempt just as well.

**Owner decision (2026-12-08, DEC-068):** no change. Names keep following
`mask_nik`, so screenshots stay searchable by the full number.

## Next steps

1. **Shadow fixes (RS1):** F650 and F651 on a new branch from `forge`. The
   fake shop gains a dashboard tile that needs its own GET requests, and the
   sale receipt route. Tests must fail before the fix.
2. **P2 receipt branch:** accept `/merchant/app/sale/struk` (F651) before the
   Phase 2 merge.
3. **Owner question:** whether the receipt route counts as sale evidence
   (F652).
4. **Second pilot:** after RS1 merges, the same steps as the first, ideally
   with one sold-out operator so the day check and `visible_after_seconds`
   both appear.
