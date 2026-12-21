# Sale-check review flag (DEC-073) · design

Design and implementation of DEC-073 on `refido/sale-check-review-flag`, from
`forge` at `4974a62`. The design below (commit `c2cb6a7`) was approved as
S1 + Q1 + G1 with the 2 s wait. The owner's answers, what was built and the
evidence follow the [recommendation](#recommendation), from
[Owner decisions](#owner-decisions) on.

DEC-073 asks for two things:

- **Diagnostics.** At every `completed` outcome, record the route class
  (receipt, sale page or other) and which dialog or container holds the
  return-home button.
- **A review flag.** A `completed` outcome that is not on the receipt route
  after the first puzzle attempt goes to a review queue instead of counting as
  a plain confirmed sale. The operator keeps running.

Background: F694 (a false first-attempt sale), F695 (the button is accepted on
any page) and F696 (11 of 11 off-receipt sales after a puzzle retry were real)
in [pilot 3](2026-12-09-rekap-shadow-pilot-3.md).

## Trace of the sale path

| Step | Where | What is known |
| --- | --- | --- |
| Outcome | `CekPenjualan.wait_for_transaction_outcome` ([sales_check_page.py](../../src/web_automation/pages/sales_check_page.py)) | Polls every 100 ms for up to 10 s. Returns `TransactionOutcome("completed", evidence="KEMBALI KE HALAMAN UTAMA")` as soon as the button is visible. **The route (`self.page.url`) and the button's element are available here.** The puzzle attempt count is not. |
| Confirmation | `TransactionProcessor._confirm_sale` ([transaction_processor.py](../../src/business_workflow/customer_transaction/transaction_processor.py)) | Holds the outcome and `sale.puzzle.attempts`, the attempt the puzzle was solved on. **This is the only place where both the route and the attempt count are known.** A non-confirmed outcome goes to `_record_unconfirmed_transaction`; a confirmed one to `_finish_confirmed_sale`. |
| Confirmed sale | `_finish_confirmed_sale` | Calls `reporter.checkpoint_confirmed_sale` (journal `confirm`, ready 2), then logs `transaction.outcome` with `url=self.page.url`, clicks the return-home button, and writes the `completed` row. |
| Unconfirmed sale | `_record_unconfirmed_transaction` | Writes an `error` row with `error_label=sale_unconfirmed` and the reason `Transaction outcome unconfirmed: <reason>`. The customer number stays in `_unconfirmed_transaction_niks`, so `process_all_niks` raises `UnconfirmedSaleRequiresReview` and the operator stops (DEC-053). |
| Quota journal | `DatabaseReportSyncer._stage_row` ([report_syncer.py](../../src/database/quota_delivery/report_syncer.py)), `QuotaJournal` ([quota_journal.py](../../src/database/quota_delivery/quota_journal.py)) | A `sale_unconfirmed` row leaves the event open (ready 0) as the documented receipt hold. `upsert_report_payload` refuses to deliver such a row. With deferrals off, `begin` for the next customer calls `require_resolved` and fails while any event is open. |
| Recovery | `python -m src.database.quota_delivery.recover_quota list / confirmed / no-sale` ([recover_quota.py](../../src/database/quota_delivery/recover_quota.py)) | Lists every journal event as `needs receipt check`, `pending delivery` or `confirmed`, with no reason. `confirmed` delivers the quota; `no-sale` deletes the event. |
| Account and run | `account_runner.py`, `run_execution.py` | `UnconfirmedSaleRequiresReview` makes the account `needs_review`; the run gets `status_reason=sale_unconfirmed`. A deferred event fences the operator's next run (`journal_lease_free`). The API and GUI show the run status and reason only, not the row's `error_label`. |

### Can the receipt route appear a moment after the button?

The evidence does not settle it.

- In pilot 2 (F671), all 189 first-attempt sales were already on
  `/merchant/app/sale/struk` at the `transaction.outcome` log. That log reads
  `self.page.url` **after** the journal checkpoint, so a few milliseconds after
  the button was seen, not at the same moment (F707).
- In every off-receipt sale of pilots 2 and 3 (11 after a retry, F694 on the
  first attempt), the observer saw **no** receipt navigation for that customer
  at all. But TaskBot clicked the return-home button at once. A receipt route
  that would have come later was pre-empted by that click, so its absence does
  not show that it would never have come.

So a short bounded wait cannot be proven to remove flags, but it is cheap: on
the normal path the route is already the receipt route when the button shows,
so the wait costs nothing. Only off-receipt completions wait. The design below
waits and records both routes, so pilot 4 answers the question.

## F704 · VERIFIED · The golden-master and worker dummy shops finish a sale on `/submit`, not on the receipt route

The task brief assumed that the dummy shop always shows the receipt route.
It does not:

- `tests/harness/shop.py` answers `POST /submit` with the receipt HTML at
  `/submit`. The golden master's fixture puzzle even requires
  `page.url == origin + "/submit"` (`tests/harness/entry.py`, `FixturePuzzle`).
- `tests/harness/worker_shop.py` does the same without a Rekap ledger. Only
  with `RekapLedger(receipt_route="struk")` does it redirect to
  `/merchant/app/sale/struk?transactionId=…`.

Under the literal rule ("not on the receipt route"), every golden-master and
worker-harness sale is route class `other` on the first puzzle attempt, and
would be flagged. Either the harness shops move the sale to the receipt route,
or the rule flags only the sale page (option G below).

## F705 · VERIFIED · An existing test asserts that a first-attempt sale on the sale page is a plain confirmed sale

`tests/integration/test_rekap_shadow.py::test_sale_without_receipt_route_is_counted_by_puzzle_attempts[1-False]`
runs the Rekap fixture with `receipt_route="none"` (the return-home button on
`/merchant/app/sale`) and `puzzle_attempts=1`, and asserts
`outcome["status"] == "completed"` and `attempt_counts["confirmed"] == 1`.
That is exactly the case DEC-073 now flags. Its expectations must change, which
needs the owner's approval and a case-ID mapping. The `[2-True]` case stays
unchanged (F696).

## F706 · VERIFIED · Holding the quota event while the operator continues needs the deferred journal

With `TASKBOT_QUOTA_DEFERRED_EVENTS=0` (the default), the journal allows one
open event. `QuotaJournal.begin` for the next customer calls
`_require_between_customers` → `require_resolved`, which raises while the held
event is open. So "keep the event open" and "keep running" are compatible only
with the W2 deferred journal (`TASKBOT_QUOTA_DEFERRED_EVENTS=1`), where
`DatabaseReportSyncer.defer` moves the open event into the run's documented
holds and the next `begin` checks `require_exact_holds`. `defer` exists and is
tested but nothing on the sale path calls it yet.

## F707 · VERIFIED · The outcome log reads the route after the quota checkpoint

`_finish_confirmed_sale` calls `checkpoint_confirmed_sale` (a SQLite write)
before `_log_transaction_outcome`, which reads `self.page.url`. The "outcome
route" in pilots 2 and 3 is therefore the route a few milliseconds after the
button was seen. The new diagnostics are read inside the outcome loop instead.

## Design options

### 1 · Status and label

| Option | Row | Reports, API, GUI, `recover_quota list` | Cost |
| --- | --- | --- | --- |
| **S1 (recommended)** | `status=error`, `error_label=sale_unconfirmed`, reason `Transaction outcome unconfirmed: completed_off_receipt_route` | Reports count it as an unconfirmed sale, with the distinct reason in `items.csv`/`items.jsonl` and the run summary's reasons. The API and GUI show the run as `needs_review` with `status_reason=sale_unconfirmed` (as today). `recover_quota list` shows it as `needs receipt check`. | No new status or label anywhere: the OpenAPI document, GUI contract, database status mapping, Rekap shadow counters and batch outcomes already handle `sale_unconfirmed`. |
| S2 | A new `error_label`, for example `sale_review` | Each surface must learn the label: `operator_store` delivery refusal, `report_syncer._stage_row`, the Rekap shadow counters, the run-summary label counts and the batch outcome mapping. | A wider change for the same quota behavior; more places to miss. |
| S3 | A new status such as `completed_review` | New status mapping in `report_payload_records`, analytics, API enums and the GUI. | Largest change; makes a doubtful sale look like a sale. |

S1 matches DEC-073's "instead of counting as a plain confirmed sale": the
customer is an unconfirmed sale with a reason that says why.

### 2 · Quota effect

| Option | Quota | Operator | Risk |
| --- | --- | --- | --- |
| **Q1 (recommended): hold** | The event stays open like `sale_unconfirmed`. The owner settles it with `recover_quota confirmed` (delivers) or `no-sale` (deletes), or Phase 2 settles it later. | **With `TASKBOT_QUOTA_DEFERRED_EVENTS=1`:** the event is deferred, the operator continues, and it stops after **2 flagged customers in a row** (DEC-060's limit). The account ends `needs_review` while a hold remains, and the deferred event fences the operator's next run until it is settled. **With deferrals off (today's default):** the operator stops for review as DEC-053 does today, because the journal cannot hold two events (F706). | The only first-attempt off-receipt completion seen so far was false (F694), so not charging by default is the safe side. Keeping the operator running needs the deferred journal switched on. |
| Q2: count, then void | The sale is delivered as `completed` and flagged in a review list. The owner voids a false one with the void-sale recovery (another worker's task, not merged). | Keeps running with either journal setting. | A false sale charges the customer's quota until voided, which is F694's open correction today. Depends on the void command. |

**DEC-060's "Unverified".** Under Q1 a flagged customer is an Unverified
customer by another trigger: never retried, held, and settled by the end-of-run
Rekap check once Phase 2 is live. When the continuation switch arrives, the
flag joins that path and shares its "2 in a row" stop. Until then, the
deferral above is the only part of DEC-060 it uses.

### 3 · Diagnostics

Extra fields on the existing `transaction.outcome` log event, for every
outcome (`completed` or not). No new log event, so the golden master's stable
fields are unchanged. Allow-listed values only, never a URL, path, query,
transaction ID or text.

| Field | Values | Meaning |
| --- | --- | --- |
| `outcome_route` | `receipt`, `sale_page`, `other`, `not_read` | Route class when the button was first seen. `receipt` is path `/merchant/app/sale/struk` with a `transactionId` key; `sale_page` is path `/merchant/app/sale`; `other` is anything else; `not_read` if the URL could not be read. |
| `outcome_route_settled` | same set | Route class after the bounded wait (below). Equals `outcome_route` when that was `receipt`. |
| `return_home_container` | `dialog`, `page`, `not_read` | `dialog` when the button is inside `[role=dialog]`, `[role=alertdialog]` or a Mantine modal; `page` otherwise. |
| `receipt_wait` | `none`, `le_500ms`, `le_1000ms`, `le_2000ms`, `timeout` | Bucket of how long the route took to become `receipt` during the wait; `none` when no wait was needed. |
| `review_flag` | `none`, `off_receipt_first_attempt` | The flag decision. |

`puzzle_attempts` is already on the report row and the `puzzle_finished`
stage log. The existing `url` field of `transaction.outcome` is left as it is;
changing it is out of scope.

**Bounded wait.** When the button is visible and the route is not `receipt`,
keep polling the route for up to 2 s. If the route becomes `receipt`, the
outcome is an ordinary confirmed sale. The flag uses `outcome_route_settled`.

The approved design said blockers still win during the wait. Review RD73
showed that an alert after the sale (most likely empty stock) could then turn
a real sale, also a retry, into a skip. The coordinator chose option (b) from
the review: blockers and the customer-update dialog win only until the button
is seen; after that only the route is watched. A receipt route gives a plain
sale, an off-route first attempt is held by the route rule, and a retry stays
`completed` (F696). See [Review RD73 fix-up](#review-rd73-fix-up).

### 4 · Flag rule and retries

- Flag when `puzzle.attempts == 1` and `outcome_route_settled != receipt`.
  An attempt count below 1 (never seen) is treated as a first attempt.
- **Retries are unchanged (F696):** `puzzle.attempts >= 2` stays a confirmed
  sale on any route, with the diagnostics recorded.
- A missing diagnostics value (a test double that returns a bare
  `TransactionOutcome`) does not flag. Only the real page object fills the
  route, so existing contract tests keep their meaning.

**Option G (golden master), see F704:**

- **G1 (recommended):** flag `sale_page` and `other`, as DEC-073 says. Move the
  dummy shops' sale result to the receipt route: `shop.py` and the ledger-less
  `worker_shop.py` answer `POST /submit` with `303` to
  `/merchant/app/sale/struk?transactionId=<synthetic>` and serve the same
  receipt HTML there; `FixturePuzzle` accepts that URL. The golden master
  compares ledgers, database rows, the journal and stable log fields, none of
  which carry the URL, so it should stay byte-identical. This must be shown by
  a run.
- **G2:** flag `sale_page` only; `other` is recorded but not flagged. No
  harness change, but a false completion on an unknown route would pass
  unflagged.

### 5 · Tests and harness

- New page-level tests on fake pages: route classes, container, bounded wait
  (receipt arrives at 300 ms; never arrives), the allow-list (a URL with a
  transaction ID never appears in any field).
- New processor tests: first attempt off receipt → held row with the reason,
  journal event open; second attempt off receipt → `completed`; first attempt
  on receipt → `completed`; with deferrals on → next customer runs; two flags in
  a row → stop.
- A new Rekap-fixture case: `receipt_route="none"`, one attempt, flagged and
  the next customer still sold (deferrals on).
- No new golden-master case. The flag is covered by the dummy shop through the
  Rekap fixture.
- Existing test change needing approval: F705.

## Recommendation

S1 + Q1 + G1, with the 2 s bounded wait and the diagnostics above. To keep the
operator running after a flag, the owner turns on
`TASKBOT_QUOTA_DEFERRED_EVENTS=1`; without it a flag stops the operator like
an unconfirmed sale.

## Owner decisions

Recorded by the coordinator on 2026-12-09 and 2026-12-10:

- **Design:** S1 + Q1 + G1, the 2 s bounded wait, and the diagnostics on
  `transaction.outcome`, as in `c2cb6a7`.
- **K1 · both modes.** The owner starts with mode 1 by setting
  `TASKBOT_QUOTA_DEFERRED_EVENTS=1` in their own configuration. The code
  default stays 0. With 0, a held sale stops the operator as DEC-053 does.
- **K2 · tracked dummy shops.** `tests/harness/shop.py`, `worker_shop.py` and
  the fixture puzzle in `entry.py` move a completed sale to
  `/merchant/app/sale/struk`.
- **K3 · F705 mapping.** Approved as in [Test mapping](#test-mapping).
- **K2b · archived golden master.** The staged copies of the archive scripts
  get the same receipt route (see [F708](#f708--verified--the-archived-golden-master-stages-its-own-dummy-shop-which-finishes-a-sale-on-submit)).

## What was built

| Commit | Change |
| --- | --- |
| `3bc9df7` | Diagnostics types and red tests |
| `2efd5f2` | The review flag: sale page, processor, journal deferral, account status |
| `1aac527` | K2: tracked dummy shops land a sale on the receipt route |
| `5c0fa3b` | K2b: staged archive shops do the same |
| `2d8fcc9` | K2b test loads the staged shop under a private module name |
| `14f1273`, `e934f1f` | Review RD73 fix-up: red tests, then the change |

- **Sale page** (`CekPenjualan.wait_for_transaction_outcome`). When the
  return-home button shows, it records the route class and the button's
  container. Off the receipt route it keeps polling the route for up to
  `RECEIPT_ROUTE_WAIT_MS = 2000`, even past `timeout_ms`. Blockers and the
  customer-update dialog win only until the button is seen; during the wait
  only the route is watched (RD73, option b). An unreadable route is not
  waited for. The container is read with a 100 ms timeout. The
  result carries `SaleRouteDiagnostics`, which is left out of
  `TransactionOutcome` equality.
- **Route classes** (`classify_sale_route` in `src/shared/transaction_outcome.py`).
  `receipt` is `/merchant/app/sale/struk` with a non-empty `transactionId`, and
  also the customer-history receipt `/merchant/app/transaction-detail` with
  `receipt=true` and a `transactionId` (F535). That second route was not in the
  design; it is a receipt page with a transaction ID, the Rekap observer already
  counts it as a receipt, and accepting it keeps
  `test_detail_receipt_route_is_still_counted_by_kind` unchanged.
  `sale_page` is `/merchant/app/sale`; everything else is `other`.
- **Rule** (`requires_receipt_review`). Hold when the settled route is not
  `receipt` and the puzzle was solved on attempt 1 (or a count below 1). An
  outcome without diagnostics, as from a test double, is never held.
- **Processor** (`TransactionProcessor._hold_sale_for_review`). Records the
  held sale through the existing unconfirmed path: an `error` row with
  `error_label=sale_unconfirmed` and the reason
  `Transaction outcome unconfirmed: completed_off_receipt_route`, the failure
  artifact and session recovery. It then asks the reporter to defer the hold.
  If that works, the customer joins `review_holds` and the operator continues;
  otherwise it stays unconfirmed and the operator stops. Two held customers in
  a row raise `UnconfirmedSaleRequiresReview`. Any other customer outcome
  resets the count. A held customer is never processed again in the same run.
- **Journal.** `TransactionReporter.defer_review_hold` calls the
  `defer` callback that `DatabaseReportSyncer.prepare_delivery` passes only
  when the journal allows deferrals. The callback defers the documented
  receipt hold (`_awaiting_receipt_event_id`) with W2's `defer`.
- **Account.** A run that ends with `review_holds` is `needs_review`, also
  when it stopped for another reason such as an unusable dashboard, or when
  the session ended with an error after the holds (RD73).
- **Log.** `transaction.outcome` gains `outcome_route`,
  `outcome_route_settled`, `return_home_container`, `receipt_wait` and
  `review_flag` when the sale page recorded them. None of these is a golden
  master stable field. No new log event.

## Turning on mode 1

For the owner. Mode 1 keeps the operator running after a held sale.

1. In your own configuration (not in the repository), set
   `TASKBOT_QUOTA_DEFERRED_EVENTS=1` and restart TaskBot or the API worker.
   The code default stays 0.
2. A held sale shows in the run's `items.csv` as `error` with
   `sale_unconfirmed` and the reason `completed_off_receipt_route`. Its quota
   is not charged. The operator stops after two held sales in a row, and the
   account ends as `needs_review`.
3. A deferred hold fences that operator: its next run does not start (the CLI
   stops before the browser opens; the API worker leaves the run queued) until
   every hold is settled.
4. List open holds with
   `uv run --locked python -m src.database.quota_delivery.recover_quota <operator> list`.
   Each shows as `needs receipt check`.
5. Check each customer in Rekap Penjualan, then settle it with
   `recover_quota <operator> confirmed <event_id> <receipt_time>` (the sale
   happened; the quota is delivered) or `recover_quota <operator> no-sale <event_id>`.
   With several holds, the command settles the one you name and then exits
   with code 3, naming the next open event. Repeat until `list` is empty.

Before going back to a TaskBot version from before the deferred journal, read
[Deferred quota journal](../guides/how-to-use-taskbot.md#deferred-quota-journal).

## Test mapping

| Case ID | Before | After | Approval |
| --- | --- | --- | --- |
| `tests/integration/test_rekap_shadow.py::test_sale_without_receipt_route_is_counted_by_puzzle_attempts[1-False]` | `completed`, 1 confirmed, `receipts_missing["1"] == 1` | `needs_review`; one `error` row with `sale_unconfirmed` and `completed_off_receipt_route`; 0 confirmed, 1 unconfirmed; no missing receipt counted | K3 (F705) |
| `…[2-True]` | unchanged | unchanged (F696) | none needed |

No other existing assertion changed. `test_a_blocker_during_the_wait_still_wins`
was added on this branch and replaced in the RD73 fix-up (option b). New
tests:

| File | Cases | What they cover |
| --- | --- | --- |
| `tests/unit/test_sale_route_review.py` | 51 | Route classes, the rule matrix (attempts × route, and first route × settled route), equality, the log allow-list, the bounded wait on a fake clock (receipt at once, after 300 ms, never, past the outcome timeout, button hidden, unreadable route, the 100 ms container read), blockers (one before the button wins; four alert kinds after the button on the receipt route give a plain sale, on the sale page follow the rule for attempts 1 and 2), and three browser cases on a `.test` host (button in a dialog on the sale page, on the receipt page, receipt pushed after 300 ms) |
| `tests/contract/test_transaction_processor.py` (appended) | 10 | Mode 1: held, sale, held, sale runs to the end with two deferred holds, two deliveries, `needs_review`, the next run fenced, `recover_quota list` and `no-sale` clearing both. Mode 1: two holds in a row stop; a crash after a hold still gives `needs_review`; a held customer queued again is not processed again. Mode 0: one hold stops. Both modes: a retry sale off the receipt route and a receipt reached during the wait are `completed`. The outcome log's diagnostics fields |
| `tests/unit/test_replay_external_receipt_route.py` | 5 | K2b: the patched archive shop answers a sale with a 303 to the receipt route and serves it, refuses another ID, keeps unclear on `/submit`; the patch refuses a missing anchor; it applies to each archive copy on this host |

## F708 · VERIFIED · The archived golden master stages its own dummy shop, which finishes a sale on `/submit`

`tests/harness/replay_external.py` stages each archive's own `shop.py` and
`entry.py` instead of the tracked ones. In `acceptedgold-c3305501` and
`workers-f54735a0` the shop answers a sale with the receipt HTML at `/submit`,
and the gold archive's fixture puzzle asserts
`self.page.url==origin+"/submit"` (`acceptedcrash-c3305501` stages the gold
shop and entry). Under G1, current code flags every archived sale as `other`,
so every replay with a sale would differ from its reference.

K2b adds `patch_sale_receipt_route` to the staging: the staged `shop.py`
answers a completed sale with a 303 to
`/merchant/app/sale/struk?transactionId=fixture-sale-N` and serves the
receipt there for that operator; the staged `entry.py` accepts that route as
well as `/submit`. `patch_worker_archive` applies the shop part again after it
copies the worker shop. The archives are not written. Both the reference and
the current side run the staged scripts, so the comparison stays like for
like. The worker archive's `final-entry.py` is never staged, so it needs no
patch. The unclear case stays on `/submit`.

## Verification

Revision tested: `5c0fa3b` (code; `2d8fcc9` changes one test only), on Windows PowerShell 5.1 with
`PYTHON_DOTENV_DISABLED=1`,
`PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`, a
scratch `LOCALAPPDATA` and `--basetemp` for pytest, and the test cluster on
`127.0.0.1:55432` (found running, not restarted). Evidence folder:
`%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\dec073-review-flag-20261210`.

### Red, then green

`uv run --locked python -m pytest tests/unit/test_sale_route_review.py tests/contract/test_transaction_processor.py -k "route or review_flag or receipt" "tests/integration/test_rekap_shadow.py::test_sale_without_receipt_route_is_counted_by_puzzle_attempts"`

| Revision | Result |
| --- | --- |
| `3bc9df7` (tests and types only) | 16 failed, 27 passed. Every failure is an assertion on missing behavior: no diagnostics on the outcome, no held row (`[False, False, False, False] == [True, False, True, False]`), the operator not stopping, no `outcome_route` log field, and `completed != needs_review` for F705 |
| `2efd5f2` | The five affected files (`test_sale_route_review.py`, `test_transaction_outcome.py`, `test_transaction_confirmation.py`, `test_transaction_processor.py`, `test_rekap_shadow.py`): 165 passed |

### Golden master (archived replay, K2b)

`& ./tests/harness/replay_external.ps1 -Mode <mode> [-Case <case>] -Output "<evidence>\branch-5c0fa3b\<mode>[-<case>]"`
for every mode and case, as in the
[E2 note](2026-12-09-golden-archive-rerecord.md#verification). Each run stages
the archive with the K2b patch and compares the archived reference revision
with the current code.

| Mode | Cases | Exit |
| --- | --- | --- |
| `golden` | (7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures) | 0 |
| `paired`, `month`, `postgres` | | 0, 0, 0 |
| `routes` | `type_nib`, `consent_nib`, `both_nib`, `close`, `both_update`, `unclear`, `stock` | all 0 |
| `persistence` | `jsonl`, `permanent`, `db_once`, `db_always` | all 0 |
| `recovery` | `after_confirm`, `after_commit`, `journal_order`, `remote_only`, `after_begin` | all 0 |
| `workers` | `operator_01_first`, `operator_02_first` | both 0 |

All 22 runs exit 0, so business outputs, report bytes (outside the three log
files) and diagnostic signatures match the references. The patch was in
effect: the staged `shop.py` of the golden and worker runs answers with a 303,
the staged `entry.py` accepts `fixture-sale-`, and the current side's
`application.jsonl` files log 63 `transaction.outcome` events with
`outcome_route: receipt` and `review_flag: none`, and no other class. `routes
unclear` passes too; it failed before DEC-072 (F692).

### Tracked harness cases (`run.ps1`, K2)

Each case ran once on the base (`forge` at `4974a62`, its own worktree) and
once on this branch, into `<evidence>\runps1-2\{base,branch}\<case>`.

| Group | Cases | Base exit | Branch exit |
| --- | --- | --- | --- |
| Pilot | `direct`, `close`, `type_nib`, `consent_nib`, `both_nib`, `both_update`, `unclear`, `stock`, `month`, `jsonl`, `permanent`, `db_once`, `db_always` | all 0 | all 0 |
| Recovery | `after_confirm`, `after_commit`, `journal_order` | all 0 | all 0 |
| Workers | `operator_01_first`, `operator_02_first` | both 0 | both 0 |
| API | the 20 `api_*` cases | not run | all 0 |

`run.ps1 -Compare` takes only an archive-staged reference (it checks
`report-root.json`), so the 13 pilot pairs were compared afterwards with the
`evidence.compare` rules: the same checked fields, then the report inventory
and bytes outside the three log files. Two values differ by run and were
masked on both sides: the random loopback port in the `url` column, and the
`base` or `branch` folder name inside absolute report paths (and in the
`db_always` journal's source path). With those masks, 12 pairs are identical.
In `unclear`, the error column also holds a traceback whose one frame names
the worktree path and line (`transaction_processor.py` line 822 on base, 888
on the branch, because the file grew). Nothing else differs. The archived
replays above compare with a shared staging root and port, and they pass
byte for byte.

### Mutations

Each was applied alone, then
`pytest -x tests/unit/test_sale_route_review.py tests/contract/test_transaction_processor.py -k "route or review_flag or receipt"` ran, and the file was restored.

| ID | Mutation | Killed by |
| --- | --- | --- |
| M1 | First attempt vs retry: `puzzle_attempts < 2` → `< 3` | `test_review_rule_holds_only_a_first_attempt_off_the_receipt_route[sale_page-2-False]` |
| M2 | Receipt vs sale page: the sale page counts as a receipt | `…[sale_page-1-True]` |
| M3 | Allow-list: keep any container value the page returns | `test_unexpected_container_value_is_not_kept` |
| M4 | Allow-list: return the route path instead of `other` | `test_route_class[https://shop.test/merchant/app/sale/struk-other]` |
| M5 | Stop after 3 holds in a row instead of 2 | `test_review_flag_mode_1_two_flags_in_a_row_stop_the_operator` |
| M6 | The count never resets after a normal customer | `test_review_flag_mode_1_flag_sale_flag_keeps_the_operator_running` |
| M7 | Mode 1 never defers (no `defer` callback) | `test_review_flag_mode_1_flag_sale_flag_keeps_the_operator_running` |
| M8 | No bounded wait (`RECEIPT_ROUTE_WAIT_MS = 0`) | `test_receipt_route_after_the_button_settles_within_the_wait` |

All 8 killed.

### Full suite and static checks

`uv run --locked python -m pytest -q -p no:cacheprovider --basetemp <scratch> --junitxml <evidence>\suite\<side>.xml`,
base first, then the branch, with a scratch `LOCALAPPDATA`. The two JUnit
files were compared with `python -m scripts.compare_junit`.

| Run | Result |
| --- | --- |
| Base `4974a62` | 2835 passed, 116 skipped (2951) |
| Branch `abc1fb9` | 27 new failures and errors, all in `tests/integration/test_rekap_shadow.py` at setup: `ImportError: cannot import name 'CARD' from 'shop'` |
| Branch `2d8fcc9` | 2880 passed, 116 skipped, 1 failed (2997; 46 added, none vanished). The failure is `test_rekap_capture.py::test_capture_stops_before_search_on_blocked_list_or_unknown_route[unknown-detail]` (`'login' == 'transaction_detail'`, no merchant request received) |

The first branch run found a test isolation bug in this branch: the K2b test
imported the patched archive shop as the module `shop`, so a later
`worker_shop` import in the same session got the archive module. `2d8fcc9`
loads it under a private module name; the two files together then pass in
that order (34 passed).

The one failure in the second run is a known intermittent one: it passed in
the first branch run and five times alone on `2d8fcc9`, the branch does not
change `scripts/rekap_capture_browser.py` or its test merchant, and the same
failure on `forge` is recorded in the
[P1 CLI note](2026-12-06-parity-p1-cli.md).

`uv run --locked ruff format --check .` and `uv run --locked ruff check .`
pass. `uv run --locked mypy .` finds no issues in 322 source files (one
existing `annotation-unchecked` note in `test_transaction_processor.py`).
`markdownlint-cli2` finds 0 issues in the four changed documents.

## Candidates kept

These were seen during the work and are not raised as findings:

- With several held sales, `recover_quota no-sale` settles one event and then
  exits with code 3, naming the next open event. This is the existing contract
  for several open events. The guide says `list` shows what is still open,
  but not that each settle before the last one ends with code 3.
- The detail receipt route
  (`/merchant/app/transaction-detail?receipt=true&transactionId=…`) counts as
  the receipt route, as Rekap shadow already counts it. No dummy shop lands
  there, so only the unit test covers it.
- The worker archive's `final-entry.py` is not staged by
  `replay_external.py`, so K2b does not patch it.
- The test cluster on `127.0.0.1:55432` was found down after both `run.ps1`
  batches on 2026-12-10 (after about 01:15 and at 03:54:38). The harness stops
  its children with `taskkill /F /T`. A possible cause, not checked, is a
  postmaster whose parent PID (the exited `pg_ctl`) was reused by a harness
  child, so the tree kill also reached it. No server log was found under the
  cluster folder and the Application event log has no PostgreSQL entry.

## Limitations and open questions

- The 2 s wait and the route classes come from the dummy shops. How long the
  real shop takes to move to the receipt route after the return-home button
  shows is unknown. Rekap shadow pilot 4 (with mode 0 or 1, as the owner sets
  it) is the first run that logs `outcome_route`, `return_home_container` and
  `receipt_wait` on the real shop.
- With mode 0 (the code default), the first flagged sale stops the operator
  as DEC-053 does. Mode 1 needs `TASKBOT_QUOTA_DEFERRED_EVENTS` set to exactly
  `1` in the owner's own configuration (`quota_journal.py` checks `== "1"`);
  `2` or `true` stay in mode 0. See [Turning on mode 1](#turning-on-mode-1).
- The API cases were run on the branch only (all exit 0); `api_runner.py` has
  no compare mode.

## Review RD73 fix-up

Review RD73 approved the branch at `f7a391d` with nits. The fix-up is
`14f1273` (red tests) and `e934f1f` (the change), on top of `f7a391d`.

| Item | Change |
| --- | --- |
| 1 · Blockers during the wait | Coordinator decision, option (b): blockers and the customer-update dialog win only until the return-home button is seen. During the wait only the route is watched, so an alert after the sale (for example empty stock) never turns it into a skip. A receipt route gives a plain sale, an off-route first attempt is held by the route rule, and a retry stays `completed` (F696). A blocker before the button still wins, as on `forge`. |
| 2 · Rule reads the settled route | Rule cases with a first route different from the settled one, and a processor case (both modes) where the receipt route came during the wait. |
| 3 · Mode 1 switch value | Limitations and the guide now say exactly `1`; `quota_journal.py` checks `== "1"`. |
| 4 · Holds after a crash | `AccountRunner` reads `review_holds` in `finally`, so a session that ends with an error after a deferred hold gives `needs_review`, not `failed`. |
| 5 · Re-entry guard | Mode 1 test: a held customer queued again is not processed again. |
| 6 · Container read | Small change: the container is read with a 100 ms timeout (`CONTAINER_READ_TIMEOUT_MS`) instead of 500 ms. It is still read on the receipt route, because DEC-073 records the container for every completed outcome. |

### Fix-up red, then green

`pytest tests/unit/test_sale_route_review.py tests/contract/test_transaction_processor.py -k "route or review_flag or receipt or alert or blocker or container"`

| Revision | Result |
| --- | --- |
| `14f1273` (tests only) | 14 failed, 50 passed. All assertion failures: the 12 alert-after-the-button cases return `blocked`, the crash case ends `failed`, the container timeout is 500. The settled-route, slow-receipt, re-entry and blocker-before-the-button cases pass, as they pin current behavior. |
| `e934f1f` | The seven affected files (`test_sale_route_review.py`, `test_transaction_processor.py`, `test_transaction_outcome.py`, `test_replay_external_receipt_route.py`, `test_account_runner.py`, `test_transaction_confirmation.py`, `test_rekap_shadow.py`): 258 passed |

### Mutations (fix-up)

Each was applied alone to `e934f1f`, the selection above ran with `-x`, and the
file was restored. M1–M8 were rerun because the sale-page loop changed.

| ID | Mutation | Killed by |
| --- | --- | --- |
| M1–M8 | As in [Mutations](#mutations) | The same tests as before; all killed |
| R2 | The rule reads `route` instead of `route_settled` (reviewer's mutation) | `test_review_rule_reads_the_settled_route[sale_page-receipt-False]` |
| R4 | A held customer is not skipped on re-entry (reviewer's mutation) | `test_review_flag_mode_1_does_not_process_a_held_customer_again` |
| F1 | Option (b) reverted: a zero-stock alert during the wait wins | `test_an_alert_after_the_button_on_the_receipt_route_is_a_plain_sale[zero_stock_modal]` |
| F2 | A blocker before the button no longer wins | `test_a_blocker_before_the_button_still_wins` |
| F3 | Deferred holds ignored when the session failed | `test_review_flag_mode_1_crash_after_a_hold_still_needs_review` |
| F4 | The container read goes back to 500 ms | `test_the_container_read_is_short` |

All 14 killed.

### Golden master and harness rerun

Revision `e934f1f`, same environment and commands as in
[Verification](#verification); evidence in `<evidence>\fixup-e934f1f`,
`<evidence>\runps1-2\fixup-e934f1f` and `<evidence>\suite\branch-3.*`.

| Check | Result |
| --- | --- |
| `replay_external.ps1`, all 22 modes and cases | All exit 0. `golden`: PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures. The current side logs 63 `transaction.outcome` events, all `outcome_route: receipt` and `review_flag: none` |
| `run.ps1`: 13 pilot, 3 recovery, 2 worker and 20 API cases | All 38 exit 0 |
| Pilot cases against the base artifacts (`runps1-2\base`, `forge` `4974a62`) | Same masks as before. 12 identical; `unclear` differs only in the traceback frame (line 822 on base, 888 here), as before |
| Full suite | 2901 passed, 116 skipped, 0 failed (3017). Against base: 66 added (the 46 from before plus 20 from the fix-up), none vanished, no new skips, no failures |
| `ruff format --check .`, `ruff check .` | Pass |
| `mypy .` | No issues in 322 source files |
| `markdownlint-cli2` | 0 issues in the changed documents |

After the run the test cluster was down. Its `pg_logical/replorigin_checkpoint`
was last written at 03:54:38 (+07), one second before the last `run.ps1`
case (`api_run_all_input`) finished, and the postmaster in `postmaster.pid`
was not running. The same happened after the first `run.ps1` batch. This
fix-up does not change the harness; the cause is not known (see
[Candidates kept](#candidates-kept)).
