# Rekap receipt recording at confirmation (P2)

Package P2 of the
[settlement and continuation plan](../plans/2026-12-06-plan-rekap-settlement-continuation.md#p2--receipt-recording-at-confirmation).
Branch `refido/rekap-p2-receipt`, started from `forge` at `3adb8fc`.
Switch `TASKBOT_REKAP_RECEIPT_CAPTURE`, default `0`. Findings F578–F582.

## Progress

- Done: parser, in-memory recorder, detail link, `attach` helper,
  `CekPenjualan.receipt_location` seam, one processor hook, unit and
  loopback-shop tests, 13 mutations killed, Ruff, mypy, Markdown lint and
  the full-suite comparison with `forge` (F582).
- Left for the coordinator: the account hook that calls `attach` (see
  **Contract**), the strict-module and `.env.example` entries (see
  **Registration request**), owner gate 2 review of the retention and
  redaction below, and the owner decision on F580.
- Review RQ2 (approve with nits) addressed on the same branch: F580 widened,
  `clear()` tested, stale detection covers receipts whose record was not
  kept, Contract extended, crash cases and a strict-xfail F580 pin added
  (see "Review RQ2 follow-up" under F582).
- Not run: the external golden master. It needs the PostgreSQL test
  cluster, which this task does not own.

## What it does

When the customer loop has observed a confirmed sale, and before
`_finish_confirmed_sale` presses KEMBALI KE HALAMAN UTAMA, the processor calls
the optional `rekap_receipt` callback once. The callback is a
`ReceiptRecorder` from
`src/business_workflow/operator_run/rekap_receipt.py`. It:

1. Returns at once unless the outcome is `completed` with the evidence
   `CONFIRMATION_EVIDENCE` (`KEMBALI KE HALAMAN UTAMA`). The customer-update
   result shares the home button but is an `unknown` outcome, so it is never
   read.
2. Reads the current quota-journal event through W2's
   `shadow_active_event_id`.
3. Reads `CekPenjualan.receipt_location()`, which returns Playwright's cached
   `Page.url`. Nothing is sent to the browser: no request, click, wait or
   evaluation. The call runs on the main flow, never inside a Playwright
   event handler (DEC-057, F529).
4. Parses the URL with `parse_receipt_url`. It requires the shop's document
   origin from W1's `shop_origins`, the exact detail path, `receipt=true`, one
   canonical UUID `transactionId`, no duplicate or unknown query keys, and
   either no date keys (current day) or both `startDate` and `endDate` (past
   day, F535). Date values are not kept. Every other shape returns a fixed
   reason code.
5. Remembers every parsed receipt UUID for this run, whether or not a record
   is kept, and marks a UUID seen before as `stale_receipt`. A receipt still
   on screen from a sale whose record was `event_unavailable` or
   `capacity_exceeded` is therefore never attributed to the next event.
6. Without a valid event UUID, keeps no record and counts
   `event_unavailable`. At `MAX_CAPTURES` records, counts
   `capacity_exceeded`.
7. Otherwise keeps a `ReceiptCapture(event_id, attempt_started_at, observed_at (WIB),
   reason, route, transaction_id)` in memory.

`link(capture, detail_transaction)` joins a capture to one Rekap detail
transaction by the detail's `transactionId` UUID. It returns `linked`,
`conflict` (both valid, different), `unlinked` (no valid detail UUID) or
`absent` (no usable capture). It never reads `transactionIdUnique`.

With the switch off, `attach` returns `None` and leaves the processor's class
default `rekap_receipt = None`. The hook is then a single `is not None` test,
and the processor makes the same calls in the same order as before.

## Contract

For the integration owner (account hook) and P1 (settlement engine).

```python
# In AccountRunner, after the processor is built (same place as the W1 shadow hook):
recorder = rekap_receipt.attach(processor, self.report_syncer, config.url_application)
# ... processor.process_all_niks() ...
# P1, during in-run settlement, for each journal event:
capture = recorder.capture_for(event_id) if recorder is not None else None
receipt = rekap_receipt.link(capture, detail_transaction)  # "linked" | "conflict" | "unlinked" | "absent"
# In the account run's finally, after settlement has read every capture:
recorder.clear()
```

- `attach(processor, syncer, shop_url) -> ReceiptRecorder | None` reads the
  switch itself, so the account hook may call it unconditionally. A failure
  returns `None` and leaves the processor unchanged.
- `ReceiptRecorder.capture_for(event_id) -> ReceiptCapture | None` returns the
  single record for the event, a record with reason `duplicate_event` and no
  ID when there are two, or `None`.
- `ReceiptRecorder.counts() -> dict[str, int]` gives aggregate reason counts.
  They are the only values safe for logs, summaries and the shadow artifact.
- `ReceiptCapture.captured` is true only for reason `captured` with an ID.
- **Lifetime.** Call `capture_for` before `clear()`, and call `clear()` in
  the account run's `finally`. That covers normal completion, the
  `UnconfirmedSaleRequiresReview` path and an unexpected exception
  (`account_runner.py`, the `try` around `process_all_niks` and its
  `except` blocks). In-run settlement runs inside that window.
  `counts()` holds aggregates only and survives `clear()`, so the run can
  log or summarize it afterwards.
- **Event cross-check.** `capture.attempt_started_at` is the `started_at`
  the processor passes to the reporter, and the journal payload's
  `started_at` comes from the same `reporter.start_item` call
  (`transaction_report_coordinator.py`). P1 can compare the two before it
  trusts a capture for an event.
- **One event per customer.** `QuotaJournal.begin` runs once in
  `start_item`, so all attempts of one customer share one event. Retries
  never reach the confirmed branch twice, so `duplicate_event` cannot come
  from retries today. It signals a wiring fault.
- **Attribution.** `linked` alone is not attribution (F581). It is one input
  to the decision table, next to the exact search and the detail match.
- Mapping to the plan's **Receipt** column: `linked` → `Linked` when P1's claim
  check finds the canonical ID unclaimed or claimed by this event;
  `conflict` → `Conflict`; `unlinked` → `Unlinked`; `absent` → `Absent`.
  A `stale_receipt`, `duplicate_event` or `foreign_origin` record is
  `absent` for `link`. P1 may choose to treat `duplicate_event` and
  `foreign_origin` as `Conflict`. That choice belongs to the decision table
  owner.
- P1 owns journal persistence and the cross-run claim. P2 never writes the
  receipt UUID anywhere.

The loopback test `tests/integration/test_rekap_receipt_capture.py` wires
`attach` through the processor factory with a stand-in for W2's syncer. That
is the shape the account hook needs.

## Registration request

- `pyproject.toml` strict-module list: add
  `src.business_workflow.operator_run.rekap_receipt`. It passes
  `uv run --locked mypy --strict src/business_workflow/operator_run/rekap_receipt.py --follow-imports=silent`.
- `.env.example`: add `TASKBOT_REKAP_RECEIPT_CAPTURE=0` next to
  `TASKBOT_REKAP_SHADOW`, with the comment “Private receipt recording at sale
  confirmation (P2). Requires owner gate 2.”

## Retention and redaction (owner gate 2)

- **What is kept.** The receipt's `transactionId` UUID, in canonical lower
  case, with the journal event UUID, the attempt start time, the observation
  time and the route shape. Not kept: the full URL, date keys, the customer
  number, the name, the detail receipt number.
- **Where.** Only in the `ReceiptRecorder` object in process memory, for the
  account run: the kept records, and a set of parsed receipt UUIDs used for
  stale detection (at most `MAX_SEEN_RECEIPTS`, 1,024). P2 writes it to no file, database, log, run summary, API
  response, shadow artifact, document or message. `ReceiptCapture` hides the
  ID from `repr`, and `ReceiptRecorder.__repr__` shows only a count.
- **How long.** Until `clear()`, which empties the records and the seen set,
  or the end of the process. Aggregate `counts()` survive `clear()`. A crash or
  force-kill loses it. The receipt is then `Absent`, which only removes
  corroboration: row 11 accepts `Absent`, and no row turns `Absent` into a
  no-sale verdict.
- **Bound.** At most `MAX_CAPTURES` (512) records per recorder. More count
  as `capacity_exceeded` without an ID.
- **Durable form (P1, not built here).** If the claim must survive restarts,
  the plan proposes a keyed fingerprint of the canonical ID in the settlement
  store, with an owner-approved key and retention horizon. The owner decides
  this at gate 2.
- **Existing exposure.** The full receipt URL already reaches the
  application JSON log, and in two failure cases the CSV and JSONL report
  rows (F580). P2 does not change either.

## F578 — VERIFIED — The confirmation receipt is recorded before returning home

On the loopback worker shop with a Rekap ledger, the real `AccountRunner` and
`TransactionProcessor` sold one customer with the switch on. The recorder
kept exactly one `captured` record for the stand-in journal event. Its UUID
equalled the independent ledger's sale `transaction_id`, and the route was
`current_day`. `link` joined it to that sale's detail transaction as
`linked`. After the capture the loop still posted `/home` through the
receipt's home button. No Rekap read happened, and the shop saw one login,
lookup and submit.

Unit tests cover the processor order (`receipt`, `checkpoint`, `return_home`,
`complete`) and show that the sale page was asked only for
`wait_for_transaction_outcome` and `receipt_location`. They also check that
`CekPenjualan.receipt_location` makes no call on the Playwright page object,
and they cover both date-route shapes, upper-case UUIDs, stale and duplicate
records and a missing or invalid event.

Tests: `tests/unit/test_rekap_receipt.py`,
`tests/integration/test_rekap_receipt_capture.py::test_confirmed_sale_records_its_receipt_before_returning_home`.

## F579 — VERIFIED — Recording is passive and the switch-off path is unchanged

- The same one-customer sale with the switch on and off produced the same
  outcome, the same shop events, the same ordered list of browser requests
  (method and path, recorded by a context route) and the same report file
  names. The non-GET count was equal.
- An unconfirmed sale (`unconfirmed_present`) recorded nothing.
- A recorder raising `RuntimeError`, `ValueError` or `GeneratorExit` left the
  confirmed sale complete, checkpointed and reported, with the dashboard URL.
  `KeyboardInterrupt` passes through, as in W1's `contained`.
- With the switch off, `attach` installs nothing and the processor never
  calls `_record_rekap_receipt`. The sale page sees only
  `wait_for_transaction_outcome`.
- Every new public output of both loopback runs is free of the receipt UUID
  in lower and upper case: report files, the account logger and the outcome
  dictionary. Application log records are free of it too, apart from the
  existing F580 record.

## F580 — VERIFIED — The existing outcome log already carries the receipt URL

This is pre-existing on `forge` `3adb8fc` and is not P2 behavior. The
receipt URL, including `transactionId=<uuid>`, reaches public output on
three paths. All of them pass through `sanitize_text` in
`src/shared/privacy.py`, which does not redact that query key.

1. **Application JSON log, every confirmed sale.**
   `TransactionRecords._log_transaction_outcome`
   (`transaction_records.py`, `url=self.page.url`) runs in
   `_finish_confirmed_sale` before `_return_to_dashboard`, while the page is
   still on the receipt. The logger patcher applies `sanitize_log_value`,
   which leaves the URL intact. `configure_logging` adds the JSON sinks with
   `serialize=True`, so the bound `url` is kept for `LOG_RETENTION`
   (default 30 days). The text log format does not include it. The
   loopback test shows exactly one such record per sale with the switch
   **off**.
2. **Report rows, when return home and recovery fail.**
   `reporter.complete(url=self.page.url)` in `_finish_confirmed_sale`
   (`transaction_processor.py`, after `_return_to_dashboard`) writes the
   receipt URL to the CSV and JSONL `url` column if the page is still on the
   receipt. `file_writer.py` applies only `sanitize_text` to that column.
3. **Error rows, when an unconfirmed result is read after the page moved to
   the receipt route.** For example `confirmation_timeout` with the URL
   changed but the home button not yet visible:
   `_record_unconfirmed_transaction` logs the outcome and puts
   `url=self.page.url` in the error row. `record_retry` also uses
   `sanitize_text`.

The database payload excludes `url`, so the database is not affected.
Paths 2 and 3 were found by Review RQ2 through code reading and are not
reproduced by a test here.

**Proposed minimal fix, for the owner to approve (not implemented).** It
covers logs, report rows and workflow events, because all of them use
`sanitize_text`. In `src/shared/privacy.py`, add
`_RECEIPT_QUERY_PATTERN = re.compile(r"(?i)([?&]transactionId=)[^&#\s]*")`.
Inside the existing `if ":" in text or "=" in text:` block of
`sanitize_text`, add `text = _RECEIPT_QUERY_PATTERN.sub(r"\1<redacted>", text)`.
Switch-off output changes only for strings carrying a `transactionId=` query.
A narrower alternative strips the query only in `_log_transaction_outcome`.
It leaves paths 2 and 3 open.

**Pin.**
`test_outcome_log_carries_no_receipt_id_with_the_switch_off` asserts that no
application log record carries the receipt UUID. It is marked
`xfail(strict=True, raises=AssertionError)` with reason F580. A vanished
outcome record raises `RuntimeError` and fails for real. With the proposed
redaction applied temporarily, the test reported `XPASS(strict)` and failed,
so a fix is noticed. On approval, remove the marker and the
`PREEXISTING_OUTCOME_LOG` exemption in `assert_private`.

## F581 — UNVERIFIED — The real confirmation URL and its join

The loopback shop redirects a sale to the detail route with `receipt=true`
and the detail's own `transactionId`. The real shop has not been observed
after a **new** sale. The owner's capture (F535) saw a historical receipt,
and W1's observer (F538) counts navigations without identity. Open points
for the pilot:

- whether the page URL at confirmation is the receipt route at all;
- whether its `transactionId` equals the detail `transactionId` (the
  hypothesis `link` encodes), and not `transactionIdUnique`;
- whether the URL carries other query keys. The parser fails closed on
  them (`unexpected_key`), so the pilot should report `counts()` only.

Until the owner verifies the join, P1 must not treat `linked` as sufficient on
its own. Row 11 still requires the unique exact search and detail match.

## F582 — VERIFIED — Verification

Tested revision: the branch head reported to the coordinator.

Test-first: `tests/unit/test_rekap_receipt.py` failed at collection on
`3adb8fc` with only the test file added, with `ImportError: cannot import name 'rekap_receipt'`.
After the implementation, 71 unit cases passed. The loopback test then failed
twice on test assertions (the dummy shop posts `/home`, and the run
directory names differ), which were corrected. It also found F580.

Mutations, each applied alone and reverted with `git checkout`, all killed:

| Mutation | Killed by |
| --- | --- |
| M1 accept the customer-update and other non-sale outcomes | `test_recorder_ignores_every_outcome_except_a_confirmed_sale` (4 cases) |
| M2 record after `_finish_confirmed_sale` (after navigation) | `test_processor_records_the_receipt_before_returning_home` |
| M3 reuse a previous attempt's receipt | `test_recorder_rejects_a_receipt_seen_by_an_earlier_attempt`, `..._in_another_spelling` |
| M4 link by `transactionIdUnique` (conflate the IDs) | three `test_link_*` cases |
| M5 show the ID in `repr` | `test_capture_repr_and_counts_never_show_the_receipt_id` |
| M6 log the raw URL from the recorder | `test_confirmed_sale_records_its_receipt_before_returning_home` (application log sink) |
| M7 ignore the switch in `attach` | `test_attach_does_nothing_with_the_switch_off` |
| M8 drop the processor's containment | `test_processor_completes_the_sale_when_recording_fails` (3 cases) |
| M9 accept a foreign origin | `test_parser_rejects_unknown_shapes` (3 origin cases) |
| M10 accept duplicate query keys | `test_parser_rejects_unknown_shapes` (2 cases) |
| M11 accept non-canonical UUID spellings | 4 parser cases |
| M12 keep an ID without a valid event | `test_recorder_keeps_no_id_without_a_current_event` and 3 more |
| M13 accept a lone date key | `test_parser_rejects_unknown_shapes` (3 cases) |
| M14 `clear()` keeps the seen set (Review RQ2 MB) | `test_clear_forgets_seen_receipts_and_keeps_aggregate_counts` |
| M15 remember only kept receipts | `test_stale_detection_covers_a_receipt_whose_earlier_record_was_not_kept` (2 cases) and 3 more |
| M16 unbounded seen set | `test_seen_receipts_are_bounded` |

Commands, run with `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`,
`PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright` and a
scratch `--basetemp`:

```powershell
uv run --locked python -m pytest tests/unit/test_rekap_receipt.py tests/integration/test_rekap_receipt_capture.py -q
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm exec --offline -- markdownlint-cli2 docs/activities/2026-12-06-rekap-receipt-recording.md docs/plans/2026-11-23-findings.md
uv run --locked python -m scripts.compare_junit forge.xml branch.xml
```

Results are in the section below.

### Results

- Focused: 71 unit and 4 loopback cases passed. Existing processor, page and
  Rekap hook tests (335 cases including the new unit file) passed.
- `ruff format --check .`: 385 files already formatted. `ruff check .`: all
  checks passed. `mypy .`: no issues in 379 source files. The new module also
  passes `mypy --strict`. Markdown lint: 0 issues in the note and the
  findings index.
- Full default suite, run serially without PostgreSQL. Branch: 2,065 passed
  and 109 skipped. `forge` `3adb8fc` in a detached scratch worktree: 1,989
  passed, 109 skipped and 1 failed.
- `scripts.compare_junit forge.xml branch.xml`: no new failures, no vanished
  IDs and no new skips. It added 75 IDs, all from
  `test_rekap_receipt` and `test_rekap_receipt_capture`. One ID changed
  status: the baseline failure
  `test_api_http::test_swagger_ui_opens_and_shows_authorize[chromium]` failed
  with `net::ERR_UNSAFE_PORT` because the OS assigned port 10080, which the
  browser blocks. It passed on the branch. It is environmental and unrelated
  to P2.

### Review RQ2 follow-up

Review RQ2 approved `9605c1b` with nits. Changes on the same branch:

- Nit 2: `test_clear_forgets_seen_receipts_and_keeps_aggregate_counts` records
  the same UUID again after `clear()` and expects `captured`. It kills M14,
  the reviewer's surviving mutation MB.
- Nit 3: the recorder now reads and parses the page before the event and
  capacity checks, and remembers every parsed UUID in a set bounded by
  `MAX_SEEN_RECEIPTS`. The new test failed for both `event_unavailable`
  and `capacity_exceeded` before the change. M15 and M16 cover it. An event
  lookup that raises still counts `capture_failed` without reading the page.
  That case remains a gap, and it is harmless because `link` shows
  `conflict` against the wrong detail.
- Nit 4: Contract extended (lifetime, event cross-check, one event per
  customer, attribution).
- Nit 5: `test_a_restart_after_capture_leaves_the_receipt_absent` and
  `test_a_crash_before_capture_leaves_the_receipt_absent` name the plan's
  crash cases.
- Nit 6: the F580 pin is now a strict xfail on the "no receipt ID in logs"
  assertion (see F580).
- Finding 1: F580 now lists both report-row paths and the proposed fix.

Results after the follow-up: 77 unit and 3 loopback cases passed, and the
pin was reported as xfail. Mutations M1 to M16 were all killed on the new
head. Ruff format, Ruff check, mypy and Markdown lint are clean. Only P2's
own module and tests changed, so the full suite was not rerun.

## Open questions

- **F580:** approve the proposed `sanitize_text` redaction of
  `transactionId=` queries (logs and report rows), the narrower log-only
  change, or neither. Either change alters switch-off output.
- **Gate 2:** approve in-memory retention as above, or ask P1 for a durable
  keyed fingerprint with a stated key and horizon.
- **Operator API Q22** (manual no-sale corrections) does not affect P2.
  Nothing here depends on its answer.
- The pilot should report `ReceiptRecorder.counts()` only, which needs the
  account hook. W1's `receipts.by_attempt` stays identity-free.
