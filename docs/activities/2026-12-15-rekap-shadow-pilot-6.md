# Rekap shadow pilot 6

The owner ran pilot 6 on the real shop on the morning of 2026-12-15, on `forge` with the
backend code of `80fe4e8`. Run `20261215_082101_36ad`, two operators,
`TASKBOT_REKAP_SHADOW=1`, settlement and recovery off. Agent B read the run on the same day
with `uv run --locked python -m scripts.rekap_shadow_evidence` and small scripts that print
counts and key names only. No customer number, name, report ID or receipt ID was printed.

**Result: the reader works.** Every confirmed sale was found in Rekap Penjualan, and every
Rekap row of the day is explained by a TaskBot sale. This is the success case of
[section 1 of the handoff](../handoff/2026-12-14-handoff.md#1-next-step--pilot-6).

## Totals

| | operator_01 | operator_02 |
| --- | --- | --- |
| Confirmed sales | 100 | 100 |
| Unconfirmed sales | 0 | 0 |
| `match` / `no_match_yet` / `ambiguous` / `error` | 100 / 0 / 0 / 0 | 100 / 0 / 0 / 0 |
| `failed_step` | `None` | `None` |
| Rekap rows of the day / matched / unexplained | 100 / 100 / 0 | 100 / 100 / 0 |
| `ui_reads_failed`, `ui_reads_refused` | 0, 0 | 0, 0 |
| Dashboard status, redirect | 2xx, no | 2xx, no |
| `stockAvailable` change | −100, matches confirmed | −100, matches confirmed |
| Sale receipts seen | 98 | 99 |
| Receipts missing, by puzzle attempt | 2 at the second attempt | 1 at the second attempt |
| Skipped items | 3 (2 max quota, 1 out of stock) | 4 (2 number mismatch, 1 data update, 1 out of stock) |
| Lines in `rekap-attempts.jsonl` | 100 | 101 |

`rekap-attempts.jsonl` exists for both operators, with the keys `event_id`, `started_at` and
`pre_click` only. The guard's refusals are counted twice, and the two counts are not linked:

- By reason (`guard_aborts`), per operator: `not_allowed` 24 and `non_get` 2, all in the
  `other` column. Every other reason is 0.
- By source (`guard_aborts_by_source`), per operator: `reader_main_frame` 26,
  `operator_main_frame` 2 and `unknown` 3. The subframe sources are 0.

The evidence does not say which source each reason came from, so none is inferred here. The
two totals also differ (26 and 31). No read failed (`ui_reads_failed` 0, `failed_step` `None`).

## F770 · VERIFIED · Pilot 6 compared every sale with Rekap

Pilot 5 confirmed 200 sales but compared none (F748). With the reader that opens each
dashboard in a fresh tab (F749), pilot 6 compared all 200 confirmed sales and matched each of
them, with `failed_step` `None`. This closes F749 in the real shop.

**The read limits of this run are UNVERIFIED.** The comparison used whatever
`TASKBOT_REKAP_SKEW` and `TASKBOT_REKAP_WINDOW_SECONDS` the backend read at start. The code
defaults are 5 seconds and 300 seconds, but the owner's `.env` may set other values, agents do
not read it, and neither `run_meta.json` nor `rekap-shadow.json` records them. The shadow also
stores no per-sale time difference. So the pilot shows that the limits in effect matched every
sale, not which values they were or how much margin they left.

## F771 · VERIFIED · The extra attempt of operator_02 was a sale the shop refused

operator_02 has 101 lines in `rekap-attempts.jsonl` for 100 confirmed sales, and
`post_submit_other` is 1. By time, the extra line belongs to the item that ended
`skipped_need updated customer data` with 0 puzzle attempts: the shop asked to update the
customer's data after the sale click. That is an answer from the shop, not a sale, and Rekap
has no row for it (unexplained 0). No action is needed.

## Receipts after a retried puzzle

Three confirmed sales, all after a second puzzle attempt, did not reach the receipt page
(`missing_only_after_retry` is true). Each of them matched in Rekap, so they were real sales.
This is the known pattern of pilots 2 and 3 (F671, F696) and does not affect the comparison.

## Next step: the matching limits

Pilot 6 meets the condition for proposing the limits. Proposal: **approve the values that
were in effect for pilot 6**, which matched 200 of 200 sales with no ambiguous or unmatched
result. The owner first confirms whether `.env` sets `TASKBOT_REKAP_SKEW` or
`TASKBOT_REKAP_WINDOW_SECONDS`. If it sets neither, those values are the defaults, 5 and 300
seconds. Tightening them would need per-sale time differences, which the pilot does not record. The owner's answer is
[Rekap pilot Q3](../plans/2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q3--approve-the-rekap-matching-limits).
Only after it does a reviewed change set `rekap_settlement.APPROVED`. Until then nothing
settles, even with the switches on. The owner approved 5 and 300 seconds the same day
(DEC-088, [change](2026-12-15-rekap-approve-limits.md)).

## Owner answers of the same day

Recorded as DEC-087.

- **API Q28: yes.** A customer whose only result today is a technical error may be chosen
  again the same day. The owner added that the skipped status of the day before stays out of
  the queue. See [Skipped customers and the queue](#skipped-customers-and-the-queue).
- **Database Q26: `rolsuper` is `true`.** The login in `DB_USER` is a superuser, so the
  privilege check of December 15 proves nothing. **Proposal, not approved:** before the
  first live deduplicate, use a dedicated writer login with only the rights it needs. That
  would be a separate change that needs the owner's approval and a backup. Nothing is built.

## Skipped customers and the queue

The database queue of a run is
[`db2-customer-selection-preview.sql`](../../db_query/queries/db2-customer-selection-preview.sql)
(`account_runner` reads it through `customer_selection_preview.py`). It reads the stored
`STATUS_CODE_DESCRIPTION` of each operator-table row, not the item status of a report. A
report status becomes a description through `_map_report_status` in
`report_payload_records.py`. Any `skipped_*` status without its own mapping becomes
`Transaction skipped`.

| Item status | Dec 14 | Dec 15 | Stored description | Queue rule |
| --- | --- | --- | --- | --- |
| `skipped_nik_mismatch` | 4 | 2 | `Transaction skipped` | Never chosen |
| `skipped_need updated customer data` | 0 | 1 | `Consumer data needs update` | Never chosen |
| `skipped_max_kuota` | 2 | 2 | `Max kuota reached` | Waits until next month |
| `skipped_out_of_stock` | 2 | 2 | `Sellable stock unavailable` | Waits until the next day |

Counts are of both operators, from `items.jsonl` of runs `20261214_075834_1722` and
`20261215_082101_36ad`. So the owner's remark holds exactly for `Transaction skipped`: those
customers are never chosen, and DEC-083 keeps them out after settlement too. The rule is
per row and status, so it holds only while that description is the row's latest result. A
later shop answer replaces it. With API Q18 a technical error no longer replaces it. Two other
skipped kinds are not blocked for good: a quota or stock skip waits as the table shows.
Nothing changes in code.

## Merge of the held branches

With pilot 6 read and API Q28 answered yes, `task/after-pilot-6` merges into `forge`:
`fix/stop-and-sale-click`, `fix/run-ownership`, `fix/covered-browser-window` and
`fix/keep-status-on-error`. Since the tested merge `678bf27`, `forge` changed only
documentation, so the code that merges is the code that was tested.

### Verification

On the merge candidate in a separate worktree, Windows 11, without real dotenv files:

- `ruff format --check .`: 387 files already formatted. `ruff check .`: all checks passed.
  `mypy .`: no issues in 378 source files.
- Full suite, `uv run --locked python -m pytest`: 3759 passed, 202 skipped, 0 failed in
  25 min. The same totals as on `678bf27`.
- `git diff --stat 678bf27` shows only Markdown files.
- PostgreSQL tests on the synthetic cluster (port 55432, `cluster_name` `taskbot_phase1`
  checked before each database), each file on its own new `taskbot_quota_test_*` database,
  dropped afterwards: worker ownership 10 + 18, quota receipts 11, void sale 31, settlement run
  3, settlement 2, app store 29, batch fence 31. All 135 passed.
- **Test isolation (incidental, not a product defect):** the same eight files in one pytest
  call on one shared database gave 48 failed, 87 passed, for example `column "NIK" does not
  exist` on `OPERATOR_99` in `batch_store.py`. The files create tables of the same name in
  different shapes. Each file passes on its own database. Not checked on older commits.
- Golden master, `tests/harness/replay_external.ps1 -Mode golden` into a new folder under
  the Phase 1 verification directory, dotenv loading off: PASS, 7 pairs, 56 business-file
  comparisons, both operator tables and diagnostic signatures. Raw comparison passed for all
  7 cases. Recovery `[2, 0, 1]` to `[3, 1, 0]`, second drain identical. 14 disposable
  databases dropped.
