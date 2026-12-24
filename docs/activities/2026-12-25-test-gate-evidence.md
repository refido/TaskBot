# Independent evidence and offline docs tests, 2026-12-25

[Issue #21](https://github.com/refido/TaskBot/issues/21). Branch `test/independent-replay-offline-docs` from `forge`
`56d81ce`, code at `7e1427d`. Everything ran against the dummy shop and disposable databases on the local test server,
with synthetic customers. TaskBot itself, CI and the dependencies are unchanged.

**Status:** all seven decisions are recorded (DEC-109). **The external golden master stays the blocking gate.** The
recovery cases now have evidence that shares no code with TaskBot or the harness, and the docs page tests need no network.

## The seven decisions

| Question | Decision | What it means now |
| --- | --- | --- |
| [Q4](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-q4--when-should-the-repo-harness-become-the-gate) and [Q6](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-q6--what-evidence-closes-the-harness-gate-decision-in-q4) · When may the repo harness be the gate? | After full parity, independent replay **and** a new approval by the owner | Not yet. [What is still missing](#what-the-repo-harness-still-lacks) |
| [Q5](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-q5--how-should-swagger-assets-be-supplied-offline) · Swagger files offline | Locked files in the test environment, outside the repository | [Done](#swagger-without-a-network) |
| [Q7](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-q7--may-ci-run-the-harness-and-retain-its-artifacts) · CI | The harness stays local and CI keeps no artifacts | Nothing to build. The repository has no CI job |
| [Q8](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-q8--retire-the-7-superseded-fake-browser-cases) · Superseded tests | Keep every test | [Mapping](#superseded-tests-all-kept), none retired |
| [Q9](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-q9--accept-the-fixed-november-clock-or-re-baseline-the-golden-master) · Fixed November clock | Keep it, with the tests of the month boundary | Both ran again, see [Gates](#gates) |
| [Q10](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-q10--accept-partial-evidence-for-journal-order) · Journal order | PARTIAL until it is proven independently | [Proven](#what-the-independent-checker-proves) for the recovery cases |
| [Q11](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-q11--what-to-do-about-the-load-sensitive-100-ms-modal-test) · The 100 ms test | Run it without parallel load. Its deadline stays | [Rule](#the-100-ms-test) |

## Why the old evidence was only partial

Both sides of the recovery comparison read the journal, the receipts and the quota with the harness's own readers. An
error in a reader could therefore hide on both sides. For the order of two journal rows, both sides even shared the
assertions ([T4b](2026-12-01-test-migration-t4b.md#crash-and-recovery)).

Each recovery step now also keeps plain files, and a second program judges them:

| Raw file | Written by | Tells |
| --- | --- | --- |
| Journal before and after the step | A copy of the SQLite file | What had to be delivered, and in which order |
| PostgreSQL's write-ahead log | `pg_waldump` | What was committed, when, and in which transaction |
| The three tables, with each row's place | `psql` | What is stored |
| Bytes at the shop's socket | A tap below the shop's routes and ledger | What was really sold |

[`independent_check.py`](../../tests/harness/independent_check.py) runs as a process of its own with only Python's
standard library. It replays the log over the rows and requires the stored tables as the result. A log line, a request
or a table that it cannot explain is a failure, never a pass.

## What the independent checker proves

| Claim | Meaning |
| --- | --- |
| `evidence_complete` | No gap from the first step to the last, and the log explains every stored row |
| `journal_follows_sales` | One event per sale, in the order in which the shop accepted them |
| `delivery_follows_journal` | Receipts are committed in the journal's order, and nothing overtakes a refused event |
| `receipt_matches_journal` | Key, customer, time to the microsecond, status and table |
| `one_quota_step_per_receipt` | A receipt and one +1 of its own customer are one transaction. No other quota changes, except the monthly reset |
| `nothing_lost_or_left` | An event leaves the journal only when its receipt exists |
| `replay_changes_nothing` | A repeated delivery commits nothing, and every row stays in its place |
| `no_second_sale` | One submission per customer, and a recovery never talks to the shop |
| `final_state` | All 14 columns of each sold customer, and every other row as at the start |

| Case | Side | Trials | Result |
| --- | --- | --- | --- |
| `after_confirm`, `after_commit`, `journal_order` | External archive and repo harness, compared | 3 pairs each | 9 of 9 pairs equal, and all nine claims hold on both sides |
| `replay_sold`: three sales in Firefox while PostgreSQL refuses writes, then one refused customer, a restart, a quiet run, and the old journal file put back | Repo harness | 3 | 3 of 3, all claims hold |
| `replay_seeded`: the same, with the sales written through the journal's own API | Repo harness | 3 | 3 of 3, all claims hold |

The three customers are sold in an order that is neither ascending nor descending, so no other column can give it by
accident. **VERIFIED** for these cases.

### Faults that must be noticed

`independent_mutations` puts one fault at a time into a copy of TaskBot and runs the same case again.

| Fault | Claim that fails |
| --- | --- |
| New events get a lower place in the journal | `journal_follows_sales` |
| Newest event first · by customer number · the refused event is skipped | `delivery_follows_journal` |
| A receipt's time is one microsecond off | `receipt_matches_journal` |
| Receipt committed before the quota · one sale counts as two | `one_quota_step_per_receipt` |
| The journal forgets an event before PostgreSQL has it | `nothing_lost_or_left` |
| A delivery that PostgreSQL already has counts again | `replay_changes_nothing` |
| A recovery opens the shop · a real second sale in Firefox | `no_second_sale` |
| The sale does not become the customer's last sale | `final_state` |
| No fault | None |

All 12 are noticed, and the copy without a fault passes. A second sale needed two faults at once: with only the
repeated queue, TaskBot itself refused it.
`evidence_complete` has no product fault. The 33 tests in
[`test_independent_check.py`](../../tests/unit/test_independent_check.py) falsify the evidence itself instead, 11 of them
by removing or damaging a file.

## What the repo harness still lacks

It cannot replace the external golden master yet:

1. **Four crash cases of the archive have no repo case:** `after_stage`, `before_commit`, `remote_only` and `after_begin`.
2. **The other cases have no independent checker.** Customer routes, the month boundary, interrupted report writes and the two
   finish orders still use the harness's own readers or the archive's assertions.
3. **The archive has no verdict of its own for two journal rows.** The new checker judges its raw files, but the case itself
   comes from the repo.
4. **A new approval by the owner.**

## Swagger without a network

The page that TaskBot serves still loads `swagger-ui-dist` 5.17.14 from the CDN. In the tests, the browser gets those
three files from `%LOCALAPPDATA%\TaskBot\test-assets\swagger-ui-dist-5.17.14`:

```powershell
uv run --locked python tests/harness/swagger_assets.py provision   # once per PC, needs a network
uv run --locked python tests/harness/swagger_assets.py verify      # any time, offline
```

`TASKBOT_TEST_SWAGGER_FOLDER` names another folder. A folder inside the repository is refused. The size and SHA-256 of
each file are in [`swagger_assets.py`](../../tests/harness/swagger_assets.py). They match the npm package, whose published integrity
value was checked too.

| Situation | Result |
| --- | --- |
| Old tests, browser cannot find any outside host | 3 of 3 fail |
| New tests, same browser | 3 of 3 pass, same test IDs and bodies |
| Files missing, one byte changed or one byte longer | Fail, and name the command above. Never a skip or a download |
| Another version, another file of the package, any other host | Refused, and the test fails |
| The page asks for another version than the lock | Fails without a browser |

## Superseded tests, all kept

T2 named these as fully covered by a case with a real page. The question counted seven; the
[T2 note](2026-12-01-test-migration-t2.md) has 12 cases without a **Keep**. All 12 still run.

| Kept case | Also covered by |
| --- | --- |
| `test_customer_type_modal.py::test_continue_button_portal_fallback` | `test_browser_customer_type_selects_then_continues_once[chromium-micro-portal]` |
| `test_customer_type_modal.py::test_repeated_invocation_after_modal_disappears` | The second call in each case of the same browser test |
| `test_dashboard_nib.py::test_nib_tutup_outcome_is_confirmed[initial]` and `[delayed]` | `test_browser_nib_resolves_only_the_live_exact_reminder[chromium-initial-close]` and `[chromium-delayed-close]` |
| `test_customer_data_close_wrapper.py::test_reset_falls_back_to_dashboard_when_nik_input_is_absent` | `test_browser_customer_close_wrapper_keeps_nib_independent[chromium-home]` |
| `test_page_objects.py::test_catat_penjualan_defers_existing_registration_limit_without_clicking` and `test_registration_request_limit_beats_stale_customer_update_modal` | `test_browser_registration_blocker_defers_sale_and_closes_exact_target[chromium]` |
| `test_page_objects.py::test_inline_transaction_blocker_is_a_known_customer_entry_outcome` | `test_browser_inline_blocker_precedes_visible_order_form[chromium]` |
| `test_success_detector.py::test_root_disappearance_only_reports_captcha_stage_completion` | `test_browser_success_detector_observes_captcha_stage_only[chromium-root_hidden]` and `[chromium-detached]` |
| `test_transaction_outcome.py::test_existing_business_rejections_keep_their_kind` (two cases) and `test_stock_empty_modal_is_a_stop_outcome` | `test_browser_sale_blocker_takes_precedence_over_visible_stale_success[chromium-inline-stock]`, `[chromium-inline-quota]` and `[chromium-stock-dialog]` |

## The 100 ms test

`tests/integration/test_cannot_transact.py`, case `chromium-False`, gives a page 100 ms. **Run the test suite with no
harness, build or second suite beside it.** A failure under load counts only after it repeats alone. On 2026-12-25 the
file passed 5 of 5 times alone, 13 tests each.

## Gates

All on `7e1427d`. The commits after it change documents only.

| Check | Result |
| --- | --- |
| **External golden master** | **PASS**, 7 pairs, 56 business files, 8 min 22 s |
| Month boundary, external and repo harness | 3 of 3 pairs equal |
| Recovery, external and repo harness | 9 of 9 pairs equal, see above |
| Archived `remote_only` and `after_begin` | 3 of 3 each. They run without the new checker |
| Harness `api_direct`, `api_parity`, `api_db_settlement`, `api_input_settlement`, `gui_recovery` | PASS |
| PostgreSQL contracts in a scratch profile | 127 passed |
| Whole suite, `pytest tests` | 6,004 passed, 4 skipped, 0 failed. **In more than one session**, see below |
| Test IDs against `56d81ce` | None is missing. 43 are new |
| Ruff format and lint, mypy (489 files), Markdown lint | Clean |

**About the suite.** One session was cut off by the agent's two-hour limit after 2,267 of 6,008 tests, with no failure
of TaskBot. A second session collected the same files in the same order and ran the rest. Five tests of the first session
lacked something in the agent's setup and passed afterwards: two needed `psql` on the `PATH`, and three needed the compiled GUI test
program. The four skips need the Windows right to make symbolic links, as before.

**Not usable:** the old T5 case `review_audit` stops because a test database from 23 December and older test roles are still
on the server. They are not from this work ([Test migration Q12](../plans/2026-11-26-plan-owner-questions-and-answers.md#test-migration-q12--leftover-test-databases)).

## Run it again

Needs Windows, the local test server and Playwright's Firefox. Use a worktree without a dotenv file. Folders must be new.

```powershell
$r = "$env:LOCALAPPDATA/TaskBot/phase1-pg18/verification"
$label = Get-Date -Format yyyyMMddHHmmss
& ./tests/harness/run.ps1 -Case replay_sold -Artifact "$r/replay-sold-$label"
& ./tests/harness/run.ps1 -Case replay_seeded -Artifact "$r/replay-seeded-$label"
& ./tests/harness/run.ps1 -Case independent_mutations -Artifact "$r/faults-$label"
```

Read `raw/verdict.json` in each folder. The commands of the three compared cases are in
[T4b](2026-12-01-test-migration-t4b.md#crash-and-recovery); both sides now write the same `raw` folder.

The witness holds PostgreSQL's log with a temporary replication slot. Without it, a database created or dropped by another
run could recycle a log file before it was read. The slot ends with the witness's session.

## Limits

- The checker trusts SQLite, PostgreSQL, `psql`, `pg_waldump` and the bytes that Windows delivers.
- It has seen one operator and at most three sales in a run. Two operators at once are not covered.
- The archive's own two-row verdict is still missing, as listed above.
