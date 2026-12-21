# TaskBot modernization plan

- **Phases 1–5 are complete for the local dummy-shop scope.** On November 25 the owner confirmed that the revised operator guide is clear. [Owner acceptance, F125](../activities/2026-11-25-operator-quick-guide.md#f125--verified--the-owner-accepted-the-revised-guide) · [Phase 5 technical checks](../activities/2026-11-24-phase-5-reader-guide.md)
- **Current decisions.** The owner approved the six DB1 queue orders for the read-only preview and the R4 database move. The owner approved the R5 reporting move after the post-commit recovery comparison. [Database plan](2026-11-25-plan-database-customer-selection.md) · [Project structure plan](2026-11-25-plan-project-structure.md)
- **Still open.** Customer selection, schema and index changes, new interfaces, compatibility with outside tools and deployment measurements belong to future work.
- **Status.** The owner approved the recovery scope and terminology. Two individual attempts await a later read-only Rekap Penjualan lookup using each operator’s own records. [Owner decisions](2026-11-26-plan-owner-questions-and-answers.md)
- **Owner questions are in one file.** Every question and confirmation of all plans moved to [Owner questions and answers](2026-11-26-plan-owner-questions-and-answers.md). [Task doc](../activities/2026-11-26-centralize-owner-questions.md)
- **Findings are indexed separately.** Every F-number is listed once in [Findings](2026-11-23-findings.md) with the tier its evidence supports and a link to the note that defines it. New finding analysis goes to an activity note and the index, not to this plan.
- **Decisions are numbered and append-only** in [Decisions](2026-11-23-decisions.md). This plan holds design, phases and gates only.
- **Evidence lives in activity notes.** The recorded command output that used to sit in five appendices was moved verbatim on 2026-12-01; see [Evidence](#evidence).

## Waiting on the owner

### Not finished

- **Phase QR · Make quota recovery easier to verify:** implemented on 2026-12-02 and merged into `forge`. [Phase QR evidence](../activities/2026-12-02-phase-qr-recovery-command.md) · [Acceptance gates](#4-phases-and-acceptance-gates)
- Operator 2's open quota event `b13ecd89…` still needs the shop receipt check, then `operator_02 confirmed` or `operator_02 no-sale`. [Recovery guide](../activities/2026-11-23-quota-crash-recovery.md#what-to-do-after-an-interruption)

- Production version, live schema, independently verified live sale outcomes and production peak memory remain **UNVERIFIED** (Q1).
- Customer selection from the database: six DB1 queues passed locally. The owner approved the orders. Independent replay remains pending. [Database plan](2026-11-25-plan-database-customer-selection.md#waiting-on-the-owner)
- Restructuring into one folder per service: R0–R7 approved and merged into `forge`, with strict typing for all of `web_automation` except the precheck observer; R8 is approved and merged, with a [follow-up plan](2026-11-27-plan-split-process-single-nik.md) for `process_single_nik`; R9 (the read-only API) is merged and its owner review is still open; R10 finished on 2026-12-08 (DEC-069). [Project structure plan](2026-11-25-plan-project-structure.md#waiting-on-the-owner)
- Pinned tools and CI are approved for later but not planned yet (Q5).
- A test plan is wanted after the restructuring: list every test a move broke and fix them in their own phase (Q7).

### Questions

Every question for this plan, with its suggested and owner answers, is in [Owner questions and answers](2026-11-26-plan-owner-questions-and-answers.md#modernization-plan-questions). Modernization Q1–Q13 have answers. For Q12–Q13 the matching rules are settled and the two individual outcomes remain unverified. Q2–Q5 are confirmed closed. Q11 was applied in structure Phase R1 ([F164](../activities/2026-11-26-structure-r1-safety-rails.md#f164--verified--ruff-no-longer-checks-the-docs-folder)).

### Confirmations

Open and confirmed decisions are in [Owner questions and answers · Confirmations](2026-11-26-plan-owner-questions-and-answers.md#confirmations). The owner confirmed the recovery scope and closure of Q2–Q5.

## Questions and answers

Moved on 2026-11-26 to [Owner questions and answers](2026-11-26-plan-owner-questions-and-answers.md#modernization-plan-questions), word for word. A question number in this plan, such as Q9, is the same number in that file.

## Earlier phase results

Phase 1 established the baseline, Phase 2 clarified retry reporting, and Phase 3 separated operator SQL from database connections. Phase 4 reduced the median time to produce a 1,036-row report by 31.2% with masking on and 41.5% with it off. Seven paired runs matched on all 56 business files, both operator tables and the receipts. The whole-shop time ranges overlapped. [Phase 1 evidence](../activities/2026-11-23-phase-1-behavior-baseline.md#12-phase-1-acceptance) · [Phase 2 evidence](../activities/2026-11-23-phase-2-reporting.md) · [Phase 3 evidence](../activities/2026-11-24-phase-3-customer-input-and-quota.md) · [Phase 4 measurements and diagnostic results](../activities/2026-11-24-phase-4-reporting-performance.md)

**Original audit scope.** Branch `modernize`, revision `2e781dc`. The audit used source, Git, installed program versions, aggregate run summaries, the SQL notebooks, and the owner-supplied [schema backup](<../db_query/schema backup.sql>). The owner identified `.env.test` as mostly dummy/example data. It illustrates the input layout. The saved export supplies the database structure. No database connection, application run, or SQL execution was needed for this update. At that point the audit had no whole-app run or peak-memory measurement. The dated Phase 1 notes provide the later local evidence.

- [Read this first](#read-this-first)
- [0. Owner’s claims](#0-owners-claims)
- [1. System map and output contracts](#1-system-map-and-output-contracts)
- [2. Quality assessment](#2-quality-assessment)
- [3. Modernization options](#3-modernization-options)
- [4. Phases and acceptance gates](#4-phases-and-acceptance-gates)
- [5. Risks and owner questions](#5-risks-and-owner-questions)

## Read this first

For current source locations and the three operator lookups, start with the [reader guide](../../README.md#find-an-operators-input-result-and-quota) and [Phase 5 branch checks](../activities/2026-11-24-phase-5-reader-guide.md#branch-checks). The line references below record the original audit revision.

### What a customer run does

**F28 — VERIFIED in the code.** Think of one operator with a list of customer numbers. TaskBot takes the next number, checks whether a sale can continue, and records what happened. A finished puzzle alone does **not** count as a sale. The program needs a completed result with evidence from the sales page. The code also has a stop rule when stock runs out. [Customer loop](../../src/business_workflow/customer_transaction/transaction_processor.py) · [Sale result](../../src/shared/transaction_outcome.py)

| What happened to the customer? | What happens next? | Evidence |
| --- | --- | --- |
| The sale is confirmed. | Record completion and continue with the list. The same confirmed number is guarded against another submission in this run. | `src/application/models/transaction_outcome.py:L18-L19` checks `status == "completed"` and nonempty evidence. `src/orchestration/transaction_processor.py:L116-L120,L419-L445` checks the guard and calls `self.reporter.complete(...)`. |
| A business rule says skip. | Finish that customer as a skip. Some skips need the page restored before the next customer. A customer-data update can instead trigger a bounded recheck of the same customer. | `src/orchestration/transaction_processor.py:L177-L186` distinguishes `SKIP`, `SKIP_REQUIRES_RECOVERY` and `RESTART_AFTER_UPDATE`. See F16 for the README omission. |
| The result is unclear or something fails. | An unconfirmed result cannot be counted as completed. A known blocker may have its own outcome. An unknown result can produce an error. The outer loop attempts recovery for an unexpected exception. | `src/orchestration/transaction_processor.py:L105-L112,L419-L425,L508-L535`; `tests/integration/test_transaction_confirmation.py:L28-L38` specifies a separate confirmation assertion. |
| The operator runs out of sellable stock. | Stop this operator’s list. Later numbers may have no report row. Other operators have their own runners. | `src/orchestration/transaction_processor.py:L95-L105` catches `OutOfSellableStockError` and executes `break`. `src/application/use_cases/process_account.py:L42-L53` submits each account separately. |

**Where OpenCV fits.** OpenCV is the image-processing library in this project. A simple example reads a picture, draws a rectangle and saves a copy: `src/vision/overlay.py:L16-L30` uses `cv2.imread`, `cv2.rectangle` and `cv2.imwrite`. The image step and the sales confirmation answer different questions. To understand the business result, follow the confirmation and report calls above. You can refactor reporting without changing the image code. **VERIFIED** for the code paths (F1, F28).

**F29 — VERIFIED for the code.** The customer list and the quota table do different jobs. The list says **who is scheduled for this run, and in what order**. Today the program gets it from `NIK` or `NIK_{n}` in the environment or dotenv file. The database keeps **what TaskBot recorded for a customer**. Each operator table has a customer-number primary key. A subsequent write can update that row. The code assigns a quota increment of one to success and zero to other outcomes. For an existing row it also checks time and month. The detailed sequence of terminal events is available in the local report files. Evidence: `src/infrastructure/config/settings.py:L80-L87,L116-L118,L190-L191`, `src/orchestration/transaction_processor.py:L95-L97`, `src/infrastructure/database/operator_store.py:L293-L310,L853-L866,L974,L1113-L1124,L1206` and F12.

The owner identified a saved SQL recipe for picking customers. Its main Lowokwaru query matches the posted SQL, but two alternate blocks have headings opposite to their predicates. The app still reads the configured list. Which query was used to prepare that list for a particular run, and whether all customers are in the DB, remain **UNVERIFIED**. See the [SQL guide](#sql-guide-and-database-dictionary) before designing a new input source.

### How many customer paths are there?

**F42 — VERIFIED. The README gives six examples in the overview and ten rows in the full happy-flow table.** Here a “happy flow” means the customer can carry on toward a sale. Start at the customer number. Read each row from left to right. “Same customer” means TaskBot starts that customer again after saving an update. [Six examples, README.md:L61–L69](../../WIKI.md#customer-workflow-overview) · [Ten rows, README.md:L91–L102](../../WIKI.md#happy-flows) · [Command evidence, W17](../activities/2026-11-23-customer-path-evidence.md)

| What can happen after entering the customer number | Where it appears | What proves it in the code or tests |
| --- | --- | --- |
| 1. Go straight to the transaction | Overview 1 · README L93 | The first test case supplies `TRANSACTION_READY` and expects `CONTINUE`. `tests/unit/test_customer_workflow.py:L376-L380` |
| 2. Choose customer type → transaction | Overview 2 · L94 | `CUSTOMER_TYPE, … TRANSACTION_READY`. Same test file, L380–385. |
| 3. Give consent → transaction | Overview 3 · L95 | `CONSENT, … TRANSACTION_READY`. Same file, L386–391. |
| 4. Choose type → consent → transaction | Overview 4 · L96 | `CUSTOMER_TYPE`, then `CONSENT`. Same file, L355–373 and L392–401. |
| 5. Choose type → consent → update → same customer | Overview 5 · L102 | The case expects `RESTART_AFTER_UPDATE`. Same file, L402–414. The second visit is checked separately below. |
| 6. Consent → update → same customer | Overview 6 · L101 | The next case omits type and still expects `RESTART_AFTER_UPDATE`. Same file, L415–440. |
| 7. NIB reminder → transaction | Additional · L97 | The fake dashboard shows the business-registration reminder. The test asserts `nib_reminder_calls == 1` and `action is PrecheckAction.CONTINUE`. Same file, L603–621. |
| 8. Choose type, give consent, or do both → NIB reminder → transaction | Additional · L98 | This is one README row covering several orders. The service checks again after each optional screen. `src/application/services/transaction_prechecks.py:L185-L201,L213-L238`. W24 exercised all three variations. |
| 9. Update immediately → same customer | Additional · L99 | The test starts at `UPDATE_REQUIRED` and asserts `RESTART_AFTER_UPDATE`, with no type or consent screen first. `tests/unit/test_customer_workflow.py:L443-L465`. |
| 10. Choose type → update → same customer | Additional · L100 | The type handler gets the next state; the update handler can then return `RESTART_AFTER_UPDATE`. `src/application/services/transaction_prechecks.py:L185-L200,L238-L256,L340-L354`. W24 exercised this combination. |

**F43 — VERIFIED with fake screens.** TaskBot checks which screen is showing, takes one action and looks again. The loop in `src/application/services/transaction_prechecks.py:L154-L172,L197-L201` contains `state = self._resolve_after_action(nik, state)`. That explains how a few handlers can support more than ten screen orders.

- **What we ran.** Nine existing customer-workflow test cases passed, including all six overview cases, an immediate update, a continued NIB reminder and a closed NIB reminder. A separate existing test passed for restarting the same customer. Its assertions check two visits to that customer number, one completion and zero ordinary retries. `tests/unit/test_customer_workflow.py:L376-L440,L443-L465,L603-L626,L655-L675`; `tests/contract/test_transaction_processor.py:L1403-L1410,L1452-L1468` (`len(reporter.complete_calls) == 1`). [W22 and W25](../activities/2026-11-23-customer-path-evidence.md)
- **What we counted in a controlled example.** We showed the real precheck service fake screens for customer type, consent and NIB, each at most once. There are 16 possible orders including showing none (1 empty, 3 single, 6 pairs, 6 triples). Each order ran twice. **16 reached “continue to transaction” and 16 reached “restart the same customer after update.”** One example beyond the six is consent → NIB → transaction. Each check asserted the exact order of the actions taken. This measures the service before a sale. Which of those 32 combinations the live portal can actually show is **UNVERIFIED**. [Test doubles, tests/unit/test_customer_workflow.py:L165–L187](../../tests/unit/test_customer_workflow.py) · [W24, exact check and output](../activities/2026-11-23-customer-path-evidence.md)
- **Where a sale ends.** A customer can still be skipped, run out of stock, or have an unconfirmed sale. After the customer check, the code can continue, skip, skip with recovery, or restart the same customer after an update. An empty stock signal breaks the current operator's customer loop. The sale check requires `self.status == "completed" and bool(self.evidence.strip())`. `src/application/models/customer_workflow.py:L10-L14`; `src/orchestration/transaction_processor.py:L95-L105,L177-L199,L419-L429`; `src/application/models/transaction_outcome.py:L13-L19`. See F16 and F28.
- **How to count the other README branches.** Its four tables have **40 entries** (10 happy flows, 11 business or sale problems, 8 update failures and 11 recovery situations). The six overview examples already appear in the ten. A recovery entry can happen during another flow. A single exact count of all live start-to-finish paths is **UNVERIFIED**. [README.md:L86–L193](../../WIKI.md#complete-workflow-catalogue) · [W17](../activities/2026-11-23-customer-path-evidence.md)

**F44 — VERIFIED in the saved November 21, 2026 reports.** The two operators recorded **200 completions and 14 skips**. The table groups those records by the optional actions TaskBot logged for each customer, in their recorded order. It shows **six paths among the completions**. Two of these six paths include a NIB reminder. The report contains no customer-update or same-customer restart event. [W30–W32](../activities/2026-11-23-customer-path-evidence.md)

| Optional actions logged for that customer | Recorded completions | Recorded skips |
| --- | ---: | ---: |
| No optional action recorded | 26 | 2 |
| Customer type | 14 | 2 |
| Consent | 146 | 10 |
| Customer type → consent | 12 | 0 |
| NIB reminder | 1 | 0 |
| Consent → NIB reminder | 1 | 0 |
| **Total** | **200** | **14** |

W31 matched the saved workflow events to terminal records within the same run and operator, using the stored customer key. It found zero missing keys, zero duplicate terminal keys and zero unmatched action keys. All 398 events were recognized as detections or actions. The reporter describes a workflow event as “one business milestone” at `src/web/reporter.py:L578-L593,L599-L600`. An empty event history tells us only that no optional action was **logged**. These counts describe one saved run. Independent confirmation from the sales system remains open under C7.

**Phase 1 acceptance addition (F42–F44).** Keep one dummy example for each of the ten rows. Give the grouped NIB row separate cases for type, consent and both. Include one NIB close/skip and one unconfirmed sale. For an update, check that the same dummy customer comes back once and gets one final record. At the sale boundary, compare the expected result with the terminal report and the test database row as described in [Phase 1](#phase-1-acceptance-procedure). The November 21 counts provide examples for choosing fixtures. A future test run can use any documented input mix.

### What C7 and a fixture mean

**F30 — VERIFIED installed tools, UNVERIFIED live system.** The local Python interpreter returned `3.14.2`. The installed PostgreSQL server and client executables report version `18.4`. A pgAdmin 4 executable is also installed (R21, R37). PostgreSQL stores the records. pgAdmin 4 is a program a person can use to look at them. TaskBot’s DB code calls `psycopg2.connect(...)` at `src/infrastructure/database/operator_store.py:L903-L910`. No server connection was made to check which version the deployed service is running.

**C7 means “can we see a pretend sale actually finish?”** Imagine a practice shop. Give it a made-up customer. Have the practice shop confirm one sale. Check three things: the shop shows the expected result, TaskBot writes exactly one completed row, and the test customer’s quota changes as expected. For a skipped customer, look for the expected skip and zero quota increase. If stock runs out, the next customer should stay unprocessed. For an ambiguous result, there should be no completed row. Phase 1 exercised these cases with Python 3.14.2, a local dummy shop and a separate PostgreSQL 18 instance. A live merchant sale remains **UNVERIFIED**. [Phase 1 closeout](../activities/2026-11-23-phase-1-behavior-baseline.md#12-phase-1-acceptance)

A **fixture** is just a small, repeatable example with an answer we already know. These are the inputs we need decisions about. The engineer can generate the dummy IDs and files. Real identifiers, passwords, screenshots, or `.env` are unnecessary.

| Example | Dummy input or decision needed | Example expected answer |
| --- | --- | --- |
| One clean sale | One test operator, customer A, a success message or receipt recognized by the practice shop, and a starting quota. | If A starts at 2 and the event is newer in the same month, A ends at 3. One completed terminal row. |
| One skip and one stop | Customers B and C in order. Choose a recognized business skip for B. Separately simulate no stock for B. | With a skip, B’s quota does not increase and C can be processed. With no stock, C remains unprocessed for that operator. |
| Unclear outcome | One dummy customer whose sale receives no clear confirmation. | No completed sale or success quota increase. Capture the actual error/block outcome as the baseline. |
| Existing data and reports | Use the supplied schema backup for the existing layout (F39/F41). Use made-up before/after quota rows and any still-used report formats. | Compare fields by name. Check positional outputs separately. Retain the existing and fresh-table layouts in compatibility tests. |

### What the run history says

**F31 — VERIFIED for the local archive; PARTIAL as a production baseline.** In 161 standard `run_meta.json` files, 145 had a terminal status and usable start/end timestamps. Sixteen still said `running` and were excluded. The duration is wall-clock time from `ended_at - started_at`. It includes time spent waiting. It does not measure CPU use. `main.py:L172-L185` writes these fields. R25 gives the extraction command and output.

| Run group | Finished records | Median elapsed | Within 15 minutes to 2 hours, inclusive |
| --- | ---: | ---: | ---: |
| All finished records | 145 | 26 min 7 sec | 95 |
| Marked `completed` | 27 | 56 min 1 sec | 21 |
| Marked `completed_with_errors` | 98 | 26 min 32.5 sec | 66 |
| Marked `failed` | 20 | 3 min 59.5 sec | 8 |

The owner’s **15-minute to 2-hour** estimate covers most of this archive. Of the 145 finished records, 49 were shorter and one was longer. The longest was **2 hr 1 min 18 sec**. A zero-second record is possible at the report’s one-second precision. Which historical runs were production and which revision created them is **UNVERIFIED**. A `completed` label alone does not establish C7 for the current software.

**Recorded workload.** Finished records list one or two operators. Exactly 87 of 145 contain complete requested/processed counts for every listed operator. Within those 87 the median requested count was 1,976 and the median processed count was 224. Counts are distinct within each operator and then summed. The largest processed count was 1,036. The two medians describe the sample separately. They cannot establish why work remained in any particular run. R39; `src/application/services/account_runner.py:L184-L198`. For a later *report-only* benchmark, start with the small correctness examples, then try 224 and 1,036 synthetic output rows as archive-informed size estimates. Record the actual emitted rows for each benchmark.

**Historical peak memory is UNVERIFIED.** R25 found zero matching memory fields in 161 saved run summaries. The Phase 1 two-customer dummy benchmark later measured median sampled peaks of 735.46 MiB for the app and browser tree and 256.92 MiB for PostgreSQL. [Timing and sample ranges](../activities/2026-11-23-phase-1-behavior-baseline.md#how-long-it-took-and-how-much-memory-it-used)

### What happened on November 21

**F40 — VERIFIED as a historical report.** The latest standard run-summary date in this checkout is **November 21, 2026**, with one run that day. It started at **10:50:30 WIB** and ended at **11:29:35 WIB**, an elapsed **39 minutes 5 seconds**. Both operators recorded completed execution and successful persistence. The overall label was **`completed_with_errors`**.

| Requested | Processed | Completed rows | Skipped rows | Remaining | Transaction errors |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,752 | 214 | 200 | 14 | 1,538 | 0 |

The 214 processed customers are accounted for by 200 completions and 14 skips. Two of the skips were out of stock, one per operator (S04, S15). The code stops that operator’s list on out-of-stock. It gives a clean `completed` transaction status only when nobody remains and every terminal row is completed. Its transaction-error count is narrower and counts only `error` and `failed_puzzle_solve`. These rules explain why the report can have zero transaction errors and still say `completed_with_errors`. Evidence: `src/orchestration/transaction_processor.py:L95-L105`; `src/application/services/account_runner.py:L181-L198`; S22 run-summary readback.

This is evidence that the workflow ran and recorded sales that day. It does not independently verify each sale, a database write, or the current checkout against the live service. For **November 23, 2026**, the proposed follow-up is one authorized practice sale and one skip with dummy data. Compare the practice shop’s confirmation, the saved output, and the test quota record (F7, F30). No run was started or scheduled.

### Which code and files are used

**F32 — VERIFIED paths; external use is UNVERIFIED.** A file can be optional, or run through a different command, and still be useful.

| Kind | What it is for | Proof |
| --- | --- | --- |
| Normal sale run | `main.py` starts the account work. Operator CSV/JSONL, summaries and run logs describe what happened. DB sync is optional. | `main.py:L273-L318,L338-L351`, `src/application/services/account_runner.py:L58-L86`, F12. |
| Conditional part of that run | Log rotation is configured on the normal logging sinks. Debug tracing writes a ZIP when diagnostics are active and tracing has started. A rotated file or debug trace need not exist in every run. | `src/logging_utils.py:L179-L216`; `src/infrastructure/browser/playwright_session.py:L149-L172`; `src/infrastructure/interaction_diagnostics.py:L317-L329,L356-L361`. |
| Separate command | `user_sessions.py` exports a session. Its profile directory and session JSONs belong to that command. It performs a different job from the routine sale report. | `user_sessions.py:L17-L18`, `src/application/use_cases/export_session.py:L65-L70`, `src/infrastructure/sessions/export_service.py:L423-L438`. |
| DB maintenance or import | `scripts/db_management.py` can prepare the DB or import a report. The local `db_query` files include reads and changes to data. Their scheduled or manual use is unknown. | `scripts/db_management.py:L42-L74`, `src/infrastructure/database/operator_store.py:L450,L1008-L1026`, R29 and original command 76. |

**F33 — PARTIAL dead-code assessment.** An offline scan of all **137 tracked Python files** counted **687 non-test function and method definitions**. It found 595 with a name reference in application code, 15 referenced by name only in tests, two with string references only, 54 special methods or `main` definitions, and **21 with no matching name reference**. This is a name-based scan: two different methods can share a name, and external callers or dynamic dispatch can escape it (R26). These numbers are leads for review, not deletion approval.

| Example | What the evidence shows | Decision |
| --- | --- | --- |
| `TransactionProcessor.process_all_niks` | The graph’s inbound trace returned zero. Source explicitly calls `processor.process_all_niks()` at `src/application/services/account_runner.py:L70`. The real processor factory is supplied at `main.py:L106-L108`. | **VERIFIED normal path.** Keep. |
| `main._sync_report_to_database` | The function exists at `main.py:L64-L89`. The ordinary runner receives `DatabaseReportSyncer()` at line 108. Tests directly call the wrapper at `tests/contract/test_db_sync_lifecycle.py:L35-L38,L141-L143`. | **VERIFIED test-covered helper.** Keep its contract. |
| `TransactionReporter.get_rows_by_status` | `src/web/reporter.py:L706-L708` defines the method. The repository search returned its definition alone and the graph found zero callers (R40, RG10). | **UNVERIFIED outside the tracked code.** Review as a possible cleanup. No deletion proposed. |

**F34 — PARTIAL interface inventory.** `README.md:L359-L363` documents `uv run main.py`, and `main.py:L354-L355` calls `main()`. R22–R23 found no tracked web frontend manifest or matches for the common GUI/API frameworks searched. That leaves external launchers unverified. A visible browser controlled by TaskBot and pgAdmin’s window serve different purposes from an operator-facing TaskBot screen.

**F35 — VERIFIED documentation exists; the practical gap is a short guide.** `README.md:L32-L76,L359-L367,L453-L471` already covers the workflow, CLI, reports and architecture. F16 shows where details have drifted. Begin here with the list, branch outcomes, file ownership and dummy cases. Keep the long technical inventory below for anyone changing code.

## 0. Owner’s claims

| Claim | Status | Evidence | Notes |
| --- | --- | --- | --- |
| **C1 / F1** — The project is pure Python. | **CONTRADICTED** as stated | `src/infrastructure/interaction_diagnostics.py:L42-L49` contains JavaScript, including `const nodeId = (element) =>`. `src/infrastructure/database/operator_store.py:L1186-L1206` embeds PostgreSQL `INSERT ... ON CONFLICT`. `pyproject.toml:L8-L14` declares NumPy, OpenCV, Playwright and psycopg2-binary. | Python is the main implementation language. The application also uses browser JavaScript, SQL, and native dependencies. |
| **C2 / F2** — Recently migrated from pip to uv. | **PARTIAL** | The first recorded commit was `70c5647` on October 17, 2025 (R15). The first recorded `uv.lock` commit was `242c83d` on January 17, 2026 (R05). The previous README says `pip install -r requirements.txt` (original command 37). The migration commit removed `requirements.txt` and added `uv.lock` (original command 16). | The migration and its date are verified. The idea that the repo used uv from the start is **CONTRADICTED** by the tracked history. No cutoff for “recently” is needed to act on the plan. |
| **C3 / F3** — Read input from `.env`, process it, then write to PostgreSQL. | **PARTIAL** | `main.py:L273-L318` calls `load_environment(...)`, `config.account_configs()` and `process_accounts(...)`. `src/infrastructure/config/environment.py:L52-L54` returns `{**values, **os.environ}`. `src/infrastructure/database/report_syncer.py:L44-L47` returns when the manager is absent. | The process environment takes precedence. The normal work queue comes from account settings. Some paths read a region mapping. Local report files are written independently of optional DB synchronization. |
| **C4 / F4** — The DB is write-only. | **CONTRADICTED** | `src/infrastructure/database/operator_store.py:L863-L877` executes `SELECT {last_transaction_time}, {updated_time}, {kuota} ... WHERE {nik} = %s`. Lines 783–809 use the previous record while constructing upsert parameters. | Prior DB state is an input to persistence. The work queue comes from `for nik in self.config.nik` in `src/orchestration/transaction_processor.py:L93-L95`. |
| **C5 / F5** — Outputs mix JSON, CSV and log files. | **VERIFIED** | `src/web/reporter.py:L922-L928` names seven operator files. `src/logging_utils.py:L151-L153` names the text and JSONL log paths. `main.py:L187-L193` writes `run_meta.json`. | Also account for JSONL events, optional DB writes, conditional diagnostic artifacts and the separate session exporter. |
| **C6 / F6** — Existing documentation describes the project. | **VERIFIED** | `README.md:L453-L469` describes the account runner, browser, transaction processor and reporter. `main.py:L92-L108` supplies the corresponding factories and syncer. | Accuracy is **PARTIAL**. F16 gives concrete differences between the documentation and implementation. |
| **C7 / F7** — The app currently works. | **PARTIAL** | Independent dummy-shop receipts, saved files and PostgreSQL readbacks verified local sale, skip, restart and failure cases. The interrupted JSONL case reproduced a confirmed sale with a missing JSONL record and no quota increase (F72). | The local baseline is accepted. A live sale still needs separate merchant-side evidence. [Phase 1 closeout](../activities/2026-11-23-phase-1-behavior-baseline.md#12-phase-1-acceptance) |

## 1. System map and output contracts

### Purpose and execution flow

**F8 — VERIFIED from source.** TaskBot processes LPG customer-sale work for configured operators and records customer-level outcomes. `src/application/services/account_runner.py:L58-L70` opens a browser session and calls `processor.process_all_niks()`. `src/orchestration/transaction_processor.py:L95,L266,L287,L445` contains the input loop and distinct skip, error, and completion calls. `README.md:L3` supplies the business description.

```mermaid
flowchart TD
    A["Python entry point"] -->|E1| B["main and account configuration"]
    B -->|E2| C["Account dispatch"]
    C -->|E3| D["AccountRunner"]
    D -->|E4| E["Browser session and transaction processor"]
    E -->|E5| F["Terminal outcome reporter"]
    F -->|E6| G["CSV and JSONL"]
    F -->|E7| H["Optional DB synchronization"]
    H -->|E8| I["PostgreSQL setup, read and upsert"]
    D -->|E9| J["Final reports and pending DB flush"]
    B -->|E10| K["Run metadata and application logs"]
```

| Edge | VERIFIED call site |
| --- | --- |
| E1 | `main.py:L354-L355` — `if __name__ == "__main__"` calls `main()`. |
| E2 | `main.py:L275-L318` — `load_environment(...)`, `config.account_configs()` and `process_accounts(...)`. `src/config.py:L35-L48` resolves settings and the run context. |
| E3 | `src/application/use_cases/process_account.py:L30-L53` calls `run_account(configs[0])` or `executor.submit(run_account, account_config)`. `main.py:L114-L130` calls `process_account(...)`. `src/application/use_cases/process_account.py:L6-L8` returns `account_runner.run(config)`. |
| E4 | `src/application/services/account_runner.py:L60-L70` — `session.initialize_session()` and `processor.process_all_niks()`. `main.py:L101-L108` supplies the factories. |
| E5 | `src/orchestration/transaction_processor.py:L266,L287,L445` — `self.reporter.skip_out_of_stock(...)`, `.error(...)`, `.complete(...)`. `src/web/reporter.py:L199,L225,L512` calls `self._add_row(...)`. |
| E6 | `src/web/reporter.py:L1095-L1104` calls `self.file_writer.append_row(row)`. `src/infrastructure/reporting/file_writer.py:L57-L60` appends CSV before JSONL. |
| E7 | `src/web/reporter.py:L1103-L1105,L1147-L1156` calls `_queue_row_for_batch_sync(row)` and appends to `_pending_batch_rows`. `main.py:L108` supplies `DatabaseReportSyncer()`. |
| E8 | `src/infrastructure/database/report_syncer.py:L57-L80` calls `_ensure_database(manager)` and `manager.sync_report_payloads(...)`. `src/infrastructure/database/operator_store.py:L367-L370,L783-L796` performs setup and reads the prior record before the upsert. |
| E9 | `src/application/services/account_runner.py:L81-L132` calls `reporter.write_files()`, `reporter.flush_pending_batches()` or the sync callback, closes the syncer, and calls `reporter.print_summary()`. |
| E10 | `main.py:L283-L303,L324-L351` — `configure_logging(...)`, `_write_run_meta(...)`, and `logger.complete()`. |

**F9 — VERIFIED. Other entry points affect the inventory.** `scripts/db_management.py:L60-L74` calls `ensure_database_and_tables()` and can call `sync_report_file(...)`. `user_sessions.py:L17-L18` calls `run_user_session_export()`. `inspect_env.py:L5-L18` reads the dotenv file at module scope and prints key names and lengths. Only its source was inspected. `nik_parser.py:L13,L77-L91,L104` resolves and reads `nik_region_mapping.json` on a mapping cache miss. `src/application/services/transaction_prechecks.py:L267` calls `self.parse_nik(nik)`.

### Environment variables

**F10 — VERIFIED for explicit application-owned reads in the searched source.** `{n}` denotes a numeric account suffix. “Input data” is the requested customer workload. Credentials, operator identity, routing and runtime controls are classified as configuration. Variable names come from code. Example-file searches collected assignment names only.

| Variable | Class and purpose | Read site and evidence |
| --- | --- | --- |
| `NIK`, `NIK_{n}` | **Input data** — comma-separated customer identifiers | `src/infrastructure/config/settings.py:L87,L118,L190-L191` — `_parse_nik_list(...)` and `raw_nik.split(",")`. |
| `EMAIL`, `PIN`, `EMAIL_{n}`, `PIN_{n}` | Configuration — account authentication | `src/infrastructure/config/settings.py:L85-L86,L116-L117` — `environ.get(...)`. `src/infrastructure/database/operator_store.py:L186-L209` also inspects account keys when resolving a target. |
| `OPERATOR_ID`, `OPERATOR_{n}_ID` | Configuration — public operator identity | `src/infrastructure/config/settings.py:L91,L128-L131` — `operator_setting = f"OPERATOR_{suffix}_ID"`. |
| `NAME_OPERATORS_{n}` | Configuration — DB operator mapping | `src/infrastructure/database/operator_store.py:L194-L217` — `source.get(f"NAME_OPERATORS_{suffix}", "")`. Table naming is separate. |
| `URL_APPLICATION` | Configuration — application URL | `src/infrastructure/config/settings.py:L43` — `source.get("URL_APPLICATION", "")`. |
| `HEADLESS`, `MASK` | Configuration — browser visibility and customer number display | `src/infrastructure/config/settings.py:L49-L50,L194-L213` — `_parse_headless(...)` and `_parse_mask(...)`. |
| `MAX_CONCURRENT_ACCOUNTS` | Configuration — optional worker cap | `src/infrastructure/config/settings.py:L51-L52,L71-L76` reads and parses it. `src/application/use_cases/process_account.py:L33` computes `min(len(configs), max_concurrent_accounts or len(configs))`. |
| `CUSTOMER_UPDATE_MIN_INTERVAL_SECONDS`, `CUSTOMER_UPDATE_JITTER_SECONDS` | Configuration — update pacing | `main.py:L41-L60` — `os.getenv(name, "")` and the two named callers. |
| `LOG_LEVEL`, `LOG_FILE_LEVEL`, `LOG_ROTATION`, `LOG_RETENTION`, `LOG_COMPRESSION` | Configuration — console/file thresholds, rotation, retention and compression | `src/logging_utils.py:L155-L159` — five named `os.getenv(...)` calls. |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Configuration — PostgreSQL host, port, target database and login | `src/infrastructure/database/operator_store.py:L123-L147` — required-key check, `int(source["DB_PORT"])` and named connection fields. |
| `DB_MAINTENANCE_NAME` | Configuration — maintenance database for setup | `src/infrastructure/database/operator_store.py:L147` — `source.get("DB_MAINTENANCE_NAME", "postgres")`. |
| `PYTHON_DOTENV_DISABLED` | Configuration — dotenv loading switch | `src/infrastructure/config/environment.py:L27` — `os.getenv("PYTHON_DOTENV_DISABLED", "")`. |
| `TASKBOT_INTERACTION_DEBUG`, `TASKBOT_INTERACTION_PAUSE` | Configuration — diagnostic capture and pause | `src/infrastructure/interaction_diagnostics.py:L16-L17,L188-L204` — both constants flow into `source.get(name, "")`. |

**F11 — VERIFIED.** `src/infrastructure/config/environment.py:L39-L54` processes arbitrary dotenv entries, selectively calls `os.environ.setdefault(key, value)`, and merges process variables. Customer number list entries (`NIK`, `NIK_n`) with values over 32,767 UTF-16 code units have special export handling. `src/infrastructure/config/settings.py:L80-L87` returns numbered accounts in preference to legacy single-account settings. `inspect_env.py:L8-L14` iterates arbitrary `values.items()`. Tests also read fixture-only keys, including `SMALL` and `AT_LIMIT` at `tests/unit/test_environment.py:L104,L110` (command 83). The named application settings above do not enumerate arbitrary inherited variables or third-party library settings.

### Output inventory

**F12 — VERIFIED at the writer sites.** `R` denotes the normal run root, `reports/YYYY/MM/DD/YYYYMMDD_HHMMSS_<four hex characters>`. `O` denotes `R/operators/<public operator ID>`. `src/application/dto/run_context.py:L68-L97` builds the timestamp, suffix, and root. `src/web/reporter.py:L903-L928` constructs operator paths and supports a context-free fallback. Programmatic overrides are separate golden scenarios.

| Path | Format, trigger and writer |
| --- | --- |
| `R/run_meta.json` and transient `R/run_meta.json.tmp` | Run-level JSON. `main.py:L187-L193` writes the temporary path and calls `temporary_path.replace(meta_path)`. |
| `R/application.log`, `R/application.jsonl`, `R/database/database_events.jsonl` | Text and two structured Loguru streams. `src/logging_utils.py:L151-L159,L170-L216` defines paths, rotation settings, queued file sinks, `serialize=True`, and DB/application filters. Console output is a separate sink. Rotated filenames depend on settings and runtime. |
| `O/items.csv`, `O/items.jsonl` | UTF-8 terminal records. `src/infrastructure/reporting/file_writer.py:L50-L60,L73-L92` writes the CSV header when needed, appends one CSV row, then one JSON object and newline. |
| `O/workflow_events.jsonl`, `O/retries.jsonl` | Event streams. `src/web/reporter.py:L143-L148,L562-L564,L599-L600,L1382-L1389` creates the files and appends events. Empty-file presence belongs in the manifest. |
| `O/summary.json`, `O/items_snapshot.json`, `O/analytics.json` | Public JSON projections. `src/web/reporter.py:L652-L670,L922-L926,L1367` selects their data and paths. `src/infrastructure/reporting/file_writer.py:L62-L69` uses `sanitize_public_value(data)`, `indent=2` and `ensure_ascii=False`. |
| `R/artifacts/screenshots/<operator>/…`, `R/artifacts/traces/<operator>/…` | Conditional PNGs, trace ZIP, attempt images and attempt `meta.json`. `src/orchestration/transaction_processor.py:L612-L616,L784-L791` selects roots. `src/infrastructure/interaction_diagnostics.py:L298-L299,L361,L475-L483` writes trace/screenshot artifacts. `src/pipelines/slider/solver.py:L109-L121,L174` and `src/pipelines/slider/artifacts.py:L33-L34,L216` identify attempt artifacts. `src/web/helpers.py:L154-L157` includes a `data_puzzle/…` fallback. |
| Session-export directory | Separate command. Under `R/artifacts/sessions/<operator slug>` with a run context, a supplied output directory, or the dated `reports/sessions` fallback, the exporter defines `cookies_enriched.json`, `cookies_playwright.json`, `cookies_cdp.json`, `cookies_sqlite.json`, `storage_state.json`, `web_storage.json`, `network_xhr.json`, `session_summary.json`, and a browser profile. `src/application/use_cases/export_session.py:L23-L29,L65-L70` and `src/infrastructure/sessions/export_service.py:L423-L438,L525-L532` show the roots and JSON writes. Browser-managed profile contents are **UNVERIFIED**. Use synthetic fixtures only. |
| Console | Run and account summaries, logs, and the standalone utility’s key-length listing. `main.py:L207-L249`, `src/application/services/account_runner.py:L132`, `src/logging_utils.py:L170-L178`, `inspect_env.py:L16-L18`. |

### PostgreSQL writes and reads

**F13 — VERIFIED from SQL construction and call sites.** The target table is `OPERATOR_<numeric suffix>`. `src/infrastructure/database/operator_store.py:L194` defines `table_name = f"OPERATOR_{suffix}"`. Lines 972–986 declare `NIK BIGINT PRIMARY KEY` via composed identifiers. Lines 1096–1111 and 1186–1206 map all 14 insert columns:

`OPERATOR`, `NIK`, `NAMA_KONSUMER`, `JENIS_PENGGUNA`, `KUOTA`, `MAX_KUOTA`, `CONFLICT`, `STATUS_CODE`, `STATUS_CODE_DESCRIPTION`, `PROBLEM`, `LAST_TRANSACTION_TIME`, `PREVIOUS_TRANSACTION_TIME`, `UPDATED_TIME`, `CREATED_TIME`.

| Operation | SQL or call-site evidence in `src/infrastructure/database/operator_store.py` |
| --- | --- |
| Database discovery and creation | Lines 397–408 — `SELECT 1 FROM pg_database WHERE datname = %s` and conditional `CREATE DATABASE {}`. |
| Table creation, migration, backfill | Lines 972–986, 1012–1026, 1067–1083 — `CREATE TABLE IF NOT EXISTS`, `SELECT column_name`, `RENAME COLUMN`, `ADD COLUMN` and `SET {last_transaction_time} = {updated_time}`. |
| Monthly reset | Lines 496–508 — `UPDATE {table} SET {kuota} = 0` for qualifying records from earlier months. Lines 367–370 invoke the reset during setup. Existing rows beyond the current input list can change. |
| Per-record read and upsert | Lines 783–809 call the history helper and bind values. At lines 853–866, `if record.kuota_delta <= 0: return None` skips the history query. For positive deltas, the helper queries the previous customer row. Lines 1186–1206 contain `INSERT INTO {table} AS target (...) VALUES (...) ON CONFLICT ({nik}) DO UPDATE SET`. Lines 1113–1124 and 1207–1234 show how time, month and the incoming delta affect updates. |
| Report import | Lines 542–558 and 1277–1310 — `read_report_payloads(path)` dispatches JSONL, CSV or JSON into synchronization. JSON reads the full document. |

**PARTIAL inventory boundary.** Graph coverage reported excluded directories and changed file metadata. Direct source inspection supports the findings above. Command 66 found four local SQL files among the utility directories examined. Command 76 found SQL keywords in `db_query`, including `SELECT` and `UPDATE`. Keyword counts do not establish execution or application reachability. Actual database state and externally installed jobs remain **UNVERIFIED**.

### SQL guide and database dictionary

**F36 — VERIFIED from the saved SQL.** The query supplied by the owner matches the first query in [basic query.sql](<../db_query/basic query.sql>) when comments and whitespace are ignored. The Operator 2 copy has identical SQL after substituting the table name. The Python source search found no reference to the `db_query` folder. Consequently the query is verified as a saved selection recipe. Whether an operator actually used its result for a particular run is **UNVERIFIED**. The application itself loops over `self.config.nik`. Evidence: `db_query/basic query.sql:L4-L52,L201-L249`, `src/orchestration/transaction_processor.py:L93-L97` and S14.

#### What the main query means

Imagine putting customer cards into four piles. The `WHERE` clause decides which cards enter the piles; the `ORDER BY` clause decides which cards you see first.

- **Filter.** Use Operator 1’s table, keep customer numbers beginning with `357305`, exclude the five named status descriptions, and allow `KUOTA` up to **and including 5**. The excluded descriptions correspond to an invalid registered customer number, an unregistered customer, an under-17 customer, a customer who cannot transact at this base, and a customer needing a data update. The query checks the description text. `nik_parser.py:L104-L114` formats the first six digits as a district code; the local mapping identifies `35.73.05` as Lowokwaru (S11–S12). Evidence: `db_query/basic query.sql:L16-L26`.
- **Order.** First come “Max kuota reached” rows last updated before the current month (rank 0). Next come “Sellable stock unavailable” rows last updated before today (rank 1). Other surviving descriptions follow (rank 2). Remaining max-quota or stock-unavailable rows come last (rank 3). Within each rank, smaller `MAX_KUOTA` comes first, nulls last, then older `UPDATED_TIME`. The comparisons use PostgreSQL’s `CURRENT_DATE`. Evidence: `db_query/basic query.sql:L28-L52`.
- **What “today” means here.** It is a priority list evaluated today. There is no overall “must be due today” date filter. A same-day stock-unavailable row can still appear at rank 3. Two rows with identical rank, `MAX_KUOTA` and `UPDATED_TIME` have no specified relative order. The projection repeats columns because it selects named columns and then `*`. Evidence: `db_query/basic query.sql:L5-L52`. None of these rows is proof that a sale is authorized or will succeed.

#### SQL catalogue

**F37 — VERIFIED file inventory.** `db_query` contains three files in this review (B02). `basic query.sql` is the query notebook, `deduplicate.sql` is the maintenance script, and [schema backup.sql](<../db_query/schema backup.sql>) is the exported table layout documented in F39/F41. S01 and S08 cover the two notebook/maintenance files inspected earlier. Each file was read as text.

| File and lines | What the SQL actually does |
| --- | --- |
| `basic query.sql:L4-L52,L201-L249` | The Lowokwaru priority lists for Operator 1 and Operator 2 described above. |
| `basic query.sql:L57-L88` | Combines both operator tables with a source-table label, then filters for Lowokwaru. The status and quota filters at lines 72–79 are commented out. This list can be broader than either main list; `MAX_KUOTA` is its first sort key. |
| `basic query.sql:L92-L106,L253-L257,L349-L356` | Operator 1 has a fixed-date inspection and a single-customer lookup. Operator 2 has a newest-update-first inspection and a single-customer lookup. The last block searches a literal customer list across both tables with `UNION ALL`. Personal literals are omitted here. |
| `basic query.sql:L108-L138,L259-L289` | **CONTRADICTED labels.** Operator 1’s “BUKAN LOWOKWARU” block uses equality at line 122 and therefore selects **inside**. Operator 2’s “LOWOKWARU” block uses inequality at line 273 and selects **outside**. Both prioritize older stock-unavailable records. Neither uses the main query’s four ranks. |
| `basic query.sql:L142-L158,L291-L307` | Lists for either operator **without a district filter**. They retain the five description exclusions and the quota threshold, then order prior-day stock cases before other rows. A region-neutral list includes both regions. |
| `basic query.sql:L160-L165,L309-L314` | Two exploratory variants per table. One excludes code 422 and the specific combination of code 409 with the max-quota description. The other checks `KUOTA <= MAX_KUOTA` and excludes code 422. These express different selection rules. |
| `basic query.sql:L167-L177,L316-L326` | Quota checks. Operator 1 uses 1 through 4 inclusive, then `KUOTA > 1` despite a “> 4” heading. Operator 2 uses strictly between 1 and 4, then `KUOTA > 4`. Both also check `MAX_KUOTA > 1`. |
| `basic query.sql:L179-L197,L328-L346` | Checks repeated customer keys within each table, total rows, grouped status counts, and rows with codes 409 or 422. Those codes cover multiple descriptions in `src/infrastructure/database/operator_store.py:L75-L84`. The headings name only some of the results. |
| `deduplicate.sql:L1-L48` | Reads column types, foreign keys referencing the operator tables, and non-internal triggers. These are schema checks. |
| `deduplicate.sql:L49-L155` | Counts overlap and within-table anomalies, checks equal update times, and previews up to 100 keep/remove decisions based on the newer timestamp. The same customer number may occur in two operator tables even with a primary key in each. |
| `deduplicate.sql:L156-L523` | **Data-changing maintenance.** Opens a transaction, locks both tables, creates temporary plan/audit tables, checks an expected duplicate-pair count, deletes older rows, checks the results, and commits. The expected count is hard-coded at line 236. This block is outside a SELECT-only review. |
| `deduplicate.sql:L525-L546` | A rollback snippet and a final counts/overlap check. A rollback issued after a successful commit cannot undo that commit. |

Evidence snippets: `LEFT("NIK"::text, 6) = '357305'` at line 122 versus `<>` at line 273; `WHERE "KUOTA" > 1` at line 173; `DELETE FROM` at `deduplicate.sql:L292,L324`. Some neighboring lookup snippets have no separating semicolon (for example `basic query.sql:L103-L105,L158-L161`). The catalogue describes each snippet individually.

#### The two lists in the dummy file

**F38 — VERIFIED for the inspected example and source.** The owner confirms that most values in `.env.test` are dummy/example data. In the inspected example, each of `NIK_1` and `NIK_2` had one active assignment below an “= LOWOKWARU” comment and one commented assignment below “!= LOWOKWARU” (`.env.test:L52-L55,L60-L63`; S19). These comments describe choices a person can make. The application reads the enabled list for each operator. `main.py:L275` loads `.env`, and `src/infrastructure/config/settings.py:L116-L118,L190-L191` parses the list. Use the supplied schema backup for the DB layout.

Both active lists contain two dummy 16-digit entries. **Zero of the four active entries match the Lowokwaru prefix.** The commented alternatives likewise have zero matches (S19). The file demonstrates the layout but does not exercise the positive district match. A future test needs one synthetic matching row and one synthetic nonmatching row. Keep their identifiers local to the fixture. No file or list was edited.

#### What an operator table stores

**F39 — VERIFIED for the supplied schema snapshot.** Both `public."OPERATOR_1"` and `public."OPERATOR_2"` have 14 columns. Each uses `NIK` as its own primary key, so a customer number can occur once in each table. The export identifies PostgreSQL **18.4** and `pg_dump` **18.4**. The dictionary below describes the exported tables. Column meanings come from the writer. [Schema backup](<../db_query/schema backup.sql>) (`L7-L8,L33-L48,L58-L73,L83-L84,L92-L93`); `src/infrastructure/database/operator_store.py:L293-L316,L972-L986`.

| Column(s) | Type and default in the backup | Meaning in the writer |
| --- | --- | --- |
| `NIK` | `BIGINT PRIMARY KEY` | One customer key within an operator table. Repeated writes can update that customer’s record. |
| `OPERATOR` | `TEXT NOT NULL`, **no default** | Configured operator name. TaskBot binds it explicitly on insert (`src/infrastructure/database/operator_store.py:L307,L795-L800,L1186-L1189`). |
| `NAMA_KONSUMER`, `JENIS_PENGGUNA` | `TEXT NOT NULL DEFAULT ''` each | Customer name and customer type taken from the report payload when available. |
| `KUOTA` | `INTEGER NOT NULL DEFAULT 0` | Current recorded quota count. A successful outcome contributes one; earlier/equal timestamps and month changes have separate rules. |
| `MAX_KUOTA` | `INTEGER NOT NULL DEFAULT 0` | Highest recorded quota maintained by the upsert’s `GREATEST(...)` comparisons. The notebook’s `KUOTA <= 5` rule compares the current count to the literal 5. |
| `CONFLICT` | `BOOLEAN NOT NULL DEFAULT FALSE` | The writer sets this from `bool(problem)`. |
| `STATUS_CODE`, `STATUS_CODE_DESCRIPTION` | `INTEGER NOT NULL DEFAULT 0`; `TEXT NOT NULL DEFAULT ''` | Code and description mapped from the recorded outcome. Several outcomes can share a code. |
| `PROBLEM` | `TEXT NOT NULL DEFAULT ''` | Problem text derived from the report for an unsuccessful outcome. |
| `LAST_TRANSACTION_TIME`, `PREVIOUS_TRANSACTION_TIME` | Nullable `TIMESTAMP WITHOUT TIME ZONE`, no explicit default | Latest and preceding transaction times maintained by the write logic. The history lookup is conditional on a positive quota increment. |
| `UPDATED_TIME`, `CREATED_TIME` | `TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP` each | The insert normally supplies the parsed event time for both. The upsert retains the greater update timestamp. |

Writer evidence: `src/infrastructure/database/operator_store.py:L293-L316,L783-L811,L853-L891,L1113-L1136,L1240-L1252`. The SQL folder is ignored by Git (`.gitignore:L170`). Whether other people have identical saved queries or use additional tables is **UNVERIFIED**.

**F41 — VERIFIED differences between the backup and a freshly created table.** B11 compared both exported tables with the Python definition by column name. All names, types, nullability rules and primary-key columns match. Two details matter when testing a refactor:

- **Required operator name.** Both exported tables require `OPERATOR` and have no default. Each has an explicitly named `NOT NULL` constraint ending in `_NAMA_not_null`. The Python definition gives `OPERATOR` an empty-string default. An insert that omits this field would fail on the exported layout and receive an empty string on a fresh code-defined table. TaskBot’s normal insert names the field and supplies it. `db_query/schema backup.sql:L35,L60`; `src/infrastructure/database/operator_store.py:L307,L798,L973,L1186-L1189`. The remaining 13 column defaults match after accounting for the dump’s explicit `::text` cast on empty strings (B11).
- **Column order.** In both exported tables the first two columns are `NIK, OPERATOR` and the last is `JENIS_PENGGUNA`. The fresh Python definition starts with `OPERATOR, NIK` and ends with `CREATED_TIME`. A consumer reading `SELECT *` by position can see a different layout. Compare by **column name** for row equality and check **column order separately** for positional consumers. `db_query/schema backup.sql:L33-L48,L58-L73`; `src/infrastructure/database/operator_store.py:L972-L986`; `db_query/basic query.sql:L5-L16`.

The export declares the two primary keys. Its 103 lines contain no separate `CREATE INDEX` statement, foreign-key or trigger definition, or `COPY`/`INSERT` table data (B06/B10). The primary keys still imply their supporting indexes. Database contents and changes made after the export are **UNVERIFIED**. The supplied file is sufficient for documenting this snapshot.

### Dependencies, tests and documentation

**F14 — VERIFIED.** `pyproject.toml:L6-L21` requires Python `>=3.14`. `.python-version:L1` selects `3.14`, and `uv.lock:L3` repeats the floor. Commands 38–39 returned `uv 0.9.26` and `Python 3.14.2`.

| Group | Declared minimum and lock resolution |
| --- | --- |
| Runtime | `loguru` 0.7.3, `numpy` 2.4.1, `opencv-python` 4.11.0.86, `pillow` 12.1.0, `playwright` 1.57.0, `psycopg2-binary` 2.9.12, `python-dotenv` 1.2.1. Each resolves to its declared minimum. `uv.lock:L95-L96,L108-L109,L137-L138,L163-L164,L196-L197,L224-L225,L308-L309`. |
| Development | `pytest` 9.0.2, `pytest-base-url` 2.1.0, `pytest-playwright` 0.7.2. `uv.lock:L264-L265,L280-L281,L293-L294`. |

**F15 — VERIFIED for inventory. The original audit did not run the suite.** `pytest.ini:L2-L6` selects unit, contract and integration tests. Command 36 found **27 unit, 9 contract and 5 integration modules**. `tests/contract/test_reporter_aggregation.py:L131-L142,L226` defines `test_legacy_outputs` and `test_file_failure_does_not_advance_cache`. `tests/contract/test_reporting_and_main.py:L65` defines `test_terminal_row_persists_then_syncs_before_summary`. `tests/contract/test_db_sync_lifecycle.py:L170` defines `test_partial_success_can_commit_before_strict_batch_check_raises`. A DB lifecycle fixture replaces the driver connection at `tests/contract/test_database_setup_lifecycle.py:L112`. The inspected golden compares selected reporter outputs. The later test results, whole-run comparisons and measurements are in the [Phase 1 closeout](../activities/2026-11-23-phase-1-behavior-baseline.md#12-phase-1-acceptance).

**F16 — VERIFIED documentation discrepancies and omissions.**

[Phase 5 F115 supersedes F16 for the current README, terminal-file sync and installed tools.](../activities/2026-11-24-phase-5-reader-guide.md#current-guide-corrections)

| Documentation | Comparison with code |
| --- | --- |
| `README.md:L76-L84` calls the workflow catalogue complete and lists three precheck results. | `src/application/models/customer_workflow.py:L10-L14` also defines `SKIP_REQUIRES_RECOVERY`. `src/orchestration/transaction_processor.py:L177-L181` handles it distinctly. |
| `README.md:L191,L357` describes terminal files as fsynced. | `src/infrastructure/reporting/file_writer.py:L87-L94` flushes and attempts `os.fsync(...)`, then catches `OSError`. `src/web/reporter.py:L1382-L1389` uses best-effort fsync for event files. |
| `AGENTS.md:L81-L86` and `CLAUDE.md:L81-L86` prescribe `uv run ruff` and `uv run mypy`. `README.md:L473-L477` uses `uvx ruff`. | `pyproject.toml:L17-L22` declares only pytest-related dev packages. Neither Ruff nor mypy appears in the lock package inventory (commands 15 and 49). Reproducible availability of the prescribed commands is **UNVERIFIED**. Commands 12 and 74 found no tracked GitHub workflow or pre-commit configuration. |
| `README.md:L367-L398` describes the normal run report tree. | `src/infrastructure/sessions/export_service.py:L431-L438` and `src/application/use_cases/export_session.py:L23-L29` add a separate export tree and fallback root. The README list is incomplete as a repository-wide output inventory. |
| `.env.example` documents application switches and DB connection keys. | Command 27 lists its assignment names. Two optional readers outside that list are `DB_MAINTENANCE_NAME` at `src/infrastructure/database/operator_store.py:L147` and `PYTHON_DOTENV_DISABLED` at `src/infrastructure/config/environment.py:L27`. |

**PARTIAL:** these are the mismatches established in the audited documentation. Live UI descriptions, deployment permissions and browser-created files require runtime observations to settle.

## 2. Quality assessment

Severity estimates describe the consequence of changing the behavior. Static complexity observations are **suspected performance costs** until measured.

| ID | Status / severity | Finding and evidence |
| --- | --- | --- |
| **F17** | **VERIFIED / high** | Terminal persistence crosses multiple failure boundaries. `src/web/reporter.py:L1095-L1117` appends to memory, calls `self.file_writer.append_row(row)`, queues DB work, updates cached aggregates and writes metadata. `src/infrastructure/reporting/file_writer.py:L57-L60` writes CSV before JSONL. An exception after CSV but before JSONL can leave different committed prefixes. |
| **F18** | **VERIFIED / high** | Finalization affects business results. `src/application/services/account_runner.py:L81-L139` attempts report writing, pending DB work, syncer close, and summary printing through separate error paths. Lines 145–168 derive status and `return operator_id, status == "completed"`. Changing exception precedence can change both recorded status and the result returned to callers. |
| **F19** | **VERIFIED / medium** | Two large components span several responsibilities. `src/web/reporter.py:L627,L1023,L1295` defines `write_files`, `_add_row` and `_write_meta`. `src/infrastructure/database/operator_store.py:L361,L542,L846,L1008,L1096` handles provisioning, file import, row reads, schema migration, and upsert construction. The existing writer and syncer provide extraction boundaries. |
| **F20** | **VERIFIED pattern / medium** | Reporter memory grows with terminal history. `src/web/reporter.py:L113,L630,L652` retains `self.rows` and builds `[self.file_writer.public_row_payload(r) for r in self.rows]`. `src/infrastructure/reporting/file_writer.py:L97-L113` calls `asdict(row)` and rebuilds field order. **Suspected:** peak-memory and serialization costs during finalization. |
| **F21** | **VERIFIED pattern / medium** | Normal DB batch size is one at `src/application/services/account_runner.py:L11`. `src/infrastructure/database/operator_store.py:L605-L606,L783-L796,L853-L866` loops over payloads and checks prior state for positive quota deltas. **Suspected:** DB round trips contribute to elapsed time. Larger batches would change when writes become visible and what survives a failure. |
| **F22** | **VERIFIED pattern / medium** | `src/privacy.py:L14-L38` defines process-wide `_mask_nik` and `_private_values`. Line 61 sorts registered values inside `sanitize_text`. `src/config.py:L38-L48` applies masking while constructing a config. **Suspected:** repeated redaction work. Use separate test processes to compare different privacy settings. |
| **F23** | **VERIFIED / medium** | `src/application/dto/run_context.py:L68-L83` uses local time and `uuid.uuid4()`. `src/web/rate_limiter.py:L96-L97` uses a monotonic clock and random jitter. `src/application/use_cases/process_account.py:L53-L66` appends concurrent results in completion order. `src/infrastructure/database/operator_store.py:L479-L503` uses the reference month. Equal input strings alone do not fix these values. |
| **F24** | **VERIFIED pattern / medium** | `src/infrastructure/config/settings.py:L190-L191` splits the complete customer number input into a tuple. `src/application/use_cases/process_account.py:L26-L50` materializes configs and submits each account. The worker limit bounds active workers, while configured inputs, submitted work and retained reports still grow. **Suspected:** higher memory use for large inputs. |
| **F25** | **VERIFIED / low** | On the Python 3.14 floor, `src/infrastructure/reporting/analytics.py:L6,L105` still imports `typing.DefaultDict` beside `collections.defaultdict`. This is a localized annotation cleanup. No runtime speed benefit has been established. |
| **F26** | **VERIFIED / medium** | Similar-looking writes have different visibility contracts. `main.py:L187-L193` publishes by `temporary_path.replace(meta_path)`. `src/infrastructure/reporting/file_writer.py:L62-L69` writes JSON directly. Both the writer (lines 87–94) and `src/web/reporter.py:L1382-L1389` contain flush/fsync handling. Any shared helper must retain the caller’s formatting and exception policy. |
| **F27** | **VERIFIED / medium** | `tests/contract/test_reporter_aggregation.py:L160,L247,L292,L312,L397` already covers history visits, incremental indexing, prefix equivalence, fallback and initialization scans. `src/web/reporter.py:L1295-L1302` selects the cached calculator when valid. Adding a second cache requires evidence that the existing one misses a measured cost. |

**Top five findings.** Prior DB state affects writes (F4). Terminal outputs have distinct, observable write boundaries (F17). Current whole-system behavior lacks execution evidence (F7/F15). Cleanup affects account status and return values (F18). Retained rows and per-row DB writes are measurable candidates with unknown costs (F20/F21).

## 3. Modernization options

Effort and risk are estimates. Recommendations apply to the current compatibility constraint.

| Decision | Options, trade-offs, effort and risk | Recommendation |
| --- | --- | --- |
| Behavior-preservation safety net | **A. Extend mocked contracts** — small effort, low setup risk, misses real PostgreSQL semantics. **B. Combine existing contracts, deterministic file goldens, disposable PostgreSQL and a local test workflow** — medium/large effort, moderate fixture risk, covers both persistence destinations. **C. Compare existing operational reports** — small effort, high privacy and reproducibility risk, unknown prior DB state. | **B.** F4, F7, F15, F17 and F23 show why mocks or historical reports alone cannot establish equivalence. |
| Structure and layering | **A. Extract one responsibility behind an existing entry point** — medium effort, low/medium risk, preserves callers but takes several reviewable steps. **B. Reorganize the package tree at once** — large effort, high import, logging and recovery risk, gives a uniform layout sooner. | **A.** Keep `AccountRunner`, `TransactionReporter`, `DatabaseReportSyncer` and current import paths. Start with reporting projection. Extract SQL construction only where it yields a maintenance or measured benefit. F18, F19, F26. |
| Prepare for future DB input | **A. Characterize current parsed inputs and ordering at the existing account boundary** — small effort, low risk, defers source selection. **B. Add a DB-backed reader and source-selection switch now** — large effort and high behavioral risk, enables a second source sooner. | **A.** Freeze the current workload contract. Keep work acquisition separate from DB reads used by persistence. F3, F4, F10, F24. |
| Prepare for unified reporting | **A. Assert each current projection of a synthetic internal row** — medium effort, low risk, multiple formats remain. **B. Use one public schema for every destination immediately** — medium/large effort, high compatibility and privacy risk, fewer projection definitions. | **A.** The public writer masks fields, while DB sync projects the internal row. Assert both independently. F5, F12, F17. |
| Lint, format, types, CI and pre-commit | **A. Use existing pytest/uv tooling** — small effort and low setup risk, limited enforcement. **B. Pin dev tools and run stable checks in CI** — medium effort and setup risk, reproducible results on each proposed change. **C. Apply strict types and formatting to the full repo at once** — large effort and high review risk. | Keep **A** for the baseline. The owner approved **B for later**. See Future features. F14–F16, F25. |

## 4. Phases and acceptance gates

**F88 follow-up.** The confirmed-sale reporting repair runs before Phase 3. F89–F91 record the one-time and persistent file failure cases, including shop receipts and quota. [Repair evidence](../activities/2026-11-23-terminal-file-recovery.md)

**Crash recovery for pending quota.** F92–F94 cover the private journal, the PostgreSQL receipt and recovery after a hard stop. The operator guide includes the commands for confirmed and uncertain sales. [Quota recovery](../activities/2026-11-23-quota-crash-recovery.md)

**Phase QR · Make quota recovery easier to verify.** The four changes below are implemented on the Phase QR branch in separate commits. See F340–F344 for revisions, verification and open gates. [Phase QR evidence](../activities/2026-12-02-phase-qr-recovery-command.md) · [Original findings F147–F151](../activities/2026-11-26-quota-recovery-tool-findings.md)

- `list` shows enough to find the customer in the shop: the detail chosen in Q8, which run the item came from, and the start and finish times with labels (F150).
- `drain` with a **needs receipt check** item still open delivers the rest, then prints a short message naming the event and the next command, instead of a traceback (F147).
- An unknown event ID says whether the event belongs to another operator, is already settled, or doesn't exist, and names the operator to use (F148).
- `confirmed` checks the receipt time as chosen in Q9 (F149).
- Proof: new tests in `tests/contract/test_quota_crash_recovery.py`, the golden master, and a comparison of the shop run, report files and database writes. The private journal is the one exception to the CLI-only scope: staging a terminal row carries forward the checkpoint's `started_at` for the local list. Delivery continues to use `finished_at`; older journal rows can omit the start time. The task doc lists the command's output and exit codes.

**Phase 2 passed the local acceptance checks.** F84–F88 record the code change, test results, database and file comparisons, and one known partial-write risk. The reader guide’s README corrections (F16) belong in the documentation phase. [Phase 2 closeout](../activities/2026-11-23-phase-2-reporting.md)

For each implementation phase, capture the full suite before and after, including the exact command, named relevant tests, output, and exit status. Compare the baseline and candidate DB rows and report files, and include `git diff --stat`. Record pre-existing failures against their revision. An unexplained or unapproved difference blocks acceptance. Apply the owner-approved rule below to each comparison. [Phase 1 closeout](../activities/2026-11-23-phase-1-behavior-baseline.md#12-phase-1-acceptance)

**Gate rules.** These apply to every phase below.

- A gate must cite a re-runnable artifact: a tracked script, a recorded command with its exact arguments, or a file in the repository. A number quoted only in prose does not close a gate. If a claim cannot be reproduced from a tracked file or command, mark it **UNVERIFIED** here and in the phase note.
- After any module move, confirm that every test that patches the moved symbol by name still reaches it, and report the patch targets checked. A test that still passes because its stand-in stopped applying is a regression. The structure phases left 135 such tests; the repair is tracked in the [test migration plan](2026-11-29-plan-playwright-test-migration.md).
- Every full-suite comparison publishes the bad news as well as the good: tests vanished, new failures, tests now passing, skips before and after, and any failure whose cause changed. Do not report only the pass count.

| Phase | Goal, scope and tasks | Behavior change | Proof required to accept | Risk, mitigation and rollback | Size |
| --- | --- | --- | --- | --- | --- |
| **1. Establish the safety net (complete)** | Run the unmodified baseline in an isolated test checkout. Build synthetic fixtures, a loopback test workflow, disposable PostgreSQL, a strict comparator and the benchmark below. Production code is out of scope. | **No** | Full suite before/after. Verify independent workflow outcome, account/run status, DB state, output files and partial failures. Repeat the baseline twice. Prove the comparator detects a deliberate one-column DB difference and one-byte file difference. Record time and peak memory. | False goldens or accidental operational configuration. Use fresh processes, a checkout without operational dotenv files, loopback services and explicit fixture destinations. Revert the harness commit and dispose only of its test resources. | **L** |
| **2. Clarify report responsibilities (complete)** | Extract one projection or repeated writer operation after characterizing its byte layout and exceptions. Preserve entry points, row lists, file creation and intermediate writes. DB cadence and schemas are out. | **No** | Common gate plus `test_legacy_outputs`, `test_file_failure_does_not_advance_cache`, `test_terminal_row_persists_then_syncs_before_summary` and interrupted writes. Require identical file inventories, business-report bytes and DB rows. Apply the diagnostic checks below. | A helper might change masking, ordering or the primary error. Isolate one extraction per commit and revert on mismatch. F17, F19, F26. | **M** |
| **3. Isolate persistence and input boundaries (complete)** | Move operator table creation and quota SQL into a private module. Keep the manager responsible for provisioning, migration, monthly reset, prior-state lookup and commits. Test existing customer-list parsing, order and isolation. | **No** | Full suite, paired files and database rows, legacy migration, replay, older events, disabled DB and close failures. [Phase 3 results, F104–F107](../activities/2026-11-24-phase-3-customer-input-and-quota.md) | A change might commit a different subset or use a different month boundary. Seed previous rows, inject failures and revert the extraction as one commit. F4, F13, F18, F21. | **M** |
| **4. Make one measured improvement (complete)** | Measured report finalization, public-row projection and redaction. Changed one redaction function to skip impossible searches. | **No** | Full suites, byte and DB comparisons, recovery readback, and paired wall-time and peak-memory samples for reports and the whole dummy shop. [Phase 4 results, F108–F113](../activities/2026-11-24-phase-4-reporting-performance.md) | A report speedup may be too small to see in the whole shop. F110 records both process trees. F112 documents the extra browser-close event and its controlled repeat. Revert `9f1933d` to roll back. F20–F24, F27. | **M** |
| **5. Check the guide against the refactored code** ([complete; technical checks passed and owner accepted the guide](../activities/2026-11-25-operator-quick-guide.md)) | Re-run the examples from the reader guide, recheck references, and update any moved call sites. New tools, CI, a GUI, an API and DB-backed input belong in Future features. | **No** | Common gate. For every documented branch, retain a test or source reference and the recorded result. Have a reader use the guide to find the input list, terminal outcome and quota fields. | A refactor can leave correct code with incorrect instructions. Keep guide corrections with the matching phase evidence. Revert the documentation change independently if needed. F16, F28–F35. | **S** |

### Phase 1 acceptance procedure

1. **Prove the practice sale.** Run the unchanged entry point in an authorized training shop or a local test app with dummy data and disposable PostgreSQL 18. Use Python 3.14.2 for the first baseline. Verify the shop result independently, then check TaskBot’s status, file row, and quota row. Include a skip, unclear result, and out-of-stock run. Record exact versions and the tested revision. A local HTML branch test proves only that branch. F28–F30.
2. **Compare PostgreSQL, business files and paths exactly.** Restore the same starting data and use the same fixture settings, shop URL, clock, run ID and output root. Compare both tables’ column order, types, nullability, defaults, primary keys and every row. Require the complete relative-path inventory, including empty files. Compare every business-report byte, including `run_meta.json`, `workflow_events.jsonl` and `retries.jsonl`. Preserve URL values, filenames, delimiters and line endings. Report the first differing field or byte.
3. **Check what each diagnostic records.** The owner approved this rule on November 23, 2026 for `application.log`, `application.jsonl`, `database/database_events.jsonl` and failure screenshots. Require the expected log events, severity, count, run/operator/customer association, outcome and meaningful sequence, including retry order and the observed worker finish order. Clock readings, process IDs and the interleaving of independent workers may vary. For each expected screenshot, link the saved-artifact event to its failure, operator and customer, then inspect the image for the expected screen. A file-write error after a confirmed sale can leave the dashboard on screen. Verify the error in the log and the missing write in the files or DB. Missing events or screenshots, wrong screens and misplaced artifacts fail. Retain the original diagnostics. Other artifacts keep their existing comparison rules. F67, F72, F76–F83.
4. **Capture intermediate failure states.** Include disabled DB, no work, completion, terminal skip, processing error, worker failure, CSV-success/JSONL-failure, DB failure after local append, final flush failure and cleanup failure. Seed duplicate customer numbers and earlier/equal/later event times, prior-month rows and a legacy schema. Compare what persisted *at the point of failure* as well as at finalization. F4, F13, F17, F18.
5. **Measure time and memory.** Start with the small correctness examples. For reporting alone, benchmark 224 and 1,036 synthetic terminal rows as archive-informed sizes. Optionally add 10,000 rows as a stress test labeled separately. Run one warm-up and five measured repetitions per size on the same machine with the same DB starting state. Record wall time, output bytes, row count, raw samples, median and range. Measure the local workflow separately. Sample the simultaneous memory use of Python and its browser/driver children throughout the run, record the sampling interval and counter, and report DB memory separately. Keep history from F31 as context. It supplies no before/after speed comparison or peak-memory baseline.

#### Original readiness check

**November 23 starting point.** The table below records what was known before Phase 1 ran. The [Phase 1 closeout](../activities/2026-11-23-phase-1-behavior-baseline.md#12-phase-1-acceptance) gives the results and final decision.

| Question at the start of Phase 1 | Evidence available at that time |
| --- | --- |
| **F45 — VERIFIED in code. Which settings will a practice run use?** | The normal entry point calls `load_environment(dotenv_path=Path(__file__).resolve().with_name(".env"))` at `main.py:L273-L275`. The loader checks `PYTHON_DOTENV_DISABLED` before parsing that file and merges process variables last at `src/infrastructure/config/environment.py:L27-L35,L52-L54`. The browser opens `self.config.url_application` at startup and on recovery. See `src/infrastructure/config/settings.py:L40-L47`, `src/infrastructure/browser/playwright_session.py:L122-L131` and `src/application/services/session_recovery.py:L53-L70`. For the later practice run, start a clean process with file loading disabled, pass only dummy settings, and verify the practice-shop address, disposable DB and fresh output/profile directories before opening the browser. Merely having a file named `.env.test` does not select it. |
| **F46 — PARTIAL. Do we have a result to compare against?** | The existing reporter test reads a saved JSON example and checks selected values, e.g. `assert actual == json.loads(GOLDEN.read_text(encoding="utf-8"))[key]` at `tests/contract/test_reporter_aggregation.py:L131-L142`. The local browser test checks `outcome.success_confirmed` against a prepared page at `tests/integration/test_transaction_confirmation.py:L28-L38`. F43 records ten passing focused cases. The full test suite result, an independent practice-shop sale, matching DB rows and report files for a whole run, and a repeatable time and peak memory measurement are still **UNVERIFIED** for revision `2e781dc`. Capture them on this version before changing the application. |
| **F47 — VERIFIED for saved run summaries. Is there newer evidence?** | P08 counted one standard run summary dated November 21 and zero dated November 22 or 23 in this checkout. November 21 recorded 200 completions and 14 skips (F44). Whether anyone ran a different copy later is **UNVERIFIED**. The existing report supplies examples for the practice run. |

**Test environment chosen.** The owner had no practice shop. Phase 1 used the local dummy shop’s own receipts and a separate PostgreSQL instance. Independent confirmation of a live sale remains **UNVERIFIED**. [Phase 1 closeout](../activities/2026-11-23-phase-1-behavior-baseline.md#12-phase-1-acceptance)

**When to change the application.** On the reference revision, run the full test suite and record any existing failures. Run the same dummy cases twice from identical starting data. Check that one confirmed sale gives one terminal report row and the expected quota change, a skip gives zero quota increase, and an update revisits the same customer with just one final result. Compare the DB rows and file contents from both runs, and record elapsed time and peak memory. Investigate unexplained differences before using those results to judge a refactor. See F7, F13, F15, F42–F46 and the five steps above.

<details>
<summary>November 23 readiness checks, exact commands and selected output</summary>

##### P01

```powershell
Get-Content -LiteralPath AGENTS.md -Encoding UTF8
```

```text
**No claim without proof.**
```

##### P02

```powershell
git status --short --branch --untracked-files=all
```

```text
## modernize
 M .gitignore
?? docs/MODERNIZATION_PLAN.md
```

##### P03

```powershell
git rev-parse --short HEAD
```

```text
2e781dc
```

##### P04

```powershell
rg -n -A 14 '^### Phase 1 acceptance procedure|^## 5\. Risks and owner questions|^### What C7 and a fixture mean' docs/MODERNIZATION_PLAN.md
```

```text
398:### Phase 1 acceptance procedure
400-1. **Prove the practice sale.** Run the unchanged entry point in an authorized training shop or a local test app with dummy data and disposable PostgreSQL 18. Use Python 3.14.2 for the first baseline. Verify the shop result independently, then check TaskBot’s status, file row, and quota row. Include a skip, unclear result, and out-of-stock run. Record exact versions and the tested revision. A local HTML branch test proves only that branch. F28–F30.
404-5. **Measure time and memory.** Start with the small correctness examples. For reporting alone, benchmark 224 and 1,036 synthetic terminal rows as archive-informed sizes. Optionally add 10,000 rows as a stress test labeled separately. Run one warm-up and five measured repetitions per size on the same machine with the same DB starting state. Record wall time, output bytes, row count, raw samples, median and range. Measure the local workflow separately. Sample the simultaneous memory use of Python and its browser/driver children throughout the run, record the sampling interval and counter, and report DB memory separately. Keep history from F31 as context. It supplies no before/after speed comparison or peak-memory baseline.
```

##### P05

```powershell
rg -n -i 'phase 1|TaskBot' 'C:\Users\user\.codex\memories\MEMORY.md' | Select-String -Pattern 'safety net|current checkout|modernization plan|golden.master|phase 1 acceptance' | Select-Object -First 3
```

```text
(no output)
```

##### P06

```powershell
rg --files tests | rg -i 'golden|baseline|benchmark|fixture|test_transaction_confirmation'
```

```text
tests\integration\test_transaction_confirmation.py
```

##### P07

```powershell
rg -n '^\[|requires-python|pytest' pyproject.toml pytest.ini
```

```text
pyproject.toml:6:requires-python = ">=3.14"
pytest.ini:1:[pytest]
```

##### P08

```powershell
@'
from collections import Counter
from pathlib import Path
import re
days = Counter(m.parent.name[:8] for m in Path("reports").glob("*/*/*/*/run_meta.json")
               if re.fullmatch(r"\d{8}_\d{6}_[0-9a-f]{4}", m.parent.name))
print("latest saved run date", max(days, default="none"))
for day in ("20261121", "20261122", "20261123"):
    print(day, "run summaries", days[day])
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
latest saved run date 20261121
20261121 run summaries 1
20261122 run summaries 0
20261123 run summaries 0
```

##### P09

```powershell
git ls-files -- '*golden*' '*benchmark*' '*baseline*' '*junit*' '*compose*.yml' '*compose*.yaml'
```

```text
(no output)
```

##### P10

```powershell
rg -n -i 'golden|test_legacy_outputs|def .*benchmark' tests/contract/test_reporter_aggregation.py
```

```text
19:GOLDEN = Path(__file__).with_name("reporter_aggregation_legacy.json")
142:    assert actual == json.loads(GOLDEN.read_text(encoding="utf-8"))[key]
```

##### P11

```powershell
rg -n -i 'https?://|base_url|login_url|dashboard_url|env_file|dotenv|storage_state' main.py src/infrastructure/config src/orchestration/account_runner.py | ForEach-Object { $_ -replace 'https?://[^\s"\x27]+', '[URL]' } | Select-Object -First 45
```

```text
rg: src/orchestration/account_runner.py: The system cannot find the file specified. (os error 2)
main.py:275:    load_environment(dotenv_path=Path(__file__).resolve().with_name(".env"))
```

##### P12

```powershell
rg -n -i --glob '*.py' 'https?://|\bBASE_URL\b|\bLOGIN_URL\b|\bDASHBOARD_URL\b' src | ForEach-Object { $_ -replace 'https?://[^\s"\x27]+', '[URL]' } | Select-Object -First 50
```

```text
(no output)
```

##### P13

```powershell
rg --files src | rg 'account_runner|browser_session|login_page|session_recovery'
```

```text
src\application\services\account_runner.py
```

##### P14

```powershell
rg -n 'class |def test_|set_content\(|wait_for_transaction_outcome|success_confirmed' tests/integration/test_transaction_confirmation.py | Select-Object -Last 7
```

```text
35:    outcome = CekPenjualan(page).wait_for_transaction_outcome(timeout_ms=200)
38:    assert outcome.success_confirmed is (status == "completed")
```

##### P15

```powershell
rg -n -i 'static|golden|unverified|training shop' docs/MODERNIZATION_PLAN.md | Select-String -Pattern '^44[1-9]:' | ForEach-Object { $_.Line.Substring(0, [Math]::Min(350, $_.Line.Length)) }
```

```text
447:**Later decisions.** The owner identified the primary Lowokwaru recipe. The agreed area, retry and tie rules are in the database plan. The owner approved the six resulting dummy queues for the read-only preview (Database Q25). Before removing a file, SQL utility or old schema support, identify its users. Peak memory, deployed version, live schema, DB membership and C7
```

##### P16

```powershell
rg -n -i 'goto|\burl\b|storage_state|profile|\.login\(' src/infrastructure/browser/page_objects/login_page.py src/infrastructure/browser/playwright_session.py src/application/services/session_recovery.py src/application/services/account_runner.py | Select-Object -First 52
```

```text
src/application/services/session_recovery.py:68:        self.page.goto(self.config.url_application)
src/infrastructure/browser/playwright_session.py:122:        page.goto(self.config.url_application)
```

##### P17

```powershell
rg -n -i 'URL|WEBSITE|DOMAIN|HOST|DB_NAME|USER_DATA' src/infrastructure/config/settings.py main.py
```

```text
src/infrastructure/config/settings.py:43:        url_application = source.get("URL_APPLICATION", "").strip()
```

##### P18

```powershell
rg -n 'PYTHON_DOTENV_DISABLED|if load_env_file|os.environ|dotenv_path=Path' src/infrastructure/config/environment.py main.py | Select-Object -First 14
```

```text
src/infrastructure/config/environment.py:27:    disabled = os.getenv("PYTHON_DOTENV_DISABLED", "").casefold() in {
src/infrastructure/config/environment.py:30:    if load_env_file and not disabled:
main.py:275:    load_environment(dotenv_path=Path(__file__).resolve().with_name(".env"))
```

P09 searched tracked filenames. P10 found the saved JSON comparison by its use in a test. P11 also reported a missing source path. P13 located the account runner and P16 inspected the relevant browser paths.

The graph was used to locate the session and configuration code. The coverage check reported changed source metadata and excluded report files. The numbered reads above verified the cited source lines and the saved-run dates directly.

```text
search_graph({"project":"D-MyProject-TaskBot","name_pattern":"^(load_environment|main|login)$","limit":18})
  load_environment Function 15-54 11 9
```

```text
trace_path({"project":"D-MyProject-TaskBot","function_name":"D-MyProject-TaskBot.src.infrastructure.browser.page_objects.login_page.Login.login","direction":"inbound","depth":1,"limit":10})
  initialize_session 1
```

```text
get_code_snippet({"project":"D-MyProject-TaskBot","qualified_name":"D-MyProject-TaskBot.src.infrastructure.config.environment.load_environment"})
"start_line":15,"end_line":54
```

```text
check_index_coverage({"project":"D-MyProject-TaskBot","paths":["AGENTS.md","docs/MODERNIZATION_PLAN.md","main.py","src/infrastructure/config/environment.py","src/infrastructure/config/settings.py","src/infrastructure/browser/playwright_session.py","src/application/services/session_recovery.py","tests/integration/test_transaction_confirmation.py","tests/contract/test_reporter_aggregation.py","reports/2026/11/21/20261121_105030_7a95/run_meta.json"],"scopes":["tests","reports"],"scope_limit":8})
"freshness":"metadata_changed"
```

##### P19

```powershell
@'
from pathlib import Path
p = Path("docs/MODERNIZATION_PLAN.md")
s = p.read_text(encoding="utf-8-sig")
heading = "#### Ready to start implementation?"
assert s.count("\n" + heading + "\n") == 1
part = s.split("\n" + heading + "\n", 1)[1].split("\n### Future features\n", 1)[0]
for item in ("F45", "F46", "F47", "practice shop", "full test suite", "peak memory", "URL_APPLICATION"):
    assert item in part, item
assert 'source.get("URL_APPLICATION"' in Path("src/infrastructure/config/settings.py").read_text(encoding="utf-8")
assert 'with_name(".env")' in Path("main.py").read_text(encoding="utf-8")
assert 'os.getenv("PYTHON_DOTENV_DISABLED"' in Path("src/infrastructure/config/environment.py").read_text(encoding="utf-8")
print("Readiness section, three findings, baseline checks and three configuration references verified.")
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
Readiness section, three findings, baseline checks and three configuration references verified.
```

##### P20

```powershell
git diff --stat
```

```text
 .gitignore | 6 +++++-
 1 file changed, 5 insertions(+), 1 deletion(-)
```

P02 gave the same working-tree status before and after the documentation edit. The tracked diff above is the existing `.gitignore` change. Git lists the plan as untracked.

##### P21

```powershell
rg -n '^#### Ready to start implementation\?|^\*\*Owner input for the end-to-end check|^\*\*When to change the application|^\*\*P19\*\*|^## 0\. Owner' docs/MODERNIZATION_PLAN.md | ForEach-Object { $_.Substring(0, [Math]::Min(78, $_.Length)) }
```

```text
407:#### Ready to start implementation?
417:**Owner input for the end-to-end check.** Is there a practice shop where a
419:**When to change the application.** On the reference revision, run the ful
```

</details>

### Future features

The [database plan](2026-11-25-plan-database-customer-selection.md) and [project structure plan](2026-11-25-plan-project-structure.md) take the following proposals into separate, reviewable phases. The owner approved pinning development tools and adding CI in a future phase. The current revision changes documentation only.

| Idea | First small version | What must be true before adoption |
| --- | --- | --- |
| **Choose customers from the DB** | Document the existing operator-specific selection recipes first (F36–F38). Resolve the reversed headers, decide what the lowest priority means and which operator/region was intended, then trial a synthetic assigned list. | Compare membership, order, same-priority ties, duplicates, two regions, quota boundary and stop/skip behavior with the current configured list. Require separate approval before changing the source used by the runner. F4, F13, F23, F29, F36–F39. |
| **Make daily use easier** | Lowest-effort option: a desktop shortcut to a **local report viewer** so the operator can open a status/summary without opening the project. A small local GUI can later let an operator choose a practice workspace, review the list and open an operator-led workflow from one screen. Start with viewing finished runs and remaining work. A shortcut is simpler; a GUI is easier to browse but adds maintenance. | Ask an operator to find the last result and distinguish completed, skipped, failed and unfinished work. Use existing public report files. A write-capable operator workflow is a separate product decision. F12, F18, F31, F34. |
| **Separate database, backend API and UI** | If several people or machines need shared access, start with read-only summaries: the UI asks the backend for status and totals; the backend reads the approved data. Keep DB credentials on the backend and customer-level details out of summary responses. A hosted API adds access control, deployment and support work that a local viewer avoids. | Establish who can see which operator’s data and which reports are authoritative. Compare the API’s values with existing public reports for the same synthetic run. Keep raw session exports out of the API. F5, F12, F29, F32, F34. |
| **Pin dev tools and run checks automatically** | Later, pin approved Ruff and type-checker versions in the dev group; have CI run the existing tests and check changed modules. Optionally reuse those checks before commits. | Reproduce from a clean test checkout. Keep formatting separate from logic changes. Record commands, suite results and golden comparisons. F14–F16, F25. |
| **Unify reports or change durability** | Inventory the people and tools using each format first. Propose a versioned schema or new write policy separately. | Owner-approved migration, tests for partial writes, privacy checks and a rollback path. F5, F12, F17–F18, F21. |

### Documentation plan for future changes

| Deliverable | First version in this document | How a later revision earns acceptance |
| --- | --- | --- |
| **Query guide** | F36–F37 map every query family to a file and line, distinguish reads from maintenance writes, and record the two reversed region labels. | The owner identifies the intended inside/outside blocks per operator and whether rank 3 is selectable or merely displayed. Compare dummy cases for both regions, quota 5/6, month/day boundaries and tied sort keys. Record observed order and unresolved ties. Any SQL correction is a separate approved change. |
| **DB dictionary** | F39/F41 document the supplied PostgreSQL 18.4 snapshot and its two differences from fresh-table creation. | When the schema changes, compare a new schema-only export against B04/B11. Check names, types, defaults, nullability, primary keys, additional objects and ordinal positions. For a later approved test run, cover both layouts with synthetic rows. |
| **Dummy-input guide** | F38 shows which assignments are enabled and which are examples. | Add an explicitly synthetic inside/outside pair in a future test-fixture change. Show that the chosen list preserves order and that the operator label agrees with its test data. |
| **Run-result guide** | F40 gives a dated, aggregate-only worked example. | For the next authorized practice check, record the tested revision, expected sale and skip, displayed outcome, terminal counts, quota difference, remaining count and elapsed time. Keep historical evidence distinct from new test results. |

## 5. Risks and owner questions

**Phase 5.** The owner accepted the revised operator 2 example, closing the reader check. [Owner confirmation](../activities/2026-11-25-operator-quick-guide.md#f125--verified--the-owner-accepted-the-revised-guide) The full proposed mypy configuration also flags five expressions, including runtime guards. [Evidence and open items](../activities/2026-11-24-phase-5-reader-guide.md#open-items)

Likelihood and impact are planning estimates, grounded in the cited findings.

Risks of the follow-up work have their own tables: [project structure risks](2026-11-25-plan-project-structure.md#risks) (F132–F139) and [database risks](2026-11-25-plan-database-customer-selection.md#risks) (F140–F141). [Review of both plans](../activities/2026-11-25-plan-review-structure-and-database.md)

| Risk | Evidence | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| An empty DB hides an upsert or quota-reset regression. | F4, F13 | High | High | Seed prior state and compare every column, including unrelated rows affected by setup. |
| Final reports match while interruption or cleanup behavior changes. | F17, F18, F21 | High | High | Compare intermediate state and the primary exception at each failure boundary. |
| A permissive normalizer hides real output changes. | F12, F23 | High | High | Control volatile inputs, compare raw bytes, and document any residual gap. |
| Operational identity or session data enters a golden. | F9–F12, F22 | Medium | High | Generate synthetic inputs, session data and browser fixtures. Keep operational outputs out of the baseline. |
| A performance refactor breaks an existing incremental path. | F20, F27 | Medium | Medium | Retain fallback and history-visit tests, equality comparisons and whole-fixture benchmarks. |
| A green unit suite is presented as deployed workflow evidence. | F7, F15 | High | High | Publish separate outcomes for tests, local end-to-end execution and separately authorized deployed verification. |
| An operator settles a quota event wrongly during recovery: an unchecked `confirmed`, a wrong time or the wrong operator. There is no undo. | F147–F151 | Medium | High | Follow the revised guide; check the shop receipt before `confirmed` or `no-sale`. Phase QR adds clearer output and time checks (Q8–Q9). |

**What the owner has already answered.** PostgreSQL 18 and Python 3.14.2 are the proposed test baseline. `.env.test` is mostly dummy/example data. The supplied PostgreSQL 18.4 schema export is the reference for the existing table layout (F39/F41). F31 records historical timing; F2 records the uv migration date. Tooling and CI are approved for later. Other historical layouts and external report consumers are still unknown.

**Questions recorded before Phase 1.** Moved on 2026-11-26, word for word, to [Questions answered before Phase 1](2026-11-26-plan-owner-questions-and-answers.md#questions-answered-before-phase-1). The chosen dummy shop and starting quotas appear in the [Phase 1 notes](../activities/2026-11-23-phase-1-behavior-baseline.md#9-whole-app-test-in-the-local-dummy-shop).

**Later decisions.** The owner identified the primary Lowokwaru recipe. The intended outside-region query per operator, treatment of waiting rows, and order of exact ties still need a business decision. Before removing a file, SQL utility or old schema support, identify its users. Production peak memory, deployed version, live schema, DB membership and live sale confirmation remain **UNVERIFIED**.

**Audit history.** F39/F41 compared the supplied schema snapshot with the writer, and F31/F40 describe historical runs. Phase 1 later recorded the local benchmarks, row comparisons and independent dummy-shop receipts. [Phase 1 closeout](../activities/2026-11-23-phase-1-behavior-baseline.md#12-phase-1-acceptance)

## Evidence

Recorded command output and measurements moved to activity notes on 2026-12-01. The plan keeps the design, phases and gates; each note keeps the evidence verbatim.

- [Modernization command evidence](../activities/2026-11-23-command-evidence.md)
- [Modernization revision evidence](../activities/2026-11-23-revision-evidence.md)
- [Modernization SQL and November 21 evidence](../activities/2026-11-23-sql-and-november-21-evidence.md)
- [Modernization schema backup evidence](../activities/2026-11-23-schema-backup-evidence.md)
- [Modernization customer path evidence](../activities/2026-11-23-customer-path-evidence.md)
