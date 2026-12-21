# Rekap pilot 5 and the Phase 2 integration

Branch `refido/rekap-p2-integration`, based on local `forge` at `687ff47`.

## Progress

- Done. Read the pilot 5 evidence as aggregates and found where the reader stops.
- Done. Merged P1, P4, P3, P2, then P5b, which contains P5.
- Done. Fixed the reader and the differences between the branches and current Forge.
- Open. Pilot 6 has to show that the fixed reader compares sales in the real shop.

## F748 · VERIFIED · Pilot 5 read Rekap once, then failed leaving the report

The run of 2026-12-14 confirmed 200 sales on two operators, with no unconfirmed
sale. The comparison stopped with `unexpected_route` for both, and so did the run
of 2026-12-12. All four operator blocks agree:

| Field | Value |
| --- | --- |
| `intended_dashboard_seen`, `intended_dashboard_status_class` | `True`, `2xx` |
| `goto_navigations`, `dashboard_status_class` | all zero, none |
| `failed_step`, `goto_error_category` | `dashboard`, `ns_binding_aborted` |
| First refused reader navigation | `same_origin_other`, reader main frame, `drain` |

`intended_dashboard_*` keeps the first dashboard read. `goto_navigations` and
`dashboard_status_class` restart with every goto. Together they show a second
goto. `failed_step` keeps the first step that failed, so the first dashboard, the
report tile, the summary and the report list had all been read before it. The
reader then left the live report page for the second summary. That page started its
own navigation to a shop page outside the allow-list, which cancelled the goto.
Which page it was is not recorded.

## F749 · PARTIAL · The reader opens each dashboard in a blank tab

`BrowserReader` now replaces a tab that has already shown the shop before it opens
the dashboard again, and closes the old one without running its unload handlers.
There is one reader tab at a time, in the same context and session, and the shadow
never logs in again (DEC-078). The guard refuses late requests from the old tab
because they no longer come from the reader. If an old tab does not close, the read
goes on, `reader_tab_close_failed` is reported and the account's context teardown
closes the tab.

`test_report_page_that_navigates_when_left_cannot_stop_the_comparison` reproduced
`unexpected_route`, `ns_binding_aborted`, `same_origin_other` and `drain` on the
fake shop before the fix, and compares the sale after it. The fake shop routed the
second dashboard document, and the real shop did not. Only pilot 6 can confirm the
fix in the shop.

## F750 · VERIFIED · Receipt recording accepts the sale receipt route

P2 accepted a receipt only on the transaction-detail route. The receipts in pilots
1, 2 and 5 used `/merchant/app/sale/struk` with one `transactionId` (F651), so P2 would
have recorded none. It now accepts that route and no other key on it.

## F751 · VERIFIED · Forge's manual holds survive the merge

- A batch with an unsettled manual hold still refuses deletion with
  `batch_has_held_sale` and never expires, with settlement off and without migration
  007 (DEC-080). A Rekap `held` item is protected as well.
- The worker still reports `sale_unconfirmed` for a mode 1 hold (DEC-077).
- P5's copy of P1's reason codes lacked the five DEC-062 codes and kept a retired
  one, so it would have refused those settlements. P4's vocabulary lacked the three
  RS4 reader-tab codes.
- `GET /v1/rekap-holds` has the terminal command `runs holds`. The GUI hold card
  sits on the redesigned Dashboard and on Runs.

## F752 · VERIFIED · The merged Phase 2 code was not connected to a run

All the switches default to off. At the merge a run called none of it. The
[connection work](2026-12-14-rekap-connect.md) closed these points:

- Nothing called `rekap_receipt.attach` or the settlement engine at the end of a run.
- `scripts.rekap_reconcile` refused to start, because run state, local sale history, the
  engine factory and the policy were missing.
- Closed by [F759](2026-12-14-rekap-connect.md): `recover_quota` settles a batch item in
  state `held`.
- Closed by F757: a customer settled as not sold queues again by status (DEC-083).

Keep the Phase 2 switches off until a pilot has compared sales and the owner has approved
the matching limits.

## F753 · VERIFIED · What the two unclear skip statuses mean

The report rows of October to December 2026 were read as counts, with digits masked.

| `STATUS_CODE_DESCRIPTION` | Skip type | Rows | Cause |
| --- | --- | --- | --- |
| `Transaction skipped` | `nik_mismatch` | 35 | The shop showed the customer number mismatch dialog and TaskBot could not continue past it. It is also the fallback for any skip type without its own description, and no other type used it. |
| `Unable to perform transaction` | `cannot_transact` | 6 | The shop's general refusal dialog. TaskBot saved only the label `Nama Pelanggan` as the reason, so the shop's real reason is unknown. |

`Transaction skipped` shows no permanent problem with the customer, but the owner later
blocked it as well (DEC-083). The conclusion for `Unable to perform transaction` is corrected in
[F756](2026-12-14-rekap-queue-rule.md#f756--verified--unable-to-perform-transaction-can-mean-a-deceased-customer):
it can mean a deceased customer, and the reason text was already fixed.

## F754 · VERIFIED · Retention could expire a batch with an unpublished hold

Agent B found this with a PostgreSQL probe. With settlement on, an interrupted run can leave an item whose Unverified hold is not published yet. Deleting that batch was refused, but retention after 90 days still expired it, and settlement then had nothing to rebuild. `apply_retention` now uses the same rule as the delete when `TASKBOT_REKAP_SETTLEMENT=1`. With the switch off nothing changes.

## F755 · PARTIAL · Browser timing in the fake-shop tests

Two things stay open. Neither is hidden by a changed assertion.

- **The `test_interrupting_*` cases can still fail under load.** They test the old tab reuse, which only the test probe uses (`legacy_reuse`). In 30 loaded invocations (60 cases), 9 cases failed on `goto_error_detach_hint`: Firefox reported the cancelled page in the other order. Agent B also saw the POST navigation arrive after the 500 ms wait. Both cases already failed on `forge` before this merge (2 of 2 runs). The classification itself has its own unit tests in `test_rekap_rs3_goto_diagnostics.py`.
- **One browser case appears to have hung once.** `test_operator_beforeunload_cannot_interrupt_the_reader[interrupt_get]` failed once, about 140 seconds after its sale and without a shadow record. The assertion text was not kept, so the cause is unknown. It did not return in more than 50 later runs of the same case, most of them under load. Opening and closing a browser tab has no time limit in Playwright, so a hang there would delay the next customer, not change a sale.

## Test mapping

| Test on its branch | Change | Reason |
| --- | --- | --- |
| `test_vocabulary_is_a_copy_of_p1s_settlement_engine` | 26 codes become 30 | P1's DEC-062 codes |
| `test_p1s_command_and_port_fit_the_adapter` | `account_scope` and `claim` removed | DEC-062 removed both fields |
| `test_rekap_settlement_postgres.py` | Import path | Forge moved the module |
| `test_rekap_batch_fence_postgres.py` | `None` checks, `pgcode` instead of the error class | `mypy` |
| `test_confirmed_sale_records_its_receipt_before_returning_home` | Route `current_day` becomes `sale` | F750; the fake shop now opens the sale receipt route |
| `test_outcome_log_carries_no_receipt_id_with_the_switch_off` | Strict `xfail` marker removed | The `transactionId` redaction (F601) closed F580 |
| `test_command_table_covers_every_schema_operation` (Forge) | 36 operations become 37, one command row added | New route |

No assertion was removed.

The two `test_interrupting_*_navigation_*` cases failed on unchanged Forge on this
machine too, alone and repeated, because the fake shop answered the dashboard before
the page's own navigation began. The fake shop now waits 0.3 s before it answers in
every interrupt mode. Their assertions are unchanged, and three repeats passed.
