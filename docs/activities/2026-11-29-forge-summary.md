# What is in forge on 2026-11-29

`forge` was at `2f6bbf9` when this summary was prepared. Merge and file history were checked with `git log --oneline --merges forge` and `git log --oneline forge -- <path>`. Runtime results below come from the linked evidence.

## Modernization

[Modernization plan](../plans/2026-11-23-plan-modernization.md)

### Completed for modernization

- **Phase 1.** Established the isolated dummy-shop baseline and golden-master checks. Merged in `111f070`. [Baseline evidence](2026-11-23-phase-1-behavior-baseline.md#12-phase-1-acceptance)
- **Phase 2.** Shared the retry report fields and verified interrupted writes and confirmed-sale recovery. `cd11c97`, `6371ed3` and `290780f`, merged in `111f070`. [Reporting evidence](2026-11-23-phase-2-reporting.md) · [Quota recovery evidence](2026-11-23-quota-crash-recovery.md)
- **Phase 3.** Separated operator SQL and checked customer input order and isolation. `e8053ef`, merged in `111f070`. [Input and quota evidence](2026-11-24-phase-3-customer-input-and-quota.md)
- **Phase 4.** Skipped impossible pattern searches during report redaction and measured report finalization. `9f1933d`, merged in `111f070`. [Performance evidence](2026-11-24-phase-4-reporting-performance.md)
- **Phase 5.** Checked the reader guide against the code. The owner accepted the revised operator guide. `beb593e` and `db5e95a`, merged in `111f070`. [Guide checks](2026-11-24-phase-5-reader-guide.md) · [Owner acceptance](2026-11-25-operator-quick-guide.md#f125--verified--the-owner-accepted-the-revised-guide)

### Important considerations for modernization

- **Evidence scope.** Phases 1–5 passed for the local dummy shop. Phase 4 reduced report-finalization time in its fixture. Whole-shop timing ranges overlapped. [Phase results](../plans/2026-11-23-plan-modernization.md#earlier-phase-results)
- **Recovery.** Receipt checks use each operator's own records and match the attempt by customer, status and approximate time. Keep ambiguous outcomes open. [Owner's receipt rules](../plans/2026-11-26-plan-owner-questions-and-answers.md#receipt-checks-and-reporting-approval)
- **CONTRADICTED · Future work.** The modernization plan still lists new interfaces and database customer selection as future work. The operator API and opt-in database input are present in `forge` at `2f6bbf9` and `9445a00`, respectively. Their rollout decisions are below. [Modernization status](../plans/2026-11-23-plan-modernization.md) · [Database selection](#database-customer-selection) · [Operator API](#operator-api)

### Pending or not implemented for modernization

- **Phase QR.** The recovery guide is updated. The proposed command and output changes await implementation and isolated verification under Modernization Q8–Q10. [Phase QR proposal](../plans/2026-11-23-plan-modernization.md#4-phases-and-acceptance-gates) · [Tool findings](2026-11-26-quota-recovery-tool-findings.md)
- **Two receipt outcomes and the open quota event.** The two attempts await operator-specific Rekap Penjualan checks. The open event also needs the appropriate recovery command once its outcome is verified. [Owner's receipt checks](../plans/2026-11-26-plan-owner-questions-and-answers.md#receipt-checks-and-reporting-approval) · [Recovery instructions](2026-11-23-quota-crash-recovery.md#what-to-do-after-an-interruption)
- **Operational evidence.** The production version, live schema, independently verified live sale outcomes and production peak memory remain unverified. They await operational checks. [Modernization open items](../plans/2026-11-23-plan-modernization.md#not-finished)
- **Tooling and compatibility.** Pinned tools and CI await planning under Modernization Q5. Outside-tool compatibility and deployment measurements await follow-up work and verification. [Modernization open items](../plans/2026-11-23-plan-modernization.md#not-finished) · [Owner answers](../plans/2026-11-26-plan-owner-questions-and-answers.md#modernization-plan-questions)

## Restructuring

[Project structure plan](../plans/2026-11-25-plan-project-structure.md) · [Split follow-up plan](../plans/2026-11-27-plan-split-process-single-nik.md)

### Completed for restructuring

- **R0.** Agreed on the glossary and service map. Merged in `254bfbf`. [R0 evidence](2026-11-26-structure-r0-glossary-and-code-map.md)
- **R1.** Set the safety rails for service moves. Merged in `5c38ca4`. [R1 evidence](2026-11-26-structure-r1-safety-rails.md)
- **R2.** Moved shared helpers. Merged in `10bf6ba`. [R2 evidence](2026-11-26-structure-r2-shared-helpers.md)
- **R3.** Consolidated puzzle solving. Merged in `a556074`. [R3 evidence](2026-11-26-structure-r3-puzzle-solving.md)
- **R4.** Moved the database service. Merged in `d9aed99`. [R4 evidence](2026-11-26-structure-r4-database-service.md)
- **R5.** Moved reporting and verified matched recovery after a forced post-commit exit. Merged in `d9aed99`. [R5 evidence](2026-11-26-structure-r5-reporting-service.md) · [Crash comparison](2026-11-26-owner-decisions-and-r5-crash-check.md#f204--verified--recovery-after-a-committed-sale-matches-on-r4-and-r5)
- **R6.** Consolidated browser and page automation. Merged in `4dcb8f9`. [R6 evidence](2026-11-26-structure-r6-web-automation.md)
- **R7.** Moved the business workflow. Merged in `7c80fb4`, with the additional web automation typing. [R7 evidence](2026-11-27-structure-r7-business-workflow.md) · [Typing evidence](2026-11-26-web-automation-strict-annotations.md)
- **R8.** Split large modules in eight iterations. Merges `f4326c2`, `f7ba8a3` (two iterations), `3a01704`, `54fd6b9`, `0aa1992`, `1b550ce` and `1d41413`. [R8 evidence by iteration](../plans/2026-11-25-plan-project-structure.md#not-finished)
- **R9 implementation.** Added the read-only `read_run_totals` operation and its contract test and removed the debug print. Merged in `1bd9fb6`. The usage guide merged in `0781fbd`. [R9 evidence](2026-11-27-structure-r9-read-only-api.md) · [Usage guide](../guides/how-to-use-taskbot.md)
- **R8 follow-up.** The split of `process_single_nik` was approved by the owner on 2026-11-29. It merged into `forge` on 2026-11-27 (`dd05657`). It extracts the attempt, error policy, confirmation and recovery steps. [Split evidence](2026-11-27-split-process-single-nik.md) · [Dated owner decision](../plans/2026-11-26-plan-owner-questions-and-answers.md)

### Important considerations for restructuring

- **Compatibility.** Existing commands and import paths stay available through R9. The precheck observer stays off the mypy strict list until the test plan under Structure Q31. [Structure decisions](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions)
- **Temporary pytest rule.** Structure Q13 and Modernization Q7 defer test migration. Keep existing tests and report failures by test ID and cause. Add tests with explicit approval. Ruff, mypy and the required golden master still gate acceptance. Structure Q32 allows evidenced moved-patch failures under its recorded limits. [Owner decisions](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions) · [Agent rules](../../AGENTS.md#match-checks-to-the-change)
- **Split evidence.** The golden master and 32 contract tests passed. Before and after, the same 55 full-suite tests failed. Structure Q34 allowed the documented changes to log function names and traceback frames. [Split comparisons and observable changes](2026-11-27-split-process-single-nik.md#f263--verified--tests-golden-master-and-logs)
- **CONTRADICTED · Branch status.** The owner Q&A still describes the R9 usage guide by its task branch. It merged into `forge` in `0781fbd` and awaits owner review. [Owner review items](../plans/2026-11-26-plan-owner-questions-and-answers.md#not-finished)

### Pending or not implemented for restructuring

- **R9 and its usage guide.** The merged work still awaits owner review. Consolidating CLI and API totals around one counting function awaits a later CLI change. [Owner review items](../plans/2026-11-26-plan-owner-questions-and-answers.md#not-finished) · [R9 open items](2026-11-27-structure-r9-read-only-api.md#open-items)
- **R10.** Removing compatibility imports waits for the owner to ask for it, confirm seven consecutive normal run days under Q15, and verify callers of the old paths before removal. [Structure phases](../plans/2026-11-25-plan-project-structure.md#phases-proof-and-rollback) · [Structure Q15](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions)
- **Test migration.** The deferred failures and strict typing of the precheck observer await the test plan and its approval. [Modernization Q7](../plans/2026-11-26-plan-owner-questions-and-answers.md#modernization-plan-questions) · [Structure Q13, Q31 and Q32](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions)

## Database customer selection

[Database plan](../plans/2026-11-25-plan-database-customer-selection.md)

### Completed for database selection

- **DB1 local examples.** The owner approved six queue orders for the read-only preview. The examples matched on SQLite and PostgreSQL. Merged in `253616c` and `c3ff125`. [DB1 evidence](2026-11-26-db1-owner-decisions.md)
- **DB2.** Added a read-only preview and an opening/closing comparison. Both operators completed the November 28 comparison. `dae6aa3`, `1bfae02` and `5bd9fcf`, merged in `cab8fbe`. [Preview evidence](2026-11-27-db2-customer-selection-preview.md) · [Operator comparison](2026-11-28-db2-db6-operator-comparison.md)
- **DB3 rehearsal.** Tested the reversible copy into a normalized schema on disposable data. `8606b82`, merged in `cab8fbe`. [DB3 evidence](2026-11-27-db3-customer-selection-schema-copy.md)
- **DB4 rehearsal.** Tested normalized writes and recovery using synthetic data. `0545211`, merged in `cab8fbe`. [DB4 evidence](2026-11-27-db4-writer-recovery-rehearsal.md)
- **DB5.** Tested two candidate indexes and kept the baseline indexes under the owner's thresholds. `50d6775`, merged in `cab8fbe`. [DB5 measurements](2026-11-27-db5-index-measurements.md)
- **DB6 rehearsal and comparison.** Rehearsed restart, fallback and restore. Added opt-in inside-Lowokwaru input and recorded both operators' manual-list comparisons. Rehearsal `d8b1422` merged in `cab8fbe`, followed by `9445a00` and fixes `d93b5bb` and `023b2e9`. [DB6 evidence](2026-11-27-db6-daily-input-rehearsal.md) · [Opt-in mode](2026-11-28-database-customer-source-test-mode.md) · [Operator comparison and fixes](2026-11-28-db2-db6-operator-comparison.md)

### Important considerations for database selection

- **Daily input.** The manual list remains the default. The opt-in queue uses the existing operator tables, a separate read-only login and the inside-Lowokwaru rules. Recovery is checked before selection. Daily cutover requires explicit owner approval. [Opt-in operation](2026-11-28-database-customer-source-test-mode.md) · [DB6 acceptance](2026-11-27-db6-daily-input-rehearsal.md#open-acceptance-items)
- **Ordering under limited stock.** All 30 manual entries were eligible. Operator 1 shared 11 of 15 entries with the opening database top 15. Operator 2 shared 2 of 15. Ranking affects which eligible customers are reached before stock runs out. [Operator comparison](2026-11-28-db2-db6-operator-comparison.md) · [December 1 resume note](../plans/2026-11-25-plan-database-customer-selection.md#resume-on-december-1-2026-wib)
- **CONTRADICTED · Branch status.** The database plan and test-mode note describe a test branch for opt-in input. Git shows the feature and both cannot-transact fixes in `forge`. The resume note's `023b2e9` refers to the November 28 checkpoint. [Database status and resume note](../plans/2026-11-25-plan-database-customer-selection.md) · [Test-mode note](2026-11-28-database-customer-source-test-mode.md)

### Pending or not implemented for database selection

- **Resume on December 1, 2026 (WIB).** Review the ranking differences with the owner and decide whether to authorize an inside-only pilot and for which operators. Daily cutover waits for its own explicit owner approval. [December 1 resume note](../plans/2026-11-25-plan-database-customer-selection.md#resume-on-december-1-2026-wib)
- **Broader selection.** Outside-Lowokwaru selection needs verified per-operator monthly sales totals and the monthly closure state. The three-month anomaly rule needs verified monthly customer history and implementation. [Rollout scope](../plans/2026-11-25-plan-database-customer-selection.md#resume-on-december-1-2026-wib)
- **Independent checks.** DB1 still needs a replay on a second machine, an operational machine and PostgreSQL session time-zone check, and a live schema comparison with the reference export. [Database open items](../plans/2026-11-25-plan-database-customer-selection.md#open-items)
- **Schema adoption and overlap cleanup.** Adoption of the normalized schema and writer and cleanup of cross-operator overlaps each require a separate owner decision. [Database decisions](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-plan-questions) · [DB6 fallback](2026-11-27-db6-daily-input-rehearsal.md#proposed-first-switch-and-fallback)

## Operator API

[Operator API plan](../plans/2026-11-28-plan-operator-api.md) · [A0–A5 activity](2026-11-28-operator-api-a0-a5.md)

### Completed for the operator API

- **A0.** Plan merge `62a8722` brought in the answers to API Q1–Q12. Implementation merge `2f6bbf9` brought in dependency commit `3b92cd9`, which locked FastAPI, Uvicorn and cryptography. [Owner answers](../plans/2026-11-26-plan-owner-questions-and-answers.md#operator-api-plan-questions) · [Dependency evidence](2026-11-28-operator-api-a0-a5.md#f282--verified--the-approved-dependencies-install-on-python-314)
- **A1 resolved by design.** The worker's child uses its own environment for settings, which made the proposed CLI settings seam unnecessary. `3044136`, merged in `2f6bbf9`. [Changes from the plan](2026-11-28-operator-api-a0-a5.md#changes-from-the-plan)
- **A2.** Added the `taskbot_app` schema, grants, undo and encrypted credential store. `df98d83` and the grants fix `e8faaa3`, merged in `2f6bbf9`. [Schema checks](2026-11-28-operator-api-a0-a5.md#f283--verified--the-schema-applies-and-undoes-cleanly-on-the-test-instance) · [Grants fix evidence](2026-11-28-operator-api-a0-a5.md#f291--verified--the-grants-file-and-the-import-script-failed-on-the-owners-first-run-now-fixed)
- **A3.** Added HTTP reads, auth, OpenAPI and Swagger UI. `dd114f8`, merged in `2f6bbf9`. [HTTP and Swagger evidence](2026-11-28-operator-api-a0-a5.md#f285--verified--the-http-contract-and-swagger-ui-driven-by-playwright)
- **A4.** Added settings updates, operator management, batches, and a one-time import. `dd114f8`, `8a93258` and import path fix `e8faaa3`, merged in `2f6bbf9`. [Intake and import evidence](2026-11-28-operator-api-a0-a5.md#f284--verified--intake-queue-retries-retention-and-import-on-postgresql)
- **A5.** Added a separate worker and launcher. The worker executes queued runs through the existing account runner. `3044136`, merged in `2f6bbf9`. [CLI/API comparison](2026-11-28-operator-api-a0-a5.md#f287--verified--the-same-customers-through-the-cli-and-through-the-api-give-the-same-result) · [Worker crash evidence](2026-11-28-operator-api-a0-a5.md#f288--verified--a-crash-after-the-shop-confirmed-a-sale-never-sells-twice)

### Important considerations for the operator API

- **The CLI is unchanged by the API merge.** The CLI still reads its existing dotenv settings. The API is loopback-only, and its data routes require a bearer token. Sales run in the separate worker process. [API activity and checks](2026-11-28-operator-api-a0-a5.md) · [HTTP app](../../src/api/http/app.py)
- **Keep `TASKBOT_SECRET_KEY`.** Back up the original key with the local bootstrap configuration. A lost or changed key makes the stored credentials unreadable and requires setting them again. The API uses a separate PostgreSQL login. [Setup guide](../guides/operator-api-guide.md#one-time-setup) · [API Q11](../plans/2026-11-26-plan-owner-questions-and-answers.md#operator-api-plan-questions)
- **Database queue and batch handling.** The API's database queue is off by default and waits for DB6 approval. Finished batches erase their customer numbers immediately and retain the counts-only summary for 90 days. A technical failure can return an item to pending for up to three total attempts. [API scope checks](2026-11-28-operator-api-a0-a5.md#f281--verified--no-restructuring-or-database-phase-blocks-this-work) · [API Q10–Q12](../plans/2026-11-26-plan-owner-questions-and-answers.md#operator-api-plan-questions)
- **Known pytest failures.** The final comparison reported the same 55 failing test IDs and causes and 22 new passes. Synthetic CLI and API runs matched on receipts, operator rows and reports. [Final suite comparison](2026-11-28-operator-api-a0-a5.md#final-full-suite-run) · [CLI/API evidence](2026-11-28-operator-api-a0-a5.md#f287--verified--the-same-customers-through-the-cli-and-through-the-api-give-the-same-result)
- **CONTRADICTED · Branch and setup status.** The plan, questionnaire and activity describe A0–A5 on the feature branch. Git shows the merge `2f6bbf9`. The activity's initial schema status is also superseded by F291, which records the owner's backup and schema application, plus the first grants and import attempts failing. The fixes passed on a disposable database with synthetic values. [Plan status](../plans/2026-11-28-plan-operator-api.md) · [Owner review items](../plans/2026-11-26-plan-owner-questions-and-answers.md#not-finished) · [F291 evidence](2026-11-28-operator-api-a0-a5.md#f291--verified--the-grants-file-and-the-import-script-failed-on-the-owners-first-run-now-fixed)
- **CONTRADICTED · Draft HTTP contract.** The plan lists `PUT /v1/settings` and requires a token for Swagger UI and OpenAPI. The merged settings update uses `PATCH`. Swagger UI and OpenAPI are available without a token when docs are enabled. [Plan phases](../plans/2026-11-28-plan-operator-api.md#phases-proof-and-rollback) · [Swagger plan](../plans/2026-11-28-plan-operator-api.md#swagger-and-openapi) · [Implementation notes](2026-11-28-operator-api-a0-a5.md#changes-from-the-plan)

### Pending or not implemented for the operator API

- **A0–A5 review and operational setup.** Owner review is still open. Successful retries of grants and import on the operational database await owner confirmation. [Owner review items](../plans/2026-11-26-plan-owner-questions-and-answers.md#not-finished) · [F291 evidence](2026-11-28-operator-api-a0-a5.md#f291--verified--the-grants-file-and-the-import-script-failed-on-the-owners-first-run-now-fixed)
- **Worker supervisor.** The supervisor loop awaits an end-to-end dummy-shop check. Claiming, interruption recovery and the execution child have separate evidence. [API open items](2026-11-28-operator-api-a0-a5.md#open-items)
- **A6.** Quota recovery, database init and sync-report over HTTP await a decision on worker delegation or writer-login execution, implementation and recovery comparisons. API database-queue runs also await DB6 cutover. [A6 acceptance](../plans/2026-11-28-plan-operator-api.md#phases-proof-and-rollback) · [API open items](2026-11-28-operator-api-a0-a5.md#open-items)
- **A7.** The one-operator pilot awaits setup, a GUI using the approved API contract, and normal-day comparisons with operator reports and receipt spot checks. [A7 acceptance](../plans/2026-11-28-plan-operator-api.md#phases-proof-and-rollback) · [API plan open items](../plans/2026-11-28-plan-operator-api.md#open-items)
- **Later CLI and worker changes.** A move to database-backed CLI settings or an API client awaits the pilot and an owner decision. Safe cancellation between customers and shared composition work remain future work. [API plan open items](../plans/2026-11-28-plan-operator-api.md#open-items)

## Being done now (2026-11-29)

The November 29 orchestration brief assigns these tasks and review steps.

- **T1.** Operator API usage guide in 5W1H form.
- **T2.** Playwright test migration plan.
- **T3.** This summary and the split approval record.
- **T4.** GUI plan.
- **Review and merge.** A second agent reviews the deliverables. The lead merges reviewed work into `forge`.
