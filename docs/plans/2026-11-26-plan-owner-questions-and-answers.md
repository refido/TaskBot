# Owner questions and answers · Every decision the plans wait on

- **What this is.** The central record of owner questions, answers and outstanding work across the TaskBot plans. The [open-items list](#everything-still-open) links each item to its evidence and any recorded decision.
- **How the questions are named.** Each question keeps its number from the plan it came from, with the plan’s name in front: **Modernization Q8** is Q8 of the modernization plan. Inside a plan file, “Q8” still means that plan’s Q8.
- The owner answered all nine questions on November 26. R4 and the six DB1 queues are approved. The owner approved R5 after the crash comparison passed. [Recorded answers](#owner-answers-recorded-on-november-26)
- On November 27, the owner approved the annotation import approach in Structure Q33 and provided sales-list screenshots. The two individual receipt outcomes remain unverified. [Structure Q33](#project-structure-plan-questions) · [Receipt evidence](#receipt-checks-and-reporting-approval)
- On November 27, the owner answered Structure Q34–Q36 (all yes), asked to remove the remaining debug prints, and asked for a usage guide of the restructured system and its API before R10. [Structure questions](#project-structure-plan-questions)
- **2026-11-29.** The split of `process_single_nik` was approved by the owner on 2026-11-29. It merged into `forge` on 2026-11-27 (`dd05657`). [Activity doc](../activities/2026-11-27-split-process-single-nik.md)
- **First database deliverable.** [DB1 dummy queues and recovery evidence](../activities/2026-11-26-db1-owner-decisions.md).

## Waiting on the owner

### Not finished

- **Reviews and operational confirmations.** Review the merged R9 work and usage guide, review the merged A0–A5 work and confirm the operational setup retries, and verify the two receipt outcomes. [Restructuring](#restructuring) · [Operator API](#operator-api) · [Receipt checks](#receipt-checks-and-reporting-approval)

### Questions

- **Test migration.** Q4–Q11 are answered on 2026-12-25 (DEC-109). A new approval is needed only when the repo harness is to replace the external golden master. [Test migration Q4–Q11](#test-migration-q4--when-should-the-repo-harness-become-the-gate)
- **Database selection.** The December 1 decision on an inside-only pilot was overtaken by the DB6 cutover approval of 2026-11-30. Reviewing the ranking order is optional and belongs to API Q15. [DB6 approval](#db6-daily-cutover-approval) · [API Q15](#operator-api-q15--queue-preview-order)
- **Operator API and GUI.** API Q15 and Q16 and GUI Q1, Q2, Q4 and Q5 are open since 2026-12-02. API Q13 and Q14, GUI Q3 (DEC-052) and GUI Q6 (DEC-084) are answered. [API questions](#operator-api-q15--queue-preview-order) · [GUI questions](#gui-plan-questions) · [GUI open items](#gui)
- **A6 execution.** Answered on 2026-12-02: worker delegation (DEC-045). [A6 activity open items](../activities/2026-11-28-operator-api-a0-a5.md#open-items)
- **Added on 2026-12-05.** API Q17–Q20 (Rekap reconciliation data, the error-status redesign, customer numbers in `summary.json`, small follow-ups), Database Q26 (deduplication privileges), Test migration Q12 (leftover test databases) and Packaging Q1–Q5. GUI Q3 is answered by DEC-052. [API Q17](#operator-api-q17--end-of-run-rekap-reconciliation) · [Packaging questions](#packaged-backend-plan-questions) · [Handoff](../handoff/2026-12-05-handoff.md#4-decisions)
- **Added on 2026-12-15.** API Q28 (retry on the same day after a technical error), answered yes the same day (DEC-087), and Rekap pilot Q3 (the matching limits, after pilot 6). API Q18 and Q27 are answered by DEC-086. [API Q28](#operator-api-q28--retry-on-the-same-day-after-a-technical-error) · [Rekap pilot Q3](#rekap-pilot-q3--approve-the-rekap-matching-limits)
- **Added on 2026-12-16.** Status Q1–Q4 (status mapping). [Status questions](#status-mapping-questions)
- **Added on 2026-12-17.** GUI Q7 (the mascot palette for the GUI). [GUI Q7](#gui-q7--should-the-gui-use-the-mascot-palette) · [Palette plan](2026-12-17-plan-gui-mascot-palette.md)
- **Added on 2026-12-14.** API Q27 (a covered or minimized browser window), Test migration Q15 (ports blocked by Firefox) and Lifecycle Q1 (run ownership and the launcher). GUI Q6 was added and answered the same day. [Handoff](../handoff/2026-12-14-handoff.md#4-what-needs-you-most-urgent-first)
- **Added on 2026-12-21.** Publication Q1–Q3 (license, push, numbers in the test history), Privacy Q1 (leftover Orca index), Structure Q37 (R11–R13), API Q29 (closing A7) and Parity Q22 (order of the remaining packages). After the W01 publication check the same day, Publication Q1–Q3 were corrected and Publication Q4 (the target application's name and hosts) was added. [Publication questions](#publication-and-privacy-questions) · [Structure Q37](#structure-q37--scope-of-r11-to-r13) · [API Q29](#operator-api-q29--close-the-a7-pilot-with-the-evidence-that-exists) · [Parity Q22](#parity-q22--order-of-the-remaining-parity-packages) · [Handoff](../handoff/2026-12-21-handoff.md) · [W01 note](../activities/2026-12-21-w01-publication-check.md) W15 added Lifecycle Q2 (the stop budget when no GUI can confirm a force stop). [Lifecycle Q2](#lifecycle-q2--keep-170-seconds-for-the-customer-when-no-gui-can-confirm-a-force-stop)
- **Answered on 2026-12-22.** Publication Q3 yes and Publication Q4 no (DEC-093). The original `forge` and every branch made from it must never be pushed, so Publication Q2 now waits for the SHA of a separate sanitized snapshot. [Publication questions](#publication-and-privacy-questions) · [Push rule](../activities/2026-12-22-publication-push-rule.md) · [Snapshot](../activities/2026-12-22-publication-sanitize.md#publication-snapshot)
- **Added on 2026-12-22.** Rekap pilot Q4–Q6: continue after a sign-out, start a run while a hold is open, and the hold limits. [Rekap pilot Q4](#rekap-pilot-q4--continue-after-the-shop-signs-out)
- **Answered on 2026-12-22.** Rekap pilot Q4 yes, as the default (DEC-094). Q5 and Q6 stay open. [Change](../activities/2026-12-22-login-after-hold.md)
- **Ditambahkan 2026-12-22.** Rekap pilot Q7–Q10: login otomatis untuk recovery, recovery saat run antre, masa tunggu keputusan, serta recovery paralel dan saat idle. Status 2026-12-24: Q7 dan Q8 dijawab, Q9 dan Q10 belum. [Rekap pilot Q7](#rekap-pilot-q7--login-otomatis-khusus-untuk-recovery) · [Rencana](2026-12-22-plan-automatic-recovery.md)
- **Ditambahkan 2026-12-22, audit lintas plan.** Rekap pilot Q11 (bukti detail lebih dari satu halaman), Database Q27 (pengisian mundur riwayat bulanan), Structure Q38 (menggantikan Q37), GUI Q8 (arti persetujuan heartbeat) dan GUI Q9 (tutup versi web). Koordinator menanyakan Rekap pilot Q8 dan Q11 kepada owner pada hari itu. Status 2026-12-24: Q8 dijawab ya (DEC-096), untuk Q11 owner belum punya contoh, dan Database Q27 tidak (DEC-101). Structure Q38, GUI Q8 dan GUI Q9 belum dijawab. [Pertanyaan mana menahan apa](../activities/2026-12-22-plan-audit.md#pertanyaan-material)
- **Ditambahkan 2026-12-23.** Database Q28 (kapan hitungan mulai lagi setelah kustomer dikembalikan dari aturan tiga bulan). Sudah ada pilihan bawaan, jadi tidak menahan apa pun. [Database Q28](#database-q28--hitungan-setelah-kustomer-dikembalikan)
- **Ditambahkan 2026-12-23, perawatan database.** Database Q29 (apakah perintah `sync-report` yang lama ikut diamankan). [Database Q29](#database-q29--mengamankan-perintah-sync-report-yang-lama)
- **Dijawab 2026-12-23.** Database Q27 tidak (DEC-101): riwayat bulanan tidak diisi mundur. Database Q29 ya (DEC-102): perintah `sync-report` ikut diamankan. [Database Q27](#database-q27--pengisian-mundur-riwayat-bulanan-sebelum-arsip-1-januari) · [Database Q29](#database-q29--mengamankan-perintah-sync-report-yang-lama) · [Perubahan](../activities/2026-12-23-sync-report-command.md)
- **Ditambahkan 2026-12-24.** Parity Q23 (nomor kustomer di profil browser saat penjualan). Tidak menahan apa pun. [Parity Q23](#parity-q23--nomor-kustomer-di-profil-browser-saat-penjualan) · [Rekap pilot Q11](#rekap-pilot-q11--bukti-detail-rekap-lebih-dari-satu-halaman) mendapat koreksi: capture dengan pencarian belum bisa menjadi buktinya.
- **Dijawab 2026-12-24.** Rekap pilot Q7: recovery tetap tanpa login otomatis, dengan fallback manual (DEC-105). Q5, Q6, Q9 dan Q10 tetap belum dijawab. [Rekap pilot Q7](#rekap-pilot-q7--login-otomatis-khusus-untuk-recovery) · [Prioritas berikutnya](../handoff/2026-12-24-handoff.md#prioritas-berikutnya)
- **Ditambahkan dan dijawab 2026-12-24, waktu tunggu.** Waits Q1–Q3 (empat waktu tunggu yang bisa diatur, #25): ya untuk keempatnya, diatur dari API, GUI dan `.env`, dan nilai yang salah diganti bawaan dengan peringatan (DEC-107). [Waits Q1–Q3](#wait-time-questions) · [Perubahan](../activities/2026-12-24-configurable-waits.md)
- **Ditambahkan dan dijawab 2026-12-24, mode privasi nomor kustomer.** GUI Q10 (sampai kapan mode ini mati) dan GUI Q11 (nomor di Recovery), dijawab hari itu (DEC-108). [GUI Q10](#gui-q10--sampai-kapan-mode-privasi-mati) · [Perubahan](../activities/2026-12-24-gui-number-privacy-mode.md)
- **Dijawab 2026-12-25.** Test migration Q4–Q11 (gerbang tes, Swagger offline, CI, tes lama, jam tetap, urutan jurnal dan tes 100 ms): pilihan 2, "Perkuat bukti lokal dan dukung Swagger offline" (DEC-109). Golden master eksternal tetap wajib. [Test migration Q4](#test-migration-q4--when-should-the-repo-harness-become-the-gate) · [Perubahan](../activities/2026-12-25-test-gate-evidence.md)
- **Ditambahkan 2026-12-24, adopsi skema.** Database Q30 (adopsi skema dan penulis ternormalisasi, #20). Owner meminta gladinya lebih dulu (DEC-106), dan gladi itu selesai. Ya atau tidaknya belum dijawab dan tidak menahan apa pun. [Database Q30](#database-q30--adopsi-skema-dan-penulis-ternormalisasi) · [Gladi](../activities/2026-12-24-queue-adoption-rehearsal.md)
- **Ditambahkan 2026-12-25, login worker.** Database Q31 (login berhak terbatas untuk `DB_USER`, #23). Tidak menahan apa pun. [Database Q31](#database-q31--login-worker-dengan-hak-terbatas) · [Bukti](../activities/2026-12-25-maintenance-least-privilege.md)
- **Dijawab 2026-12-25, paket backend.** Packaging Q1, Q2 dan Q4 untuk pilot, dan Q3 untuk sekarang: paket uji lokal di PC ini, tanpa sertifikat dan tanpa dibagikan. Q5 ditunda dan rancangannya ada di plan (DEC-110). Yang masih terbuka: batas ukuran (Q2), dan jalur serta sertifikat untuk rilis (Q1, Q3). [Pertanyaan](#packaged-backend-plan-questions) · [Pilot](../activities/2026-12-25-packaged-backend-pilot.md)
- **Ditambahkan 2026-12-25, ukuran setup dan Narrator.** Operator API Q30 (Python 3.14.9, karena memori run panjang), GUI Q12 (batas waktu start pertama) dan GUI Q13 (perbaikan untuk Narrator), dan angka baru untuk GUI Q1 (#22). Tidak menahan apa pun. [Operator API Q30](#operator-api-q30--python-diperbarui-ke-3149) · [GUI Q12](#gui-q12--batas-waktu-start-pertama) · [Hasil pengukuran](../activities/2026-12-25-deployment-measurements.md)

### Confirmations

The owner approved the test migration plan and `pytest-html` on 2026-11-29, and the work finished on 2026-12-01. The owner approved DB6 daily cutover on 2026-11-30. R10 is done (DEC-069). Normalized schema and writer adoption and any customer-overlap cleanup each await their own owner decision. [Test migration answers](#test-migration-plan-questions) · [Restructuring](#restructuring) · [DB6 approval](#db6-daily-cutover-approval)

#### DB6 daily cutover approval

On 2026-11-30 the owner said “Approved” for DB6 daily cutover to database-queue runs through the API. The owner gave no further scope. The first live request at 11:07 WIB was `POST /v1/runs` in database mode with `area: inside`, `operator_ids: [operator_01, operator_02]` and `max_items: 5000`. Outside runs still depend on caller-supplied confirmed monthly sales and closure state under D2. The owner also reported applying migration `db_query/migrations/005-run-area.sql` to the live database. [Live follow-up](../activities/2026-11-30-api-run-all-and-database-switch.md#live-follow-up-2026-11-30)

<!-- markdownlint-disable-next-line MD033 -- retain the November 29 handoff link -->
<a id="everything-still-open-as-of-2026-11-29"></a>
<!-- markdownlint-disable-next-line MD033 -- retain the November 30 handoff link -->
<a id="everything-still-open-as-of-2026-11-30"></a>

## Everything still open

**Current order of work:** the [December 24 handoff](../handoff/2026-12-24-handoff.md#prioritas-berikutnya).

Last checked on 2026-12-21, with the order of urgency and three corrections from the [December 22 audit](../activities/2026-12-22-plan-audit.md#3-urutan-urgensi-semua-pekerjaan-terbuka). Entries marked **Done** stay only so older links keep their context. For status, priority and gates, use the [December 21 open-work register](../activities/2026-12-21-plan-handoff-recap.md#2-open-work-register), which also covers the plans written after this list. The [December 14 handoff](../handoff/2026-12-14-handoff.md#4-what-needs-you-most-urgent-first) keeps the older order of urgency.

### Modernization

- **Phase QR** — **Done** on 2026-12-02: recovery list details, blocked-drain guidance, event ID diagnostics and the receipt-time guard. [Evidence, F340–F344](../activities/2026-12-02-phase-qr-recovery-command.md) · [Modernization Q8–Q10](#modernization-plan-questions)
- **Operator 1 receipt** — Check the matching receipt in the operator's account. Compare status and approximate time with the attempt log and terminal record. If a complete check shows no sale, the proposed correction needs a separate approved task and a backup. [Recovery finding](../activities/2026-11-26-quota-recovery-tool-findings.md#f151--unverified--one-recovered-sale-may-have-the-wrong-time-or-may-not-be-a-sale) · [Operator 1 evidence](#operator-1-receipt-result) · [Modernization Q10](#modernization-plan-questions) · [Modernization Q12](#modernization-q12--verify-the-recovered-sale)
- **Operator 2 receipt and open quota event** — Check the correct operator, customer and date range. Once the result is verified, use the matching `confirmed` or `no-sale` recovery action. Leave an ambiguous outcome open. [Recovery findings](../activities/2026-11-26-quota-recovery-tool-findings.md#open-items) · [Modernization Q13](#modernization-q13--check-the-operator-2-receipt)
- **Production version** — Confirm the deployed revision with operational evidence. [Modernization open items](2026-11-23-plan-modernization.md#not-finished) · [Modernization Q1](#modernization-plan-questions)
- **Live sale evidence** — Independently verify live outcomes when authorized, including checking receipts against run results. The two specific recovery attempts are tracked above. [Modernization risks](2026-11-23-plan-modernization.md#5-risks-and-owner-questions) · [Modernization Q1](#modernization-plan-questions)
- **Deployment measurements** — Production peak memory and deployment timing still need operational measurement. Whole-shop timings from the local baseline overlapped. [Forge evidence scope](../activities/2026-11-29-forge-summary.md#important-considerations-for-modernization) · [Modernization Q1 and Q5](#modernization-plan-questions)
- **Pinned tools and CI** — The owner approved later work. Plan the tool pins, CI environment, representative dummy inputs and time and memory targets. Retain runtime guards and compare checks before adopting stricter settings. [Tooling proposal](2026-11-23-plan-modernization.md#future-features) · [Modernization Q5](#modernization-plan-questions)
- **Alternate historical schema fixtures** — Wait for the owner to identify the historical table layouts in scope and supply representative schema inputs. Build synthetic fixtures for those layouts. [Modernization whole-app coverage](2026-11-29-plan-playwright-test-migration.md#future-tests-and-verification) · [Modernization Q3](#modernization-plan-questions)
- **New load benchmarks** — Wait for the owner to agree on representative dummy data sizes, workload and runtime and peak-memory targets. Use those inputs for repeatable comparisons. [Modernization whole-app coverage](2026-11-29-plan-playwright-test-migration.md#future-tests-and-verification) · [Modernization Q5](#modernization-plan-questions)
- **Deferred mypy diagnostics** — Review scope for the five `[redundant-expr]` findings before adopting the full proposed settings. Keep runtime guards under Modernization Q5. Any change to validation needs its own behavior decision. [Phase 5 tooling findings](../activities/2026-11-24-phase-5-reader-guide.md#f117--verified--which-pyproject-settings-earned-their-place) · [Modernization Q5](#modernization-plan-questions)
- **Outside-tool and report compatibility** — Inventory external consumers of SQL utilities, schema layouts, reports and diagnostic outputs before any removal, report unification or durability change. Keep existing readers working and require owner approval for a migration. Old import and command callers are tracked under R10. [Modernization risks](2026-11-23-plan-modernization.md#5-risks-and-owner-questions) · [Modernization Q3](#modernization-plan-questions) · [Structure Q6](#project-structure-plan-questions) · [Database Q6–Q7](#database-plan-questions)
- **Historical Markdown anchors** — Repair the older modernization links recorded in F154. [Link findings](../activities/2026-11-26-centralize-owner-questions.md#f154--verified--three-anchor-links-in-the-modernization-plan-were-already-broken)
- **Workspace Markdown diagnostics** — The owner reported Problems entries only after opening the file. Confirm whether the automatic workspace task can surface them on folder open. [Workspace check](../activities/2026-11-25-markdownlint-workspace.md#open-items) · [Documentation Q2](#documentation-q2--confirm-the-vs-code-markdown-check)
- **Ruff VS Code task** — Separately verify that the Ruff task runs from VS Code. Check the automatic task setting when verifying folder-open behavior. [Ruff open items](../activities/2026-11-24-ruff-lint-format.md#open-items) · [VS Code automatic tasks](../activities/2026-11-25-markdownlint-workspace.md#f129--verified--folder-open-tasks-never-ran-automatic-tasks-are-off)
- **Local Ruff format on save** — If the owner wants it, select Ruff as the Python formatter and enable format on save in the local VS Code settings. [Ruff open items](../activities/2026-11-24-ruff-lint-format.md#open-items)
- **Ruff file-count discrepancy** — The Markdown workspace activity leaves the differing Ruff format and lint file counts unexplained. Verify the file selection if this difference persists. [Workspace findings](../activities/2026-11-25-markdownlint-workspace.md#open-items)
- **Obsolete global mypy setup** — Review local cleanup of the unused Python 3.12 global mypy setup. End any orphaned `dmypy` process from the old extension. [mypy open items](../activities/2026-11-24-mypy-typecheck.md#open-items)
- **Historical Ruff and mypy app comparisons** — **UNVERIFIED.** The two activity records lack paired before/after whole-app comparisons for their changes. This evidence gap covers report files and database rows. [Ruff open items](../activities/2026-11-24-ruff-lint-format.md#open-items) · [mypy open items](../activities/2026-11-24-mypy-typecheck.md#open-items)

### Restructuring

- **R9 review** — Owner review of the merged read-only `read_run_totals`, its contract test and the removed debug print is pending. [R9 status](2026-11-25-plan-project-structure.md#not-finished) · [Structure Q36](#project-structure-plan-questions)
- **R9 usage guide review** — The guide is merged as `0781fbd` and awaits owner review. [Forge status](../activities/2026-11-29-forge-summary.md#important-considerations-for-restructuring) · [Usage guide](../guides/how-to-use-taskbot.md)
- **Shared totals rule** — When the CLI is next changed, have `_print_run_summary` call `read_run_totals` so both entry points use one definition. [R9 open items](../activities/2026-11-27-structure-r9-read-only-api.md#open-items) · [Structure Q36](#project-structure-plan-questions)
- **R10 compatibility imports and commands** — **Done** on 2026-12-08 under DEC-069: the old import paths are removed, and the empty folders were cleaned up on 2026-12-12. [R10 note](../activities/2026-12-08-structure-r10-cleanup.md) · [Structure Q5, Q11 and Q15](#project-structure-plan-questions)
- **Package naming** — Decide after restructuring whether to propose renaming `src`. A rename would need its own plan. [Structure Q12](#project-structure-plan-questions)
- **Shared helper names** — Decide separately whether to give the modules moved in R2 more descriptive names. [R2 open items](../activities/2026-11-26-structure-r2-shared-helpers.md#open-items)
- **Deferred strict typing** — Finish annotations for shared logging and remaining puzzle, database and reporting modules before adding them to the strict list. The test-dependent observer and recovery work is tracked under [Test migration](#test-migration). [R2](../activities/2026-11-26-structure-r2-shared-helpers.md#open-items) · [R3](../activities/2026-11-26-structure-r3-puzzle-solving.md#open-items) · [R4](../activities/2026-11-26-structure-r4-database-service.md#open-items) · [R5](../activities/2026-11-26-structure-r5-reporting-service.md#open-items)
- **Remaining dashboard extraction** — Revisit the customer-type and NIB methods after the test migration replaces patches on `dashboard_page` for `expect` and `log_print`. [R8 first dashboard split](../activities/2026-11-27-structure-r8-split-dashboard-page.md#open-items) · [Structure Q32](#project-structure-plan-questions)
- **Guide source links** — When a later phase moves or edits a cited module, refresh the guide's line links and rerun the recorded link check. [R0 guide maintenance](../activities/2026-11-26-structure-r0-glossary-and-code-map.md#open-items)
- **Split follow-up verification** — The split and its contract tests are approved and merged. The follow-up plan calls for the operator to observe the first normal daily run after adoption. That operational observation has no recorded result in the split evidence. The representative synthetic routes are tracked under [Test migration](#test-migration). [Split plan](2026-11-27-plan-split-process-single-nik.md#who) · [Split evidence](../activities/2026-11-27-split-process-single-nik.md#f263--verified--tests-golden-master-and-logs) · [Structure Q34–Q35](#project-structure-plan-questions)

### Database customer selection

- **December 1 ranking and inside-only pilot** — Overtaken by the DB6 cutover approval of 2026-11-30. What stays optional is a review of the order under limited stock: 11 of 15 and 2 of 15 manual entries were in the opening top 15 for Operators 1 and 2. [December 1 resume note](2026-11-25-plan-database-customer-selection.md#resume-on-december-1-2026-wib) · [Database Q14–Q15 and Q21](#database-plan-questions)
- **DB6 operational evidence** — Use the November 28 capture to explain every membership and order difference. Prove equal outcomes for identical selected inputs and verify restart and fallback on the operational path. Pause new runs and reconcile uncertain outcomes before restoring the remaining manual list. [November 28 comparison](../activities/2026-11-28-db2-db6-operator-comparison.md) · [DB6 acceptance](2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback) · [Fallback procedure](../activities/2026-11-27-db6-daily-input-rehearsal.md#proposed-first-switch-and-fallback) · [Database Q20](#database-plan-questions)
- **Outside-Lowokwaru operation** — API requests supply the operator’s confirmed totals and closure state. Verify those inputs and the outside workflow with operational evidence before daily use. Check the two legacy area labels against their filters. [Rollout scope](2026-11-25-plan-database-customer-selection.md#resume-on-december-1-2026-wib) · [Database Q17](#database-plan-questions)
- **Three-month anomaly rule** — Verify the monthly outcome source. Exclude a customer from the selection queue when each of three consecutive WIB calendar months has at least one “Max kuota reached” observation and zero confirmed sales. Show excluded customers in a separate anomaly review list. Only the owner can reinstate them. Status 2026-12-23: built (DEC-097) and not installed. It needs [the owner's steps](../guides/three-month-rule.md) before January, then three complete months ([status](2026-11-25-plan-database-customer-selection.md#anomaly-rule-and-monthly-history--status-2026-12-23), Database Q27 and Q28). [DB6 open acceptance](../activities/2026-11-27-db6-daily-input-rehearsal.md#open-acceptance-items) · [Database Q16 and Q23](#database-plan-questions)
- **Independent DB1 replay** — Status 2026-12-24: all six queues came out in the expected order from a new clone, Python environment and PostgreSQL server on the same PC. A second PC or another developer has not repeated it. The separate legacy comparison launcher in F140 is machine-specific. [Replay](../activities/2026-12-24-queue-adoption-rehearsal.md#the-replay) · [DB1 open items](2026-11-25-plan-database-customer-selection.md#open-items) · [Legacy launcher](2026-11-25-plan-database-customer-selection.md#f140--partial--the-dummy-example-can-be-repeated-on-one-machine-only) · [Database Q12](#database-plan-questions) · [Database Q25](#database-q25--review-the-six-dummy-queues)
- **Exact list-position resume** — The preview ranks eligible customers again. If the owner needs yesterday's exact position, agree on that scope and prove a saved-list prototype across an interruption. [Selection finding](2026-11-25-plan-database-customer-selection.md#f120--verified--eligibility-comes-before-priority) · [DB2 acceptance](2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback) · [Database Q5 and Q20](#database-plan-questions)
- **Operational clocks** — Verify the operator machine and PostgreSQL session both use WIB. Use `Get-TimeZone` and `SHOW TimeZone;`. [Database open items](2026-11-25-plan-database-customer-selection.md#open-items) · [Database Q9](#database-plan-questions)
- **Live schema comparison** — Compare an authorized schema-only export with the reference export. This also closes the live-schema evidence gap in Modernization Q1. [Database open items](2026-11-25-plan-database-customer-selection.md#open-items) · [Database Q11](#database-plan-questions) · [Modernization Q1](#modernization-plan-questions)
- **Normalized schema and writer** — Not adopted. Operational adoption requires its own owner decision (Database Q30). Backup, restore, copy, undo and copy back are rehearsed since 2026-12-24 (DEC-106), and six things are still missing. [What an adoption still needs](../activities/2026-12-24-queue-adoption-rehearsal.md#what-an-adoption-still-needs) · [DB3 rehearsal](../activities/2026-11-27-db3-customer-selection-schema-copy.md) · [DB4 rehearsal](../activities/2026-11-27-db4-writer-recovery-rehearsal.md) · [Database Q11 and Q23](#database-plan-questions)
- **Cross-operator overlap cleanup** — Review flagged duplicates and obtain separate cleanup approval. Transfers require the operator and owner, with one owner per customer and 50:50 allocations within each area. [DB6 fallback](../activities/2026-11-27-db6-daily-input-rehearsal.md#proposed-first-switch-and-fallback) · [Database Q6 and Q22](#database-plan-questions)
- **Additional database-queue operators** — Generalizing the selector beyond Operators 1 and 2 remains later database work. [API plan open items](2026-11-28-plan-operator-api.md#open-items)
- **Local SQL reference links** — Repair F162 links as documentation work. Use a plain local path and link to tracked evidence, as the owner chose. [SQL link findings](../activities/2026-11-26-structure-r0-glossary-and-code-map.md#f162--verified--twelve-plan-links-to-db_query-point-at-a-folder-that-does-not-exist) · [Documentation Q1](#documentation-q1--cite-local-sql-references)

### Operator API

- **A0–A5 review** — Review the merged implementation, particularly the child-process settings design, public docs routes when enabled, settings `PATCH`, duplicate intake across operator tables and the database-only `run_execution` boundary. [Implementation changes](../activities/2026-11-28-operator-api-a0-a5.md#changes-from-the-plan) · [API Q1–Q12](#operator-api-plan-questions)
- **Operational grants** — The owner applied the schema after backup and the initial grants attempt failed. Confirm a successful owner retry with the corrected grants file. Reapply the grants when a new operator table is created. [F291](../activities/2026-11-28-operator-api-a0-a5.md#f291--verified--the-grants-file-and-the-import-script-failed-on-the-owners-first-run-now-fixed) · [Database Q11](#database-plan-questions) · [API Q11](#operator-api-plan-questions)
- **Operational settings import** — Confirm the owner successfully reran the corrected import. The fix has synthetic evidence. [F291](../activities/2026-11-28-operator-api-a0-a5.md#f291--verified--the-grants-file-and-the-import-script-failed-on-the-owners-first-run-now-fixed) · [API Q3–Q5 and Q11](#operator-api-plan-questions) · [Database Q11](#database-plan-questions)
- **Worker supervisor and launcher** — Exercised on the synthetic dummy shop in T5. Live evidence belongs to the A7 pilot. [T5 supervisor loop](../activities/2026-12-01-test-migration-t5.md#supervisor-loop)
- **CLI/API business-file parity** — Compared on synthetic inputs in T5. The comparison with archived API evidence stays PARTIAL. [T5 parity](../activities/2026-12-01-test-migration-t5.md#cli-and-api-parity)
- **A6 recovery and maintenance endpoints** — Partly built. Execution is decided: the worker does it (DEC-045). The read-only recovery review is available. The recovery actions, database init and report re-sync over HTTP are approved (Parity Q9 and Q11) and not built. Status 2026-12-21: the recovery actions are built behind `TASKBOT_API_RECOVERY_ACTIONS` (`63602c2`), and the owner reports them activated. Database init and report re-sync (parity P6) remain open. Status 2026-12-23: both are built behind `TASKBOT_API_DB_MAINTENANCE` (DEC-099) and wait for the owner's migration 011. [Activity doc](../activities/2026-12-23-database-maintenance.md) [API phases](2026-11-28-plan-operator-api.md#phases-proof-and-rollback) · [Parity plan](2026-12-06-plan-cli-api-gui-parity.md)
- **API database-queue proof** — Inside and outside queues were exercised on synthetic data in T5. Live DB6 evidence stays open. [T5 inside queue](../activities/2026-12-01-test-migration-t5.md#inside-database-queue) · [T5 outside queue](../activities/2026-12-01-test-migration-t5.md#outside-database-queue)
- **Database-queue setup and live retry** — Configure the separate SELECT-only `DB_PREVIEW_USER` login and passfile, then restart `taskbot_serve.py` and verify the first live database run. The November 30 attempt ended before selection. [Database switch setup](../guides/operator-api-guide.md#database-switch) · [Live follow-up](../activities/2026-11-30-api-run-all-and-database-switch.md#live-follow-up-2026-11-30)
- **A7 one-operator pilot** — Wait for operational setup, an approved owner-only GUI and dummy-shop proof. Obtain separate owner approval before live sale starts. Compare normal-day reports and spot-check receipts. [GUI pilot decision](2026-11-29-plan-gui.md#owner-decisions-needed) · [A7 acceptance](2026-11-28-plan-operator-api.md#phases-proof-and-rollback) · [Structure Q7](#project-structure-plan-questions) · [API Q1](#operator-api-plan-questions)
- **A7 bootstrap documentation** — Finish the README coverage of bootstrap values and mark values moved to the database as required by A7. [A7 phase](2026-11-28-plan-operator-api.md#phases-proof-and-rollback) · [Current setup guide](../guides/operator-api-guide.md#one-time-setup)
- **Later CLI settings** — After the pilot, decide whether the CLI reads database settings or becomes an API client. [API plan open items](2026-11-28-plan-operator-api.md#open-items)
- **Cancellation between customers** — Partly done: stopping the backend finishes the current customer and ends the run as `stopped_by_owner` (F522). Cancelling one running run by itself is not built, and an account still waiting to start can log in after a stop (F745). Status 2026-12-21: F745 is fixed with API Q20 (`4cda381`), so a waiting account no longer logs in after a stop. Cancelling one running run is still not built. [Shutdown evidence](../activities/2026-12-05-gui-shutdown-review.md) · [Lifecycle plan](2026-12-12-plan-lifecycle.md)
- **Shared composition** — Later structure work can move `main.run_account` and `main._write_run_meta` into a shared composition module for the CLI and worker. [API plan open items](2026-11-28-plan-operator-api.md#open-items)

### Test migration

- **Implementation (T0–T5)** — Done on 2026-12-01 and merged into `forge` (`80334a4`). The default suite has 1,583 passing cases; the opt-in harness in `tests/harness/` matched the external golden master, which stays the blocking gate. [T0–T1](../activities/2026-12-01-test-migration-t0-t1.md) · [T2](../activities/2026-12-01-test-migration-t2.md) · [T3](../activities/2026-12-01-test-migration-t3.md) · [T4a](../activities/2026-12-01-test-migration-t4a.md) · [T4b](../activities/2026-12-01-test-migration-t4b.md) · [T5](../activities/2026-12-01-test-migration-t5.md)
- **AST import check** — Deferred this round. [Test migration Q3](#test-migration-q3--add-the-ast-import-check)
- **Repo harness as the gate** — Decided 2026-12-25 (DEC-109): not before full parity, independent replay and a new approval. Still open is the work: four archived crash cases have no repo case, and only the recovery cases have the independent checker. [Gaps](../activities/2026-12-25-test-gate-evidence.md#what-the-repo-harness-still-lacks) · [Test migration Q4](#test-migration-q4--when-should-the-repo-harness-become-the-gate) · [Harness plan](2026-11-29-plan-playwright-test-migration.md#how-to-bring-the-harness-into-the-repo)
- **Harness comparison rules** — Decided 2026-12-25 (DEC-109): the fixed clock stays, and the recovery cases are also judged from raw files. [Test migration Q6](#test-migration-q6--what-evidence-closes-the-harness-gate-decision-in-q4)
- **Harness CI and artifacts** — Decided 2026-12-25 (DEC-109): local only, no CI artifacts. [Test migration Q7](#test-migration-q7--may-ci-run-the-harness-and-retain-its-artifacts)
- **Superseded fake-browser cases** — Decided 2026-12-25 (DEC-109): all are kept. [Test migration Q8](#test-migration-q8--retire-the-7-superseded-fake-browser-cases)
- **Golden master fixture clock** — Decided 2026-12-25 (DEC-109): the tracked November clock patch and the month boundary tests stay. [Test migration Q9](#test-migration-q9--accept-the-fixed-november-clock-or-re-baseline-the-golden-master)
- **Journal order evidence** — Decided 2026-12-25 (DEC-109): PARTIAL until proven independently. An independent checker now proves the order on both sides. [Evidence](../activities/2026-12-25-test-gate-evidence.md#what-the-independent-checker-proves) · [Test migration Q10](#test-migration-q10--accept-partial-evidence-for-journal-order)
- **Load-sensitive modal test** — Decided 2026-12-25 (DEC-109): run it without parallel load. The test does not change. [Test migration Q11](#test-migration-q11--what-to-do-about-the-load-sensitive-100-ms-modal-test)
- **Offline Swagger assets** — Done 2026-12-25 (DEC-109): the tests use locked files outside the repository. [How it works](../activities/2026-12-25-test-gate-evidence.md#swagger-without-a-network) · [Test migration Q5](#test-migration-q5--how-should-swagger-assets-be-supplied-offline)
- **Unified pytest report** — Done in T0: `pytest-html` is locked and `scripts/compare_junit.py` compares runs by test ID from tracked files. [T0–T1 evidence](../activities/2026-12-01-test-migration-t0-t1.md)
- **Deferred failures and lost patches** — Done in T1: all 55 baseline failures repaired and 135 lost-reach cases proven by mutation; zero cases retired. [T0–T1 evidence](../activities/2026-12-01-test-migration-t0-t1.md)
- **Legacy path contracts** — Add missing import identity checks for R2–R7, the old R4 recovery command and the R7 `process_account` binding. Reuse the existing fresh-process checks where possible. [Test verification](2026-11-29-plan-playwright-test-migration.md#future-tests-and-verification) · [Structure Q19](#project-structure-plan-questions)
- **Observer and recovery typing** — Add typed fakes for the precheck observer and R7 recovery. Review stricter observer typing and any fallback changes with the golden master. [Test verification](2026-11-29-plan-playwright-test-migration.md#future-tests-and-verification) · [Structure Q31](#project-structure-plan-questions)
- **Customer-loop capture binding** — Preserve and cover the effective `Helpers` binding when migrating processor tests. Defer the switch to `PuzzleImageCapture` as a separate code decision. Status 2026-12-09: R10 made the switch in `1e10695` under DEC-069 ([R10 note](../activities/2026-12-08-structure-r10-cleanup.md)). [R6 follow-up](../activities/2026-11-26-structure-r6-web-automation.md#open-items) · [Test verification](2026-11-29-plan-playwright-test-migration.md#future-tests-and-verification) · [Structure Q30](#project-structure-plan-questions)
- **Browser and HTTP fixture migration** — Done in T2 (37 real-page cases) and T3 (7 HTTP cases: teardown, intake limits, concurrent idempotency). No superseded fake-browser case is retired ([Test migration Q8](#test-migration-q8--retire-the-7-superseded-fake-browser-cases)). [T2](../activities/2026-12-01-test-migration-t2.md) · [T3](../activities/2026-12-01-test-migration-t3.md)
- **Synthetic harness and conditional cases** — Done in T4a–T5: routes, month boundary, persistence, crash recovery, finish orders, the worker supervisor, CLI/API parity, inside and outside database queues, the database switch and run-all. Still open: A6 routes (they do not exist yet) and the synthetic import entry-point check. [T4a](../activities/2026-12-01-test-migration-t4a.md) · [T4b](../activities/2026-12-01-test-migration-t4b.md) · [T5](../activities/2026-12-01-test-migration-t5.md)

### GUI

- **Desktop prototype and performance gate** — Decided 2026-12-01: egui/eframe, with budgets measured and reported (DEC-041). Originally: approve the egui/eframe prototype, fixture, toolchain use and budgets. Compare matched Windows release builds and verify accessibility and maximum-size paste before choosing a framework. [GUI owner decisions](2026-11-29-plan-gui.md#owner-decisions-needed) · [GUI measurement](2026-11-29-plan-gui.md#testing-and-measurement)
- **Repository and backend architecture** — Decided 2026-12-01 (DEC-042). Originally: decide where the GUI lives and whether the backend stays modular or splits into services. Recommend `gui/` in this repo and the current modular application with a configurable API URL. Any server deployment needs separate approval. [API Q14](#operator-api-q14--gui-repository-and-architecture) · [GUI architecture](2026-11-29-plan-gui.md#architecture-and-api-behavior)
- **Read-only desktop proof** — Delivered 2026-12-02 with a hand-written client and drift test, Windows Credential Manager token storage, offline opening, stale states and an unsigned portable ZIP with rollback. Signing stays open under GUI Q4. [GUI activity](../activities/2026-12-02-gui-phases-1-3.md) · [GUI phases](2026-11-29-plan-gui.md#phases-proof-and-rollback)
- **Editing and batch intake proof** — Delivered 2026-12-02. Fixtures and a tracked API-only rehearsal against the isolated test API, with no worker running, proved settings conflicts, credential secrecy, batch skip counts, exact replay and delete. [F297](../activities/2026-12-02-gui-phases-1-3.md#f297--verified--api-only-rehearsal-and-cleanup) · [GUI phases](2026-11-29-plan-gui.md#phases-proof-and-rollback)
- **Worker heartbeat and live-write proof** — Queueing and queued-only cancellation shipped under DEC-052 without a heartbeat, so the GUI shows **Worker status unknown**. The heartbeat route is not built and needs its own approval. Status 2026-12-21: P0 (`d7fbdee`, DEC-092) shows whether the supervisor holds its database lock, held or absent, and never reports the worker as healthy. A heartbeat is still not built. [GUI launcher](../activities/2026-12-04-gui-runs-backend.md) · [GUI API changes](2026-11-29-plan-gui.md#api-changes-needing-owner-approval) · [A7 pilot](#operator-api)
- **Client/server version compatibility** — Detect OpenAPI drift in CI by comparing generated bindings with the checked-in contract. Enable writes only with validated client and server versions. Test upgrades and rollback with representative payloads. [GUI client generation](2026-11-29-plan-gui.md#architecture-and-api-behavior) · [Version mismatch risk](2026-11-29-plan-gui.md#risks)
- **Today's totals and exact summaries** — Approve WIB completion-day totals for API runs. If CLI coverage, transaction-day grouping or exact totals and open-batch counts are needed, approve a server-side aggregate and define its source. [GUI owner decisions](2026-11-29-plan-gui.md#owner-decisions-needed) · [Structure Q36](#project-structure-plan-questions)
- **Bulk queueing** — **Done** on 2026-12-04: the owner approved queueing for one or all operators after a review and a deliberate confirmation (DEC-052). [GUI launcher](../activities/2026-12-04-gui-runs-backend.md)
- **Browser build and hosting** — Decide after desktop proof. If approved, prefer same-origin loopback serving with local assets. Separate loopback origins require a reviewed CORS allowlist and preflight, token and accessibility checks. [GUI owner decisions](2026-11-29-plan-gui.md#owner-decisions-needed) · [GUI API changes](2026-11-29-plan-gui.md#api-changes-needing-owner-approval)
- **Signed distribution and updates** — Start with an owner-installed signed release. Approve an App Installer channel separately and verify updates and rollback. [GUI owner decisions](2026-11-29-plan-gui.md#owner-decisions-needed) · [GUI phases](2026-11-29-plan-gui.md#phases-proof-and-rollback)
- **Large report pagination** — Measured on 2026-12-25: not needed now. 3,000 rows answer in 0.2 s and 50,000 in 2.8 s, and the GUI stays within its memory limits. It becomes the right step before the batch limit goes above 50,000. [Measurement](../activities/2026-12-25-deployment-measurements.md#large-reports-a4) [GUI API changes](2026-11-29-plan-gui.md#api-changes-needing-owner-approval)
- **Historical report identifiers** — Keep identifiers masked in the GUI, including in reports produced before masking changed. Reveal them only if the owner approves that option. [GUI report view](2026-11-29-plan-gui.md#screens-and-design-system) · [Historical report risk](2026-11-29-plan-gui.md#risks) · [API Q6](#operator-api-plan-questions)

## Questions and answers

### Receipt checks and reporting approval

Both operators use **Rekap Penjualan → Rincian Penjualan** with their own customer records, according to the owner. For the later read-only scrape, set **Atur Rentang Waktu** to cover the attempt and use **Cari data berdasarkan NIK** for its customer number. Displayed identifiers are masked. If several sales could fit, use the attempt log, status and approximate time to distinguish them. If the filtered results are incomplete or ambiguous, keep the outcome unverified.

**Evidence supplied on November 27.** The owner attached two screenshots of the sales list. The visible date range is November 26, 2026, and the customer-number search is blank. The screenshots establish the view and its date range. The account used for each attempt, the matching receipt and its timestamp still need to be established.

#### Operator 1 receipt result

Q: What did you find for the Operator 1 attempt in Rekap Penjualan?\
S: Use the [agreed matching rule](#modernization-q12--verify-the-recovered-sale). Report “matched, time consistent,” “matched, time differs,” “checked, no matching sale,” or “unverified” if several rows could fit. Omit customer details.\
A: **Unverified.** The screenshots show the sales list for November 26. A customer-specific match in Operator 1’s account and a comparison with the attempt log and terminal record are still needed to determine whether the receipt time is consistent.

#### Operator 2 receipt result

Q: Was the Operator 2 sale visible when you checked the correct operator, customer and period?\
S: Answer “present,” “checked and absent,” or “unverified” if the check is incomplete or ambiguous. That establishes the outcome under the [page-presence rule](#modernization-q13--check-the-operator-2-receipt).\
A: **Unverified.** The screenshots show sales-list rows. The result still requires a completed lookup in Operator 2’s account for the correct customer and date range. A matching sale means success. A complete, correctly scoped lookup with no match means failure.

#### Final R5 approval

Q: After reviewing the post-commit crash comparison, do you accept the R5 reporting move with the row model beside the writer?\
S: Approve R5. Both revisions retained matching report rows, one receipt and one quota increment after the forced exit. A second recovery made no further change. [Crash-check evidence](../activities/2026-11-26-owner-decisions-and-r5-crash-check.md#f204--verified--recovery-after-a-committed-sale-matches-on-r4-and-r5)\
A: Approved. The reporting move keeps the report row model beside its writer.

### Owner answers recorded on November 26

#### Database Q25 · Review the six dummy queues

Q: Do these six examples put customers in the order you would process them?\
S: If all six match, answer “Approved for the read-only preview.” If one differs, give the scenario and the order you expect. [DB1 examples and results](../activities/2026-11-26-db1-owner-decisions.md#f157--verified--the-day-and-month-boundaries-give-the-expected-queues-on-both-engines)\
A: Approved for the read-only preview. Compare queue membership and order before and after the processing day. Use up to seven days when a day-to-day comparison needs more context.

C is new. A ran out of stock, B hit the registration limit and D hit the monthly quota. E previously completed a sale. F was untouched in the last run. E and F have the same update date. G is outside the area.

- October 30, same day: C → E → F
- October 31, next day: C → A → B → E → F
- November 2, first processing day of the month: C → A → B → D → E → F
- November 3, later processing day: C → A → B → E → F → D
- November 2, restart after C has a confirmed outcome: A → B → D → E → F
- Inside-area queue exhausted and outside selection permitted: G

#### Modernization Q12 · Verify the recovered sale

Q: Does Rekap Penjualan show the Operator 1 sale discussed in Modernization Q10, and does its receipt time match the recorded time?\
S: Compare the receipt with the attempt and terminal record. Answer “Sale and time match,” “Sale found, time differs,” “Checked, no matching receipt,” or “Still unverified.” Keep customer details out of the answer. [Recovery evidence needed](../activities/2026-11-26-db1-owner-decisions.md#open-items)\
A: **Unverified from the screenshots supplied on November 27.** Match the operator and customer number locally in Rekap Penjualan, then compare the status, flags and approximate time with the attempt log and terminal record. The owner accepts an approximate time match. Report whether the sale matches and whether the receipt time is consistent. [Operator 1 receipt evidence](#operator-1-receipt-result)

#### Modernization Q13 · Check the Operator 2 receipt

Q: Does Rekap Penjualan show a matching sale for the Operator 2 attempt last listed as awaiting a receipt check?\
S: Check this operator’s own attempt. Record “Matching receipt,” “Checked, no matching receipt,” or “Still unverified.” Keep customer details out of the answer. [Operator 2 recovery note](../activities/2026-11-26-quota-recovery-tool-findings.md#open-items)\
A: **Unverified from the screenshots supplied on November 27.** Use the presence of a matching sale as the result. A match in Operator 2’s account for the correct customer and period means success. A completed check with no match means failure. An incomplete or ambiguous check remains unverified. [Operator 2 receipt evidence](#operator-2-receipt-result)

#### Structure Q23 · Decide where browser interactions belong

Q: Should the browser-facing slider actions stay in `puzzle_solving`, or should Phase R6 move them to `web_automation`?\
S: Keep them in `puzzle_solving` and update the structure plan to describe that responsibility. Moving them would also change how the workflow calls the slider and would need its own design review. [Finding F189](../activities/2026-11-26-structure-r3-puzzle-solving.md#f189--verified--the-slider-movement-works-on-the-browser-page)\
A: Keep the browser-facing slider actions in `puzzle_solving`. Phase R6 keeps the existing workflow call and the structure plan records this responsibility.

#### Structure Q26 · Review the database service move

Q: Do you approve Phase R4, which moved quota storage and recovery into the database service?\
S: I suggest approving R4. Its review records matching database rows and receipts, a working recovery command at its old path, and 1,452 passing tests before and after the move. If a result needs another check, name it here. [R4 review](../activities/2026-11-26-structure-r4-database-service.md)\
A: Approved. Phase R4’s move of quota storage and recovery into the database service is accepted.

#### Structure Q27 · Decide when to check a crash after a database commit

Q: Do you want the crash immediately after a database commit checked before accepting R5, or as a later follow-up?\
S: Request the paired local check before accepting R5. Compare the recovered report rows, quota and receipts on both revisions. The R5 review identifies this specific interruption as missing from the comparison. [R5 interruption coverage](../activities/2026-11-26-structure-r5-reporting-service.md#f201--verified--the-golden-master-passes-including-the-interruption-cases)\
A: Run the local comparison on R4 and R5 with a forced exit immediately after commit. Check the report rows, quota and receipts after recovery and again after a second drain.

#### Structure Q28 · Review the reporting service move

Q: After reviewing R4 and deciding on crash coverage, do you approve Phase R5, including keeping the report row model beside the file writer?\
S: Answer “Pending crash check” if you want the comparison first. Otherwise, I suggest approving the move and keeping the model with the writer that uses it. Merging the R5 branch also brings in R4. [R5 review and model placement](../activities/2026-11-26-structure-r5-reporting-service.md#open-items)\
A: The requested crash check passed. The owner approved the reporting move. [Final R5 approval](#final-r5-approval)

#### Documentation Q1 · Cite local SQL references

Q: How should the plans cite SQL reference files that readers of a clean checkout cannot open?\
S: Give the local path as plain text and link to the tracked finding that explains it. Other readers can then check the evidence without needing the owner's local SQL files. [SQL link finding](../activities/2026-11-26-structure-r0-glossary-and-code-map.md#f162--verified--twelve-plan-links-to-db_query-point-at-a-folder-that-does-not-exist)\
A: Use plain text for machine-local paths and link to tracked evidence. For executable SQL examples or future preview queries, bind data values as parameters and choose dynamic identifiers from an explicit allowlist. Keep credentials and customer data out of examples.

#### Documentation Q2 · Confirm the VS Code Markdown check

Q: When you open the workspace in VS Code, do Markdown findings appear in Problems before you open a Markdown file?\
S: Follow the recorded workspace check and answer “Visible on folder open,” “Missing,” or “Not checked.” That records what happens in your editor. [VS Code check](../activities/2026-11-25-markdownlint-workspace.md#how-to-check)\
A: In my VS Code workspace the file turns a warning color in Explorer. Its Markdown findings appear in Problems only after I open the file.

### Previously confirmed proposals

The owner confirmed all nine proposals below on 2026-11-26.

- **Modernization plan · Phase QR is a behavior change.** Phase QR changes what the recovery tool prints and its exit codes. That is a behavior change under the agent rules (§2), limited to the recovery command. Shop runs, reports and database writes stay the same. Approve Phase QR as a behavior-changing task?
- **Modernization plan · Q2–Q5 are closed.** Their answer fields say “*Yes, as suggested.*” (Q3, Q4) and “*Yes, as suggested.* for the rest” (Q2, Q5), added in `bdb619c`. The plan and the [owner answers review](../activities/2026-11-26-owner-answers-review.md) still listed them as open. Confirm that all four are answered.
- **Database plan.** Confirm that the app keeps reading the configured customer list until DB6 is approved.
- **Database plan.** Confirm that every schema change is first rehearsed on the local test instance, with a backup and a restore, before any real database is touched.
- **Database plan.** Confirm that “100 stock units per operator” is a daily stop target, not a limit on how many rows the preview returns (Database Q5, Q8).
- **Database plan.** Confirm the [proposed selection formula](2026-11-25-plan-database-customer-selection.md#proposed-selection-formula) as the starting point for DB1’s dummy examples.
- **Structure plan.** Confirm that moving a file and splitting a big file never happen in the same phase.
- **Structure plan.** Confirm that each phase is its own branch, documented in its own activity doc and approved before the next phase starts.
- **Agent rules · Questions live in this file.** The rules (§8 and §9 of `AGENTS.md` and `CLAUDE.md`) say each plan holds its own questions. The plans now keep the three required headings, each with a link to this file. Should the rules say that owner questions go here, so later tasks keep them in one place?

Already confirmed by the owner:

- **All plans (2026-11-26):** the database plan and the project structure plan never change the same code in the same branch or phase.
- **Structure plan (2026-11-26, Structure Q7):** the future API starts read-only. It is consumed only by the owner’s GUI and never starts a sale.
- **Structure plan (2026-11-26, Phase R0):** the glossary and the where-to-look guide live in `docs/guides/`. `src/shared/` is not created before Phase R2, which then links to the glossary from its README. Chosen by the owner when R0 started. [R0 activity doc](../activities/2026-11-26-structure-r0-glossary-and-code-map.md#f159--verified--the-shared-folder-is-not-created-before-phase-r2)

### Approved structure reviews

#### Structure Q21 · Review the shared helpers

**Q:** Do you approve the Phase R2 move of the shared helpers?  
**S:** Review the guide’s new paths and the recorded check that each old import returns the same module. If both meet your expectations, answer “R2 approved.” Otherwise, name the helper or path that needs attention. [R2 review](../activities/2026-11-26-structure-r2-shared-helpers.md)  
**A:** “R2 - R3 approved.” (2026-11-26). Merged into `forge` (`10bf6ba`).

#### Structure Q22 · Review the puzzle-code move

**Q:** Once you accept R2, do you also approve the Phase R3 move into `src/puzzle_solving/`?  
**S:** Review R3 separately because its branch includes R2. If the old imports, saved diagnostics and golden-master comparison meet your expectations, answer “R3 approved.” [R3 review and comparison](../activities/2026-11-26-structure-r3-puzzle-solving.md)  
**A:** “R2 - R3 approved.” (2026-11-26). Merged into `forge` (`a556074`).

### Modernization plan questions

From the [modernization plan](2026-11-23-plan-modernization.md). Q1–Q5 were called M-Q1–M-Q5 before. Their numbers did not change.

- **Q:** **Modernization Q1 · What closes the original plan?**  
  **S:** Accept the guide once the owner can use it and record the limits of the local evidence.  
  **A:** answered. The owner accepted the revised guide: “yes. the guide is clear for me now.” The local test evidence and the reader’s answer close Phase 5. The owner also reported successful daily runs. Production version, live schema, independently verified live sale outcomes and production peak memory remain **UNVERIFIED**. No practice shop is available according to the owner. Keep local and operational results labeled separately.
- **Q:** **Modernization Q2 · Who should be selected tomorrow?** **Owner answer so far:** the owner identified the Operator 1 Lowokwaru recipe and stock/monthly retry priorities. **Still open:** outside-area behavior per operator, who waits or re-enters, exact ties, unfinished customers, quotas at 5/6, date, clock and restart rules.  
  **S:** answer the dummy examples first. [Database plan Q1–Q5 and Q9](#database-plan-questions)  
  **A:** *Yes, as suggested.* for the rest
- **Q:** **Modernization Q3 · What must keep working for other people?** Identify users of old schemas, SQL utilities, CLI/import paths, report files, session/profile/trace/log outputs and recovery commands.  
  **S:** decide what history must be retained before removing or unifying anything. [Database plan Q6–Q7](#database-plan-questions) · [Structure plan Q5–Q6](#project-structure-plan-questions)  
  **A:** *Yes, as suggested.*
- **Q:** **Modernization Q4 · What should become easier first?** Choose the first reader of the code map, and later the first task for a GUI or API.  
  **S:** start with finding a sale decision and reading a finished run’s totals. Decide audience and access before exposing customer-level data. [Structure plan Q1, Q7 and Q10](#project-structure-plan-questions)  
  **A:** *Yes, as suggested.*
- **Q:** **Modernization Q5 · What evidence would justify more performance or tooling work?** **Owner answer so far:** tooling and CI are approved for later. **Still open:** representative dummy data sizes, time/memory targets, external checks, CI environment and which stricter checks bring enough benefit.  
  **S:** keep runtime guards and compare measured results before adopting a change. [Phase 5 tooling evidence](../activities/2026-11-24-phase-5-reader-guide.md#f117--verified--which-pyproject-settings-earned-their-place) · [Database plan Q8](#database-plan-questions)  
  **A:** *Yes, as suggested.* for the rest
- **Q:** **Modernization Q6 · Should the agent rules describe a mypy strict list that does not exist yet?** The rules (§5) describe a strict list in `pyproject.toml`, but there is none ([structure plan F139](2026-11-25-plan-project-structure.md#f139--contradicted--the-mypy-strict-list-the-rules-describe-does-not-exist)).  
  **S:** create the empty list in structure Phase R1 (structure plan Q9), so the rule becomes true.  
  **A:** *Yes, as suggested.*
- **Q:** **Modernization Q7 · How are tests handled while the code is restructured?** The owner asked to skip tests during restructuring and the database work, and to write a test plan afterwards. The full question, with the difference between *running* existing tests and *fixing or writing* them, is [structure plan Q13](#project-structure-plan-questions).  
  **S:** no new or fixed tests. Existing tests run as a report only, and the golden master stays blocking.  
  **A:** Run existing tests for feedback, starting with focused existing tests. Record failures and defer fixes and new tests. Keep the golden master blocking. Consider Playwright for suitable browser tests after the database and restructuring work.
- **Q:** **Modernization Q8 · How much customer detail should the recovery `list` show?** Today it shows the last four digits of the customer number and one time ([F150](../activities/2026-11-26-quota-recovery-tool-findings.md#f150--verified--list-shows-too-little-to-find-the-customer-in-the-shop)). Options: (a) also print the customer's name and type from the operator table, the start time and the finished time, and which run it came from; (b) the same, plus the full customer number; (c) keep the masked number and add only the run and times. More detail makes the shop lookup faster, but puts more customer data on the screen, and (a) and (b) need a database read during `list`.  
  **S:** (a). The name plus four digits is enough to find the receipt, and the full number stays off the screen.  
  **A:** Use customer number in user-facing text and current documentation. Show the full number in the local recovery list with name, type, run and times. Mask the number in the final confirmation prompt. Preserve machine-readable names pending a separate migration.
- **Q:** **Modernization Q9 · Should `confirmed` check the receipt time?** Today any time with a time zone is accepted, even one before TaskBot started the customer ([F149](../activities/2026-11-26-quota-recovery-tool-findings.md#f149--verified--confirmed-accepts-any-receipt-time-that-has-a-time-zone)). Options: (a) refuse a time before the start or in the future; (b) also ask "Record a sale at … for the customer ending …? [y/N]" before writing; (c) no check. A check can't prove the time is right, only catch obvious mistakes.  
  **S:** (a) and (b). There is no undo, and F151 shows how easily an example time gets in.  
  **A:** Reject times before the attempt or in the future. Require explicit confirmation of the masked customer number and receipt time.
- **Q:** **Modernization Q10 · What if operator 1's recovered sale was not a sale?** Event `4c6ed10e…` was recorded with an example time ([F151](../activities/2026-11-26-quota-recovery-tool-findings.md#f151--unverified--one-recovered-sale-may-have-the-wrong-time-or-may-not-be-a-sale)). Options: (a) the shop shows the sale, so leave it, or fix only the time; (b) the shop shows no sale, so correct that customer's quota and remove the row and its database receipt in a separate, reviewed task, against a backup first; (c) leave it as it is.  
  **S:** check the shop first. If there was no sale, (b), because the customer otherwise loses one unit of quota this month.  
  **A:** Use the terminal items.jsonl record as a quick reference and Rekap Penjualan to verify the sale when uncertain. The owner observed completion in the DOM. The specific sale and server outcome remain unverified.
- **Q:** **Modernization Q11 · How should Ruff treat Python code blocks inside the Markdown docs?** Ruff 0.17.6 also formats fenced `python` blocks in `.md` files. `ruff format --check .` fails on two such blocks in older docs, which hold recorded evidence and a quoted test line ([F160](../activities/2026-11-26-structure-r0-glossary-and-code-map.md#f160--verified--ruff-format-already-fails-on-two-python-blocks-in-older-docs)). Gate step 1 therefore fails on every commit, even a docs-only one. Options: (a) exclude `docs` from Ruff with `extend-exclude = ["docs"]` under `[tool.ruff]` in `pyproject.toml`: a config change, so it needs your approval; Python code is still checked, and recorded evidence stays word for word; (b) let Ruff reformat the two blocks: the evidence and the quote no longer match what was recorded, which the rule “never rewrite an old finding” forbids; (c) change the two blocks to `text`: no config change, but two old documents are edited and lose Python highlighting.  
  **S:** (a). Code blocks in `docs/` are records, not code that runs. The task that makes the change shows `ruff format --check .` before and after.  
  **A:** I suggest adding `extend-exclude = ["docs"]` under `[tool.ruff]` in `pyproject.toml`. This preserves the snippets exactly as recorded and keeps Ruff checking the project’s Python code. Verify the change by running `uv run --locked ruff format --check .` before and after. *(Applied in structure Phase R1, [F164](../activities/2026-11-26-structure-r1-safety-rails.md#f164--verified--ruff-no-longer-checks-the-docs-folder).)*

### Database plan questions

From the [database plan](2026-11-25-plan-database-customer-selection.md). Q1–Q8 were called DB-Q1–DB-Q8 before. Their numbers did not change. Q14–Q24 come from the owner’s answers to Q1–Q13.

- **Q:** **Database Q1 · Who goes first tomorrow?** Customer 3 hits no stock. Customer 4 was next but never reached. A new customer joins overnight. Should 3 go first, then 4, then the new customer? What if someone else was blocked by monthly quota last month? **Owner answer so far:** customer 3 gets another chance the next day. **Still open:** the order of the untouched tail, new arrivals and old monthly cases. The reference query puts an eligible old monthly case first.  
  **S:** write down the exact expected list for both examples in DB1.  
  **A:** The flow is like this: For daily operations, priority is given to customers who encountered an "out-of-stock" status on the previous day. For example:

Day 1: 1, 2, 3, 4, 5, ..., 10,000 (Customer 5 hits "out-of-stock")
Day 2: 5, 6, 7, 8, 9, ..., 10,000 (Customer 9 hits "out-of-stock")
Day 3: 9, 10, 11, 12, 13, ..., 10,000 (Customer 13 hits "out-of-stock")
This process continues in a loop, ordered from customers who have not been updated for the longest time to those most recently updated.

At the turn of the month:
Day 31: 9, 10, 11, 12, 13, ..., 10,000 (Customer 13 hits "out-of-stock")
Day 1: 13, 14, 15, 16, 17, ..., 10,000 (Customer 17 hits "out-of-stock")

If many customers hit the "maximum quota" limit in the previous month, the sequence would look like this:
Month 1, Day 31: 1, 2, 3, 4, 5, ..., 20, 21, 22, ..., 10,000 (Customers 3, 4, and 5 hit the "maximum quota"; Customer 20 hits "out-of-stock")
Month 2, Day 1: 20, 3, 4, 5, 21, 22, ..., 10,000 (Customers 3, 4, and 5 hit the "maximum quota"; Customer 20 hits "out-of-stock")

The objective is to identify or filter customers who consistently hit the "maximum quota" every month. Since it should not be possible for a customer to have a quota of zero while simultaneously being flagged for hitting the "maximum quota," any customer who hits this limit for 3 to 6 consecutive months—without ever successfully completing a transaction—will be flagged as an anomaly. Such customers will then be removed from the daily processing queue to prevent them from hindering the daily workflow.

Why is the "maximum quota" prioritized at the beginning of the month? Prioritizing it every single day would disrupt other, regular customers.

If you can come up with a better formula or approach, feel free to propose it.

- **Q:** **Database Q2 · Which area and operator?** Is each run inside Lowokwaru only, outside only, or inside first and outside once the inside list runs out? Is it the same rule for operator 2? Does the six-digit prefix define membership even if a customer moves?  
  **S:** an explicit choice per operator. The notebook headings disagree with two filters (F121).  
  **A:** There are two options available: the primary (and default) option, which utilizes the Lowokwaru source, and a second option, which covers sources outside of Lowokwaru.

The choice of which option to use depends on the user, client, or individual. Each customer is subject to a maximum processing quota of four times per month (though the specific maximum quota may vary by customer—some may have a limit of eight, while others may reach their limit at just one). Therefore, if all available sources within the Lowokwaru list have already been exhausted for a given customer within a month, the second option may be used. However, this is subject to the condition that the percentage of processes handled outside of Lowokwaru must not exceed 30%, with an absolute upper limit of 50%; the monthly processing volume must remain predominantly driven by the Lowokwaru source.

Currently, the identification of whether a customer belongs to the Lowokwaru category or otherwise is based on the aforementioned six-digit prefix. Even if a customer is physically located outside of Lowokwaru, they are still classified as being within the Lowokwaru category as long as their prefix matches the criteria.

- **Q:** **Database Q3 · Who can come back?** May a completed customer reappear the next day or the same day? Should today’s no-stock or this month’s max-quota rows stay at the bottom, or disappear until they are eligible? Keep all five blocked descriptions excluded?  
  **S:** show waiting and excluded reasons separately in the preview, so you can see which list you would actually use.  
  **A:** All entries can be included; since the sequence is based on the `last_updated` timestamp, they should be distributed evenly—perhaps with each customer appearing once a month. For example:

Customer 1, last updated 2026-11-01
Customer 2, last updated 2026-11-02
Customer 3, last updated 2026-11-03
Customer 4, last updated 2026-11-04
Customer 5, last updated 2026-11-05

In this case, the sequence would simply be: Customer 1, Customer 2, Customer 3, Customer 4, Customer 5.

If, however, the data is as follows:

Customer 1, last updated 2026-10-01
Customer 2, last updated 2026-11-02
Customer 3, last updated 2026-11-25
Customer 4, last updated 2026-09-04
Customer 5, last updated 2026-12-05

Then the sequence would be: Customer 1, Customer 4, Customer 2, Customer 3, Customer 5.

- **Q:** **Database Q4 · Where are the quota and date boundaries?** Include quota exactly 5? What about 6 from last month, before the monthly reset? Use the last status update or a recorded attempt time?  
  **S:** agree on before-reset, after-reset, midnight and month-end examples. The saved query includes 5 and reads the row’s update date. The app also has a separate monthly reset (F120, F122). The clock question is now Q9.  
  **A:** The quota should reset to 0 at the end of each month at 00:00; from 00:01 onwards, the quota for every customer number must be 0, without exception.

`max_quota` represents the upper limit of the quota available to each customer. This value can vary; for instance, if the quota for the first month is 3, then `max_quota` is 3. If the quota for the following month is 7, then `max_quota` becomes 7. If the quota for the third month is 2, `max_quota` remains 7, as that is the highest quota the customer has ever reached.

However, according to the rules, the quota is capped at 4 per month; therefore, under normal circumstances, `max_quota` should be 4 or 5.

- **Q:** **Database Q5 · When do we stop and resume?** Stop on the first no-stock result, after 100 confirmed units, or whichever comes first? If the app restarts, should the same customer be first? How should ties, newly added customers, repeat inputs or two operators at once be handled?  
  **S:** keep today’s stop-on-stock behavior during the comparison. Add a daily list with saved positions only if yesterday’s exact order matters.  
  **A:** *Ya, masih menggunakan behavihour yang sekarang.

belum menemukan ide yang lebih baik dari behaviour yang sekarang, mungkin kamua ada ide?

jika ada data baru, maka data tersebut diprioritaskan diproses awal, baru lanjut ke proses yang seperti biasanya (dari yang paling lama belum di updated)

jika app restart, perlu di cek apakah customer tersebut sudah muncul status/flagnya (sukses, fa), jika sudah maka melanjutkan ke customer berikutnya, jika belum maka ulangi dari yang belum mendapat status/flagnya. Itulah gunanya item.jsonl dimana jika sudah ada di dalam file, maka kemungkinan besar sudah terproses status/flagnya.

- **Q:** **Database Q6 · What belongs to a customer and what belongs to the operator?** Can two operators share the same person but have different quota, name, type or status? Can an identifier begin with zero? Which value wins when two records disagree? Who can correct it?  
  **S:** keep both source rows exactly as they are until these rules are agreed. Keep identifiers out of documents and logs used for the review.  
  **A:** no, tidak boleh ada duplicate customer, bisa cek referensi berikut untuk mengatasi duplikasi db_query\deduplicate.sql

identifier utama hanya customer number yang benar benar unik

- **Q:** **Database Q7 · How much history is needed?** The latest state and the last two sale times, every attempt, or a daily queue with unfinished positions? Who may view it and how long should it stay? Are old schemas, pgAdmin queries, spreadsheets or exports used elsewhere?  
  **S:** keep existing readers working and add history only for a named need. A delivery receipt answers whether a write was applied. It is a different record from a customer visit.  
  **A:** Data is typically archived on an annual basis; for instance, once December 31, 2025, has passed, all history from 2025 will be archived (compressed into a .rar or .zip file) on the following day, January 1, 2026.

For example, if today’s date is November 26, 2026, the data from January 1, 2026, through November 26, 2026, remains accessible.

The previous scheme—involving pgAdmin queries, spreadsheets, or exports—is not currently being used anywhere outside of this specific project/workspace.

- **Q:** **Database Q8 · What would justify an index?** What row counts, operator mix, typical region size, peak memory and acceptable preview time should we test? Who approves switching inputs and who can switch back?  
  **S:** dummy distributions and a repeatable timed comparison first. The owner’s 100-unit target describes available stock, not table size or a query limit.  
  **A:** I’m not entirely sure—what would be the best approach here? The goal of indexing, as it stands, is to improve performance or at least ensure things don’t run too slowly. If there’s no significant improvement, then there’s no need for indexing; otherwise, it will just end up as "junk" or an unused index.

- **Q:** **Database Q9 · Which clock decides “today”?** The app writes `UPDATED_TIME` in the operator machine’s local time, without a time zone. The saved query compares it with PostgreSQL’s `CURRENT_DATE`, which follows the database session’s time zone ([F141](2026-11-25-plan-database-customer-selection.md#f141--partial--the-app-and-the-saved-query-may-use-different-clocks)). If the two differ, “yesterday” and “last month” move. Options: (a) both use Asia/Jakarta explicitly, (b) both use the operator machine’s time zone, (c) leave it as it is and check that they match.  
  **S:** (c) now, by recording both settings in DB1. Choose (a) for the new design in DB3, because it does not depend on a machine setting.  
  **A:** *using the WIB (Asia/Jakarta) time zone*
- **Q:** **Database Q10 · Which database account may the preview use?**  
  **S:** a separate account that can only read the operator tables (`SELECT` only), with the preview running inside a read-only transaction. The app’s writing account is not used for previews. Creating a role is a database change, so it is rehearsed on the test instance first.  
  **A:** *Yes, as suggested.*
- **Q:** **Database Q11 · How are schema changes written and undone?** Options: (a) numbered plain SQL files in the repo, each with a matching undo file, run by hand in pgAdmin or `psql`, (b) a migration tool such as Alembic, which is a new dependency.  
  **S:** (a). It needs no new dependency and is easy to read. Every file is rehearsed on the test instance: backup → apply → check → undo → check.  
  **A:** *Yes, as suggested. Option A*
- **Q:** **Database Q12 · Where does the repeatable dummy example live?** Today it is a private script on one machine ([F140](2026-11-25-plan-database-customer-selection.md#f140--partial--the-dummy-example-can-be-repeated-on-one-machine-only)).  
  **S:** in DB1, add the dummy rows as a SQL file and a pytest test that uses the existing test-database settings. They hold dummy labels only, never real query results, so the next developer can repeat the example.  
  **A:** *Yes, as suggested.*
- **Q:** **Database Q13 · Who may see the preview list?** The preview shows identifiers and names of real customers.  
  **S:** only the operator, on their own machine. The preview is never written to a report file, a log, the repo or the future API. Documents show counts and dummy labels only.  
  **A:** *Yes, as suggested.*

**Follow-up questions from the owner’s answers (2026-11-26).**

- **Q:** **Database Q14 · New customers or yesterday’s out-of-stock customer first?** Q5 says new customers go first. Q1 says the customer who hit out-of-stock yesterday goes first. Both cannot be first. How do we recognise a “new” customer: a row with no status and no sale time, or a row created since the last run?  
  **S:** new customers first, then yesterday’s out-of-stock customer. A “new” customer is a row with no `LAST_TRANSACTION_TIME` and an empty status description.  
  **A:** New means no sale time and empty status. Process new customers, previous out-of-stock retries, then registration-limit retries eligible the next day.
- **Q:** **Database Q15 · On the first day of a month, out-of-stock or maximum quota first?** Your example (“Month 2, Day 1: 20, 3, 4, 5, 21 …”) puts the out-of-stock customer before last month’s maximum-quota customers. The saved query does the opposite ([F145](2026-11-25-plan-database-customer-selection.md#f145--verified--the-saved-query-and-the-owners-month-start-example-disagree)).  
  **S:** follow your example. The DB2 preview uses your order, and the saved query in `db_query/` stays as it is for reference.  
  **A:** On the first processing day, follow those three groups with the previous month's maximum-quota retries, then ordinary oldest-first customers.
- **Q:** **Database Q16 · Exactly when is a customer an anomaly, and who brings them back?** You wrote “3 to 6 consecutive months”. What counts as hitting the maximum quota in a month: the “Max kuota reached” status at least once in that calendar month? What counts as a successful transaction: a confirmed sale (`KUOTA` went up)?  
  **S:** a customer is an anomaly after **3** consecutive calendar months (WIB) with at least one “Max kuota reached” status and **no** confirmed sale in any of those months. An anomaly is excluded from the list and shown in a separate review list. Only the owner can bring a customer back. Start with 3 and change the number later if it removes too many customers.  
  **A:** Agree with the three consecutive WIB months, zero confirmed sales and owner-only reinstatement described above.
- **Q:** **Database Q17 · How is the share outside Lowokwaru counted, and what happens at the limit?** You set a target of 30% and a hard limit of 50%.  
  **S:** count confirmed sales per operator per calendar month (WIB). The outside list is used only when the day’s eligible Lowokwaru list is empty. Below 30% it is used freely. From 30% to 50% the preview shows a warning. At 50% the outside list is not offered for the rest of the month. Who chooses the outside option: the operator each day, or a setting per operator?  
  **A:** Count confirmed sales per operator per WIB month. The operator may choose outside only after exhausting eligible inside customers. Warn at 30%, reject a sale that would exceed 50%, and close outside selection for the month once 50% is reached. On 2026-11-30 the owner specified that the API caller supplies each operator’s confirmed inside and outside sales and closure state, matching the preview CLI inputs (D2).
- **Q:** **Database Q18 · Where does each customer’s monthly limit come from?** Q2 says the limit is usually 4 a month, but can be 8 or 1. Q4 says it is capped at 4 and `MAX_KUOTA` is normally 4 or 5. The tables have no column for a per-customer limit: `MAX_KUOTA` is the highest quota ever reached ([F146](2026-11-25-plan-database-customer-selection.md#f146--verified--the-code-matches-the-owners-meaning-of-max_kuota-and-resets-quota-at-app-start)). The saved query allows `KUOTA` up to 5.  
  **S:** the shop decides the limit and tells us with the “Max kuota reached” status. The database does not store the limit. Keep the saved query’s `KUOTA <= 5` filter until you choose a different number.  
  **A:** Agree. The shop determines the limit. Retain the preview filter KUOTA <= 5 and keep MAX_KUOTA as the historical high.
- **Q:** **Database Q19 · Does the reset to 0 need its own job at 00:00, or is “treat as 0” enough?** Today the reset runs each time the app starts and sets last month’s quota to 0 ([F146](2026-11-25-plan-database-customer-selection.md#f146--verified--the-code-matches-the-owners-meaning-of-max_kuota-and-resets-quota-at-app-start)). A preview run on the 1st before the app starts still sees last month’s numbers.  
  **S:** no scheduled job. The preview treats any quota last updated before 00:00:00 WIB on the 1st as 0, which matches what the app sets when it starts. The boundary is exactly 00:00:00, so there is no gap between 00:00 and 00:01.  
  **A:** Agree. Use effective zero from midnight WIB on the first, with the stored reset at startup.
- **Q:** **Database Q20 · Should a restarted run skip customers already processed today?** You expect a restart to skip customers already in `items.jsonl`. Each run writes into a new folder, and no code was found that reads an earlier run’s `items.jsonl` ([F144](2026-11-25-plan-database-customer-selection.md#f144--partial--a-restarted-run-does-not-read-the-earlier-runs-itemsjsonl)).  
  **S:** first confirm what happens today with one dummy restart in the local shop. With a database list, the list itself skips customers with a final status updated today, so no file needs to be read. That is new behavior and belongs in DB6.  
  **A:** Agree. Verify a dummy restart first. In DB6 skip final outcomes for today and reconcile uncertain outcomes before retry.
- **Q:** **Database Q21 · Is “once a month” a goal or just what oldest-first gives?** With 10,000 customers and about 100 sales a day per operator, one pass through the list takes about 100 days. Oldest-first therefore reaches each customer less than once a month.  
  **S:** oldest-first only, with no once-a-month promise.  
  **A:** Oldest-first after priorities. Target 100 confirmed stock units per operator Monday through Saturday, excluding national holidays. About 4,800 units a month across both operators is an estimate.
- **Q:** **Database Q22 · Can one customer number appear in both operator tables?** You wrote that there must be no duplicate customer. Does that mean once per operator table, or once across both operators?  
  **S:** once per operator table, which is what the primary key enforces today. A customer in both tables is allowed, but the preview reports how many there are.  
  **A:** Each customer belongs to exactly one operator across both tables. Transfers require approval from the operator and the owner. Maintain a 50:50 customer allocation between operators separately inside and outside Lowokwaru. Flag overlaps for review.
- **Q:** **Database Q23 · Where does the anomaly history live if files are archived every January?** The anomaly rule needs several past months. In January, February and March those months fall partly in the previous year, which is archived on 1 January.  
  **S:** a small monthly summary table in the database (operator, customer, month, max-quota-hit yes/no, confirmed sales count), which is not archived. The report files are archived once a year, as today.  
  **A:** Agree to retain a monthly operator/customer summary across the annual archive.
- **Q:** **Database Q24 · Is this index rule acceptable?** You asked for the best approach.  
  **S:** measure on dummy data of realistic size (10,000 rows per operator). Keep an index only if the preview’s median time improves by at least 30% **and** by at least 50 ms over 5 runs, while writes and the monthly reset get no more than 10% slower. Otherwise, drop it and record the numbers.  
  **A:** Agree to the five-run median, both improvement thresholds and the write/reset guard above.
- **Q:** **Database Q26 · What do the deduplication privilege checks return, and is `DB_USER` the `postgres` superuser?** Added 2026-12-05. Before the first live deduplicate, the guide asks for a read-only query that shows `can_read` and `can_delete` for the writer login on both operator tables and the table and schema owners. [Deduplicate setup](../guides/operator-api-guide.md#deduplicate-across-operator-tables) · DEC-047  
  **S:** run the query and share only the true/false results and the owner role names. If `DB_USER` is `postgres`, say so: a superuser passes every privilege check, so the query proves nothing, and moving the worker to a dedicated writer login becomes a separate decision.  
  **A:** *(Partly answered on 2026-12-15: PostgreSQL 18.4, `postgres` owns the app schema and both operator tables, and the checked login has `can_read` and `can_delete` on both. Still open: whether that login is a superuser, which would make the result prove nothing.)* `rolsuper` is `true` (owner, 2026-12-15, DEC-087): the login is a superuser, so the check proves nothing. Proposal, pending the owner's approval: before the first live deduplicate, a dedicated writer login with only the rights it needs, as a separate change with a backup. Nothing is built.

#### Database Q27 · Pengisian mundur riwayat bulanan sebelum arsip 1 Januari

**Q:** Aturan anomali (Q16) memerlukan tiga bulan berturut-turut. Kejadian "Max kuota reached" di bulan lalu hanya ada di file laporan 2026, yang diarsipkan pada 1 Januari (Q7). Bolehkah dibuat satu perintah yang **Anda jalankan sendiri** untuk membaca laporan Oktober sampai Desember 2026 dan mengisi riwayat bulanan? Pencatatan bulan berjalan tidak menunggu jawaban ini. Ditambahkan 2026-12-22. Status 2026-12-23: pencatatannya sudah dibangun, pengisian mundur belum. [Langkah dan waktunya](2026-11-25-plan-database-customer-selection.md#anomaly-rule-and-monthly-history--status-2026-12-23)\
**S:** Ya. Perintah itu lebih dulu menampilkan jumlah saja, tidak mengubah apa pun tanpa konfirmasi, dan agen tidak membaca laporannya. Dengan pengisian mundur, aturan bisa mulai pada Januari 2027. Tanpa itu, paling cepat 1 April 2027, dan arsip laporan tidak perlu ditunda.\
**A:** "Tidak, hitung dari bulan penuh setelah pemasangan" (owner, 2026-12-23, DEC-101). Tidak ada perintah pengisian mundur dan laporan lama tidak dibaca. Yang sudah dibangun memang menghitung begitu. Bila migrasi 010 dipasang sebelum 1 Januari 2027, aturan paling cepat berlaku 1 April 2027.

#### Database Q28 · Hitungan setelah kustomer dikembalikan

**Q:** Setelah Anda mengembalikan kustomer dari daftar aturan tiga bulan, kapan hitungannya mulai lagi? Q16 tidak menyebutkannya. Ditambahkan 2026-12-23. [Yang dibangun](../activities/2026-12-23-three-month-rule.md#how-it-works)\
**S:** Mulai dari bulan penuh berikutnya. Contoh: dikembalikan 10 April, maka Mei sampai Juli dihitung, dan kustomer itu paling cepat tertahan lagi pada 1 Agustus. Ini sudah dibangun sebagai asumsi dan mudah diubah. Pilihan lain: bulan pengembalian ikut dihitung, atau kustomer yang pernah dikembalikan tidak pernah ditahan lagi.\
**A:**

#### Database Q29 · Mengamankan perintah sync-report yang lama

**Q:** Perintah `scripts/db_management.py sync-report` bisa menghitung satu penjualan dua kali bila waktu resinya berbeda dari laporan, dan bisa menghidupkan lagi baris yang sudah dibuang deduplikasi ([F826](../activities/2026-12-23-database-maintenance.md#f826--verified--the-command-line-sync-can-count-a-sale-twice)). Bolehkah perintah itu memakai pemeriksaan yang sama dengan **Re-sync report**? Ditambahkan 2026-12-23.\
**S:** Ya. Akibatnya, sinkronisasi manual bisa menahan lebih banyak baris daripada sekarang. Sampai diputuskan, pakai **Re-sync report** untuk run dari API atau GUI.\
**A:** "Ya, amankan CLI juga" (owner, 2026-12-23, DEC-102). Pertanyaan yang dijawab menyebutkan akibatnya: lebih banyak baris yang meragukan akan ditahan. Sudah dibangun. [Perubahan](../activities/2026-12-23-sync-report-command.md)

#### Database Q30 · Adopsi skema dan penulis ternormalisasi

**Q:** Apakah TaskBot pindah dari dua tabel operator ke skema ternormalisasi, dengan satu data untuk tiap nomor kustomer (DB3 dan DB4)? Ditambahkan 2026-12-24 dari [#20](https://github.com/refido/TaskBot/issues/20).\
**S:** Belum. Tidak ada rencana yang memerlukannya, dan aturan tiga bulan sudah dibangun tanpa itu. Bila nanti diperlukan, adopsi menjadi paket tersendiri dengan migrasi, undo dan salin balik yang ditinjau, dan semua pembaca tabel ikut pindah. [Yang masih kurang](../activities/2026-12-24-queue-adoption-rehearsal.md#what-an-adoption-still-needs)\
**A:** "Siapkan gladi backup, restore, dan rollback untuk mempertimbangkan adopsi nanti" (owner, 2026-12-24, DEC-106, disampaikan koordinator). Gladinya [selesai](../activities/2026-12-24-queue-adoption-rehearsal.md). Jawaban ini bukan persetujuan adopsi, jadi ya atau tidaknya masih kosong.

#### Database Q31 · Login worker dengan hak terbatas

**Q:** Pada 15 Desember `DB_USER` tercatat sebagai superuser (DEC-087). Bila masih begitu, satu kesalahan di worker bisa mengubah seluruh server PostgreSQL. Bolehkah worker memakai login baru yang hanya punya hak yang diperlukan? Ditambahkan 2026-12-25 dari [#23](https://github.com/refido/TaskBot/issues/23).\
**S:** Ya, satu login terbatas untuk semua tugas worker, setelah satu run yang Anda awasi. Login lama tetap dipakai untuk migrasi, undo, restore dan backup. Login terpisah khusus deduplikasi tidak saya sarankan, karena TaskBot hanya punya satu `DB_USER` untuk worker dan pemisahannya perlu perubahan kode. Haknya baru usulan dan tidak dijalankan sebelum Anda menjawab ya. [Hak yang diusulkan](../activities/2026-12-25-maintenance-least-privilege.md#the-proposed-worker-login)\
**A:**

### Project structure plan questions

From the [project structure plan](2026-11-25-plan-project-structure.md). The “was S-Q…” notes give the earlier IDs.

- **Q:** **Structure Q1 · Which service names should the folders use?** (was S-Q1) The proposed folder names are `web_automation`, `business_workflow`, `puzzle_solving`, `database`, `reporting`, `api`, `command_line`, `session_export` and `shared`. Alternatives are shorter names (`web`, `workflow`, `puzzle`, `db`, `reports`) or Indonesian names.  
  **S:** use the proposed English names. They are full words, they say the job, and they do not clash with today’s `src/web/` while both exist.  
  **A:** Yes, go with the proposed English names.
- **Q:** **Structure Q2 · English or Indonesian names for shop pages?** The shop pages are named after their Indonesian titles today: `penjualan_page.py` (sales) and `cek_penjualan_page.py` (check sales). Options: (a) keep the Indonesian names, (b) use English module names and write the Indonesian page title in the docstring and the glossary, (c) both, with an English alias.  
  **S:** (b). The English name explains the job. The docstring keeps the link to what the operator sees on screen.  
  **A:** Yes, option (b). Go with English names and docstrings that say the Indonesian title.
- **Q:** **Structure Q3 · May a move update the import lines in existing tests?** Tests swap out names on the module where the code looks them up ([F135](2026-11-25-plan-project-structure.md#f135--verified--tests-swap-out-names-on-the-module-that-uses-them)). After a move, a test that still swaps the name on the old path changes the old module only, so the swap no longer reaches the code under test. The agent rules say “do not modify existing tests to make them pass”.  
  **S:** allow one narrow exception for restructuring phases. A test may change *only* its import lines and the module it swaps names on, to the new path. No assertion, test data or expected value may change. Each such test is listed in the phase doc with its diff.  
  **A:** Skip/Ignore all the tests for now, and we will have a new plan to fix them after the restructuring is done. The new plan will include a list of all the tests that need to be fixed, and we will fix them in a separate phase.
- **Q:** **Structure Q4 · Is a changed module name in `application.jsonl` acceptable?** The JSON log files store the Python module name, function, file and line of every log call ([F136](2026-11-25-plan-project-structure.md#f136--verified--json-logs-record-the-python-module-name)). Moving a module changes the `name`, `module` and `file` fields. Phase 1’s diagnostic rule compares log events, severity, counts and order, not these fields.  
  **S:** accept the change of these four fields (`name`, `module`, `file`, `line`) in the JSON logs only. The text log and all business reports must stay byte-identical. Record the old → new module name in each phase doc.  
  **A:** Yes, accept the change of these four fields in the JSON logs only. The text log and all business reports must stay byte-identical. Record the old → new module name in each phase doc.
- **Q:** **Structure Q5 · Who still uses the old import paths and commands?** (was S-Q2) Does anyone import TaskBot modules directly, start a scheduled command, run `scripts/db_management.py`, `user_sessions.py`, `nik_parser.py` or the quota recovery command, or keep a tool outside this checkout?  
  **S:** keep every existing command and import path working through R0–R9. Collect the actual callers before Phase R10 removes anything.  
  **A:** Yes, keep every existing command and import path working through R0–R9. Collect the actual callers before Phase R10 removes anything. As far as we know, no one outside the repo uses any of the old paths or commands, after you check the list of callers in Q5. If no one outside the repo uses them, we can remove the old paths and commands in R10.
- **Q:** **Structure Q6 · Which files are read outside TaskBot?** (was S-Q3) Who uses per-customer CSV/JSONL files, run summaries, session exports, diagnostics, rotated logs or browser profiles? Do other tools need the exact paths or bytes?  
  **S:** no output path or format changes in this plan. A format change gets its own decision with a named owner and a sample use.  
  **A:** From what I know, mostly is for dev analysis and debugging. And when the client wants to see the results we can just give them the files. Its works for both the dev and the client. But if there a better approach to give the client the results, we can discuss it in a separate plan. No output path or format changes in this plan.  
- **Q:** **Structure Q7 · What is the first API operation for, and who may call it?** (was S-Q4) Options: read a finished run’s totals, preview the next-customer list, start a run, recover a run. Who may see totals, individual results or customer numbers? What if someone presses Start twice?  
  **S:** the first operation is “read a finished run’s totals”, with no customer numbers, for the owner only, on the local machine. Starting or recovering a sale is a separate decision with its own safety tests.  
  **A:** Yes, all of the suggested answer. The main goal is the API is consumed by the GUI, and the GUI is consumed by the owner only. The API is not for public consumption, and it is not for any other person to use. The API is for the GUI to consume, and the GUI is for the owner to consume.
- **Q:** **Structure Q8 · How should allowed imports be enforced?** Options: (a) a new pytest test that reads every module’s imports with the standard library `ast` module and checks them against the allowed-imports table, with no new dependency, (b) the `import-linter` tool, which is a new dev dependency, (c) review only.  
  **S:** (a). It is enforced on every run, needs no dependency approval, and a new test does not modify existing ones.  
  **A:** Follow best practice from Ruff and MYPY. Use the `import-linter` tool, which is a new dev dependency. It is enforced on every run, needs no dependency approval, and a new test does not modify existing ones.
- **Q:** **Structure Q9 · Where is the mypy strict list?** The agent rules say new modules join the mypy strict list in `pyproject.toml`, but that list does not exist yet ([F139](2026-11-25-plan-project-structure.md#f139--contradicted--the-mypy-strict-list-the-rules-describe-does-not-exist)). Restructuring creates many new modules. Options: (a) create the list in Phase R1 with the strict flags written out one by one (never `strict = true`), empty at first, (b) leave it out of this plan.  
  **S:** (a). It needs your approval because it changes `pyproject.toml`. New modules are added as they pass.  
  **A:** Go with option (a). New modules are added as they pass. The strict list is created in Phase R1 with the strict flags written out one by one (never `strict = true`), empty at first.
- **Q:** **Structure Q10 · Which service moves first?** (was S-Q6)  
  **S:** the order in the phase table, starting with the shared helpers and ending with the business workflow. It goes from the least-connected code to the most-connected. Restructuring and the database plan can run in parallel, but never in the same phase or branch. If replacing the manual customer list is more urgent, start the database plan first.  
  **A:** Go with the order in the phase table, starting with the shared helpers and ending with the business workflow. It goes from the least-connected code to the most-connected. Restructuring and the database plan can run in parallel, but never in the same phase or branch.
- **Q:** **Structure Q11 · How long do old import paths stay?** (was S-Q5)  
  **S:** until Phase R10. They are removed only after Q5 has a list of callers and nothing outside the repo uses them. A one-line deprecation note goes in each old module’s docstring. There is no runtime warning, because a warning would change stderr.  
  **A:** Yes, until Phase R10. They are removed only after Q5 has a list of callers and nothing outside the repo uses them. A one-line deprecation note goes in each old module’s docstring. There is no runtime warning, because a warning would change stderr. With one week without errors while running the services.
- **Q:** **Structure Q12 · Keep `src` as the package name?** Every import starts with `src.`. A real package name (for example `taskbot`) is common best practice, but it changes every import line and every command.  
  **S:** keep `src` in this plan and decide on a rename after R9, when the inside is clear.  
  **A:** Yes, keep `src` in this plan and decide on a rename after R9, when the inside is clear. The rename can be done in a separate plan after the restructuring is done.

**Follow-up questions from the owner’s answers (2026-11-26).**

- **Q:** **Structure Q13 · Stop running the existing tests, or only stop fixing and writing them?** You asked to skip all tests during restructuring and plan them afterwards. There are two parts to that. (a) **Writing and fixing tests:** no new tests, and no fixing of tests a move breaks. Agreed, this saves the most time. (b) **Running the 1,450 existing tests:** this takes minutes and is the cheapest warning that a move broke something, for example a lost `monkeypatch` ([F135](2026-11-25-plan-project-structure.md#f135--verified--tests-swap-out-names-on-the-module-that-uses-them)). The **golden master** is not a pytest test. It runs the app in the local dummy shop and compares reports and database rows byte for byte. It is the only proof that behavior did not change. Without it, a move cannot be shown to be safe.  
  **S:** do (a). Keep running the existing tests as a *report only*: a failing test no longer blocks the commit, but each failure is listed in the phase doc as input for the later test plan. Keep the golden master as a blocking check. The agent rules (§4, §5 gate step 4) get a matching exception for restructuring phases.  
  **A:** See Modernization Q7. Defer test migration and review existing failures in phase reports.
- **Q:** **Structure Q14 · Is `import-linter` approved as a new dev dependency, with its settings in `pyproject.toml`?** Your answer to Q8 chose `import-linter`. It is a new dev dependency, so it changes `pyproject.toml` and `uv.lock`, which the agent rules say needs approval. It runs as its own command, `lint-imports`, not as a pytest test, so it keeps working even if tests are skipped.  
  **S:** yes. Pin the newest release at least two weeks old in the dev group, put its contracts (the allowed-imports table above) in `[tool.importlinter]` in `pyproject.toml`, and add `uv run --locked lint-imports` to the gate after mypy. Today’s four known violations (F134) are listed as ignored imports until the phase that removes them.  
  **A:** Keep Ruff and mypy. Do not add import-linter.
- **Q:** **Structure Q15 · What counts as “one week without errors” before R10?** Your answer to Q11 adds a week without errors while running the services.  
  **S:** 7 consecutive days of normal daily runs on the restructured code, with exit code 0 and no `ImportError`, `ModuleNotFoundError` or `AttributeError` in `application.log`. You confirm it, because only you run the real operation.  
  **A:** Agree to the seven consecutive normal-run days and owner confirmation described above.

**Follow-up questions from Phase R1 (2026-11-26).**

- **Q:** **Structure Q16 · Which services may the session export import?** The allowed-imports table has no row for `session_export`. Today its export service imports the login and dashboard page objects, which go to `web_automation` ([F167](../activities/2026-11-26-structure-r1-safety-rails.md#f167--verified--five-import-lines-cross-a-forbidden-boundary-today)). Options: (a) add a row: `session_export` may import `web_automation`, and must never import `business_workflow`, `database`, `reporting` or `api`; (b) move the export into `web_automation`; (c) leave it unlisted, so every import it makes counts as forbidden.  
  **S:** (a). The export logs in and reads the dashboard, so it needs the pages, but it is a separate tool with its own command.  
  **A:** Keep `session_export` as its own command. Allow it to import `web_automation` because it uses the login and dashboard pages. Keep imports from `business_workflow`, `database`, `reporting`, and `api` disallowed.
- **Q:** **Structure Q17 · Where do `run_context.py` and `nik_parser.py` go?** The “Where today’s modules go” table names neither ([F168](../activities/2026-11-26-structure-r1-safety-rails.md#f168--verified--three-modules-have-no-target-service-yet)). `src/config.py`, which goes to `shared`, imports `run_context.py`. The reporter, which may import only `shared`, imports `nik_parser.py`. Options: (a) both go to `shared`; (b) `nik_parser.py` goes to `business_workflow`, and the reporter’s import of it becomes a listed exception.  
  **S:** (a). Anything else makes `shared` or `reporting` import another service. `inspect_env.py` stays at the root as a local tool that agents never run.  
  **A:** Put both in `src/shared/`. The configuration module needs `run_context.py`, and the reporter needs `nik_parser.py`. This lets both callers follow the planned import rules without an exception. *(Applied in Phase R2.)*
- **Q:** **Structure Q18 · Should `warn_redundant_casts` be turned on for the whole project?** It is one of the 13 flags of mypy 2.4.1 `--strict`, but mypy accepts it only in the global `[tool.mypy]` section, so the strict list cannot hold it ([F165](../activities/2026-11-26-structure-r1-safety-rails.md#f165--verified--the-mypy-strict-list-exists-and-is-empty)). With it turned on globally, `mypy .` printed `Success: no issues found in 145 source files`. Options: (a) turn it on globally, a config change; (b) leave it out.  
  **S:** (a). It passes today, only flags casts that do nothing, and never changes runtime.  
  **A:** Yes. Enable `warn_redundant_casts` in the global `[tool.mypy]` section. It flags unnecessary casts during type checking. The Phase R1 trial with it enabled reported `Success: no issues found in 145 source files`. [Recorded trial](../activities/2026-11-26-structure-r1-safety-rails.md#f165--verified--the-mypy-strict-list-exists-and-is-empty) *(Applied in Phase R2. The owner’s link pointed at a local file path; it now points at the same finding.)*
- **Q:** **Structure Q19 · Does each move add a contract test, or is a one-off check enough?** The per-move checklist (step 6) adds a new test that checks old path `is` new path. Modernization Q7 and Structure Q13 defer new tests. R2 proved the identity with a one-off check recorded in its doc and added no test ([F173](../activities/2026-11-26-structure-r2-shared-helpers.md#f173--verified--every-old-path-returns-the-moved-module-itself)). Options: (a) a one-off check in every phase doc, with the tests written later in the test plan; (b) add the contract test in each move phase, as an exception to Q7.  
  **S:** (a). It follows your test decision, and the golden master stays the blocking proof. List the missing contract tests as the first item of the later test plan.  
  **A:** One-off check (recommended option, chosen 2026-11-26): each phase proves old-is-new with a recorded check and adds no test. The missing contract tests become the first item of the later test plan.
- **Q:** **Structure Q20 · May the Ruff exemption for the puzzle code move with it in R3?** `pyproject.toml` exempts `src/vision/**` and `src/pipelines/slider/**` from Ruff rule `RUF046`, because `int(...)` around NumPy and OpenCV values is deliberate. R3 moves that code to `src/puzzle_solving/image_matching/` and `src/puzzle_solving/slider_movement/`. Without the exemption, `ruff check .` fails with 32 `RUF046` findings (`ruff check --config 'lint.per-file-ignores = {}' src/vision src/pipelines`), and removing the `int(...)` would change behavior. Options: (a) replace the two entries with `"src/puzzle_solving/image_matching/**"` and `"src/puzzle_solving/slider_movement/**"`; (b) one entry for all of `src/puzzle_solving/**`, which also exempts the puzzle service; (c) keep the old entries and add the new ones.  
  **S:** (a). The exemption covers exactly the same code as today. The old folders then hold only stand-ins without `int(...)`.  
  **A:** Two exact new paths (recommended option, chosen 2026-11-26): replace both entries with `"src/puzzle_solving/image_matching/**"` and `"src/puzzle_solving/slider_movement/**"`. *(Applied in Phase R3, [R3 doc](../activities/2026-11-26-structure-r3-puzzle-solving.md).)*

**Follow-up questions from Phase R4 (2026-11-26).**

- **Q:** **Structure Q24 · May tracebacks change in file path and line number when a module moves?** Recorded Python tracebacks name the file and line of each frame. In the golden master, 12 tracebacks in the JSON logs (`extra.exception_traceback`) name the database files (R4) and the reporter files (R5), and the console output of the “file persistence failed” case names `src/web/reporter.py` (R5). Structure Q4 covered only the `name`, `module`, `file` and `line` fields. Options: (a) allow the file path and line number of moved or edited modules to change, in the JSON logs and on the console, as long as the exception type, the message, the function names, the code lines and the frame order stay identical; (b) allow it in the JSON logs only, which blocks R5; (c) not allowed, which blocks R4 and R5.  
  **S:** (a). It is the same information Q4 already accepts, and each phase doc proves the rest of every traceback is unchanged.  
  **A:** Paths and lines only (recommended option, chosen 2026-11-26). *(Applied in Phase R4, [F196](../activities/2026-11-26-structure-r4-database-service.md#f196--verified--the-golden-master-passes-and-logs-change-only-where-q4-and-q24-allow).)*

**Follow-up questions from Phase R5 (2026-11-26).**

- **Q:** **Structure Q25 · May the `log_print` caller fields change when a module moves?** `log_print` writes its caller’s module name, function and line into the JSON logs as `extra.source_module`, `extra.source_function` and `extra.source_line`. Moving the reporter changes `extra.source_module` on 316 golden-master records, and added docstrings shift `extra.source_line`. Q4 covered only `name`, `module`, `file` and `line`. Options: (a) treat `extra.source_module` and `extra.source_line` like the Q4 fields, in the JSON logs only, with `extra.source_function` and everything else identical; (b) no, which stops R5.  
  **S:** (a). It is the same information as the Q4 fields under other names.  
  **A:** Yes, same as Q4 (recommended option, chosen 2026-11-26). *(Applied in Phase R5, [F202](../activities/2026-11-26-structure-r5-reporting-service.md#f202--verified--logs-change-only-where-q4-q24-and-q25-allow).)*

**Questions answered before Phase R6 (2026-11-26).**

- **Q:** **Structure Q29 · Where do the shared result types go?** The page objects import customer states, precheck actions and the sale outcome from `src/application/models/`. The plan offered `shared/` or `business_workflow/outcomes`.  
  **S:** `src/shared/`. Both the web page automation and the business workflow use these types, and every service may import `shared`. Under `business_workflow`, the web page automation would import the workflow, which the import rules forbid.  
  **A:** Use `src/shared/` (2026-11-26). *(Applied in Phase R6, [F206](../activities/2026-11-26-structure-r6-web-automation.md#f206--verified--the-web-page-automation-imports-no-other-service).)*
- **Q:** **Structure Q30 · May R6 rename the `Helpers` class to `PuzzleImageCapture`?** The class saves the puzzle images from the page. Its name is used by the customer loop and replaced by a test.  
  **S:** Yes, and keep `Helpers` as an alias of the same class until R10, so nothing that uses the old name breaks.  
  **A:** Rename the `Helpers` class to `PuzzleImageCapture` (2026-11-26). *(Applied in Phase R6 with the alias, [F209](../activities/2026-11-26-structure-r6-web-automation.md#f209--verified--helpers-is-renamed-to-puzzleimagecapture-and-stays-an-alias).)*

**Questions answered after Phase R7 (2026-11-27).**

- **Q:** **Structure Q31 · Should the precheck observer be typed strictly now?** It is the one web automation module off the strict list. Options: (a) keep it unchanged and off the list; (b) change the lines that call `snapshot()` and `resolver()` (a typed local, a `cast()` or an inline suppression), which changes the code line a traceback through them prints (Structure Q24).
  **S:** (a). The observer takes its dashboard as `Any` on purpose, because tests pass lightweight stand-ins, so (b) would only assert the return type without checking anything, at the cost of changing a line that runs for every customer. The useful version comes with the test plan: once the tests use typed fakes, the observer can take a typed dashboard without the `getattr` fallback, and mypy then checks it for real.
  **A:** The owner asked for the approach with the most benefit (2026-11-27): (a), with typing the observer as a test-plan item.
- **Q:** **Structure Q32 · May the restructuring leave tests failing when their patch targets move?** Splitting further moves methods away from the module on which some tests replace `expect` or `log_print`, so those tests fail or stop reaching the code.
  **S:** Yes, with limits: accept only failures whose whole cause is a test's replacement not reaching moved code; prove each with a diagnostic run that applies the same replacement to the new module; keep the golden master, a run-time identity check of the moved code and all other tests blocking; list every affected test for the test plan.
  **A:** The owner (2026-11-27): failing current tests are acceptable if the restructuring becomes better, because the tests will be reworked anyway; go with the best option. *(Applied with the limits above in the second R8 iteration, [F228](../activities/2026-11-27-structure-r8-dashboard-by-job.md#f228--verified--the-owner-accepted-test-failures-caused-only-by-moved-patch-targets).)*
- **Q:** **Structure Q33 · Import names used in annotations at run time in modules without postponed annotations?** Should the agent rules allow these imports so that tools such as `inspect.signature` can resolve annotation names?\
  **S:** Yes. Import the names at run time when signature inspection needs them. Keep `TYPE_CHECKING` for names used only by the type checker or where a runtime import would create a cycle.\
  **A:** Approved by the owner on November 27. Preserve runtime imports and signatures when changing annotations. In modules without `from __future__ import annotations`, import annotation names at run time when signature inspection needs to resolve them. Keep the `TYPE_CHECKING` cases described above. The fourth R8 iteration applied this approach and restored evaluation of five annotations. The owner’s revised agent files are committed as `18ee5a5`. [AGENTS.md](../../AGENTS.md) · [CLAUDE.md](../../CLAUDE.md) · [R8 evidence](../activities/2026-11-27-structure-r8-split-reporter.md#f237--verified--five-annotations-from-r4-r6-and-r7-evaluate-again-supersedes-part-of-f212-and-f217)

**Questions asked after Phase R8 (2026-11-27).** From the [follow-up plan for `process_single_nik`](2026-11-27-plan-split-process-single-nik.md).

- **Q:** **Structure Q34 · May the split of `process_single_nik` change traceback frames and the `function` field of log records?** Moving its phases into methods of the same class adds one frame per step to a logged traceback and gives the moved log calls a new function name. Structure Q4 and Q24 allow only the module, file and line fields and frame paths and lines to change.\
  **S:** Yes, for this refactor only. Every changed frame and function name is listed in the activity note, and everything else in the logs must stay equal.\
  **A:** Yes (2026-11-27): go ahead with the refactoring; every change must be documented.
- **Q:** **Structure Q35 · May the agent add a contract-test file for the 15 ways `process_single_nik` can end?** The temporary pytest exception allows only approved new tests. The tests run on the unchanged code first and fill two gaps (a failed customer update, a failed quota checkpoint).\
  **S:** Yes. The tests describe today's behavior and become the gate for the refactor; they also serve the test plan.\
  **A:** Yes (2026-11-27).

**Questions asked in Phase R9 (2026-11-27).**

- **Q:** **Structure Q36 · Are the fields of `read_run_totals` approved, and may R9 add a contract test for it?** The response holds a run's id, status, start and end times, and per operator its label, status, completed, skipped and failed counts, and requested, processed and remaining counts. It holds no customer numbers, names, emails, file paths or error texts. The temporary pytest exception allows only approved new tests.\
  **S:** Yes to both. The fields are what the console's RUN SUMMARY and `run_meta.json` already show the owner. One contract-test file would turn the two R9 check scripts into tests on synthetic run folders: the counts equal the console's rule, missing and partial runs, and no customer number in the response.\
  **A:** Yes to both (2026-11-27). *(Applied in Phase R9: the contract test is `tests/contract/test_api_run_totals.py`.)*

#### Structure Q37 · Scope of R11 to R13

**Q:** The read-only root review of 2026-12-17 recommends R11 (tidy the diagnostic tool and root files, judging `inspect_env.py` without running it), R12 (move the session export modules to `src/session_export`, keeping `user_sessions.py`) and R13 (move the CLI logic to `src/command_line`, leaving `main.py` thin). R14 to R16 are later proposals tied to packaging (#28). Which of R11 to R13 should be built, and before or after the first push? Added 2026-12-21. [Root review](../handoff/2026-12-17-handoff.md#6-review-root-rekomendasi-dan-usulan)\
**S:** All three, after the first push, one phase per branch with the golden master, the GUI tests and a check that every moved patch target still intercepts. They change no behavior, so they need not delay the first push.\
**A:** *(Replaced by Q38 on 2026-12-22. Please answer Q38 instead.)*

#### Structure Q38 · Revised scope of R11 to R16

**Q:** A second review on 2026-12-22 changes the proposal of Q37. May these steps be built, each on its own branch and without a behavior change? (a) R14a, one module for the worker supervisor's turn. (b) R12, session export moves to `src/session_export`. (c) R11, delete `inspect_env.py`. (d) R13, one module that prepares and runs the accounts of a run, used by the CLI and the worker, later. R14b, R15 and R16 would be dropped. Added 2026-12-22. [Revised R11–R16](2026-11-25-plan-project-structure.md#r11r16--revised-after-the-december-22-review)\
**S:** Yes to (a), (b) and (c) now, and (d) after the packages that change `api_worker.py`. No other work waits for this answer. `inspect_env.py` prints the lengths of values from your real `.env` and nothing uses it. Say so if you still run it yourself, and it stays.\
**S (updated 2026-12-24):** Yes to (b) with (c) as one small package, then (d), which no longer waits because the packages that changed `api_worker.py` are merged. Reduce (a) to moving the deduplication step: P6 and the recovery lane already gave the other jobs their own modules. [Recheck](2026-11-25-plan-project-structure.md#r11r16--revised-after-the-december-22-review)\
**A:**

### Operator API plan questions

From the [operator API plan](2026-11-28-plan-operator-api.md). The owner answered API Q1–Q9 on 2026-11-28, and the plan's second revision applies them. API Q10–Q12 follow from those answers and were answered the same day.

The owner answered API Q13 on 2026-11-30 and API Q14 on 2026-12-01. The choice between worker delegation and the writer login is pending when A6 starts. [A6 activity open items](../activities/2026-11-28-operator-api-a0-a5.md#open-items)

- **Q:** **API Q1 · May the owner's GUI queue a sale through the API?** Structure Q7 says the API is read-only and never starts a sale ([F266](2026-11-28-plan-operator-api.md#f266--contradicted--starting-a-run-conflicts-with-structure-q7-and-the-allowed-imports-table)).\
  **S:** Amend Q7 as follows. The API may store a run (operator plus ordered customer numbers) in its own schema. Only a separate worker process executes it. `api` may write `taskbot_api` and still never imports `business_workflow` or `web_automation`. The trade-off is a second process to start, in exchange for an API that cannot run a sale and survives restarts without affecting one.\
  **A:** There was a misunderstanding on my part; the "read-only" mode—where no new sales can be initiated—is a safeguard to be used during the implementation of a restructuring process. For the API, standard CRUD operations will be permitted, while for the GUI, a sales queue mechanism (via the API) will also be implemented. Regarding imports, we shouldn't perform them directly, as that would place an unnecessary load on `business_workflow` or `web_automation`. My idea is to handle imports through a dedicated controller—essentially a Model-Controller-API pattern. In this setup, `business_workflow` or `web_automation` acts as the model, which is accessed by a controller, and the controller is then accessed via an API. That's the general approach; is there a specific, established name for this pattern? Ultimately, the primary goal of this API plan is to enable all existing functionality (currently handled via CLI + .env) to be accessible through an API, which will subsequently also support a GUI. *(Applied: Structure Q7's read-only rule now covers the restructuring only. The pattern is a layered architecture with a service layer. The plan adds `src/controllers/` and maps every CLI function to an API route. [Layers](2026-11-28-plan-operator-api.md#layers-model-controller-api) · [CLI functions](2026-11-28-plan-operator-api.md#cli-functions-and-their-api))*
- **Q:** **API Q2 · Separate worker process or a background thread inside the API?**\
  **S:** A separate `api_worker.py`. A thread would put the browser and the sale inside the HTTP process and break the import rule. The trade-off is one more command in the start-up routine.\
  **A:** Yes, separate them or set them up in parallel. *(Applied: two processes running side by side, started together by `taskbot_serve.py`.)*
- **Q:** **API Q3 · Where do operator IDs and display names live?** Options: (a) `.env` stays the source, and the API lists them read-only; (b) a database operator registry now.\
  **S:** (a). The slot `n` binds credentials, ID, name and table together, and the writer and quota recovery read them from `.env` ([F272](2026-11-28-plan-operator-api.md#f272--verified--a-database-operator-registry-would-duplicate-the-env-mapping)). A registry belongs with the adoption of the normalized schema (DB6). With (a), adding an operator still means editing `.env` and restarting both processes.\
  **A:** Create a new table to store the data and integrate it with the database schema, ensuring proper normalization. My suggestion is to implement a parameterized approach; this will make future modifications easier while maintaining security. Currently, any changes require editing the `.env` file, which necessitates a full rebuild of the backend—a process we want to avoid, especially since this project is intended to serve as a backend API. *(Applied: `taskbot_app.operator`, `operator_credential` and `runtime_setting`, with 16 of the 31 variables moved to the database. A `.env` change needs a restart, not a rebuild ([F275](2026-11-28-plan-operator-api.md#f275--verified--a-change-to-env-needs-a-restart-not-a-rebuild)). The database settings avoid the restart. [Variable split](2026-11-28-plan-operator-api.md#why-only-six-variables-were-api-facing-and-what-changes-now))*
- **Q:** **API Q4 · How long are submitted customer numbers stored, and in what form?** Options: (a) plain `text` in `taskbot_api`, like the `NIK` column of `OPERATOR_n`, erased after N days; (b) encrypted, which needs the `cryptography` dependency and a key in `.env`; (c) erased as soon as the run ends.\
  **S:** (a) with N = 30, matching `LOG_RETENTION`. The masked form and outcome stay for the history. (c) loses the ability to check a run against Rekap Penjualan afterwards.\
  **A:** Yes, option A. Make it similar to how it's currently used in .env, but with N = 90. *(Applied: plain text, with the retention in the `batch_retention_days` setting, default 90. How this fits with deleting finished batches is API Q10.)*
- **Q:** **API Q5 · Batch rules?** Maximum list size, duplicates and format.\
  **S:** At most 200 numbers per run, which leaves room for skips around the daily stop target of 100 units. Duplicates in one request are rejected, although the CLI processes them twice ([F274](2026-11-28-plan-operator-api.md#f274--verified--the-cli-accepts-duplicate-customer-numbers)). Exactly 16 ASCII digits as JSON strings, with no trimming. The CLI's behavior stays as it is.\
  **A:** The format should follow the one currently used in the `.env` file: a long list of 16-digit numbers separated by commas, with a maximum of 50,000 customer numbers per list. Before processing, the system must check whether the customer number already exists in the database (in both `operator_n` tables). If it does not exist, the processing proceeds; if it already exists, it is skipped, and a note can be added indicating that it is already in the database. In short: input → process numbers not yet in the database → save to the database. The system should also track the total number of entries per batch and the number of items remaining to be processed. This allows for flexibility—for example, if a batch contains 1,000 entries and 500 remain after processing, the rest can be handled at a later time. Batches that have been 100% processed should be automatically deleted. Then check whether the processed data is 16 digits or not, if not, it will not be processed/skipped. Exactly 16 ASCII digits as JSON strings, with no trimming. *(Applied: one comma-separated string of at most 50,000 entries. Invalid, empty, duplicate, already-queued and already-in-database entries are skipped with a reason. The batch tracks its total and remaining counts. The check runs at intake and again before the first attempt. [Batches](2026-11-28-plan-operator-api.md#customer-batches-replace-nik_n))*
- **Q:** **API Q6 · May the API return per-customer results?**\
  **S:** Yes, as position, masked number (last four digits) and outcome. That is less than the per-customer report files already show the owner. Full numbers are never returned. The alternative is counts only, which is what R9's totals already give.\
  **A:** Yes, you can, it's similar to the one in the report folder. *(Applied: run items carry the `items.jsonl` fields, and numbers follow the reports' masking rule under the `mask_nik` setting.)*
- **Q:** **API Q7 · May the project add FastAPI and Uvicorn?** Both are runtime dependencies and change `pyproject.toml` and `uv.lock`. The Swagger UI assets load from a CDN at a pinned version. The alternative is vendoring the assets into the repo.\
  **S:** Yes to both packages, with the pinned CDN assets. TaskBot already needs internet for the shop. Python 3.14 wheels are checked before the lock file is committed.\
  **A:** Yes, as suggested.
- **Q:** **API Q8 · Which new tests may the API phases add?** The temporary pytest exception (Structure Q13) allows only approved new tests.\
  **S:** Three new test files that use synthetic data only and change no existing test:
  - `tests/contract/test_api_http.py`: auth, validation errors without values, idempotency and the status codes;
  - `tests/contract/test_api_openapi.py`: the generated document equals `docs/api/openapi.json`;
  - a test-database test for `run_queue.py`: one run under concurrent retries, rollback on a failed item insert, claim order and retention erasure.

  **A:** Yes, as suggested. Using a playwright. *(Applied: the HTTP tests use Playwright's `APIRequestContext` from the existing `pytest-playwright`, which also avoids `httpx` ([F280](2026-11-28-plan-operator-api.md#f280--unverified--fastapis-testclient-needs-httpx)). A Playwright page test covers Swagger UI. The same three files cover the settings, operator and batch routes of the second revision.)*
- **Q:** **API Q9 · How do the CLI and the worker avoid running the same operator at once?** Options: (a) an operating rule plus the worker's own advisory lock; (b) the CLI also takes the lock, which changes CLI behavior.\
  **S:** (a) for the pilot. Decide (b) after A5, with its own golden-master check.\
  **A:** For now use option A, or if there is a better approach/option please do suggest. *(Applied, with a better option: the quota journal's existing exclusive lease already stops a second process on the same operator and database before any sale, with no CLI change ([F278](2026-11-28-plan-operator-api.md#f278--verified--the-quota-journal-lease-already-keeps-two-processes-off-one-operator)). The worker checks the lease and keeps a run queued while the CLI holds it. This is also why the journal stays in `LOCALAPPDATA`. [Worker](2026-11-28-plan-operator-api.md#worker))*
- **Q:** **API Q10 · How do “delete a 100% processed batch” (API Q5) and “keep numbers 90 days” (API Q4) fit together?**\
  **S:** When a batch has no pending item left, its customer numbers are deleted at once. A counts-only summary (total, skips per reason, outcomes) stays 90 days for the history, then goes too. An unfinished batch untouched for 90 days expires and its numbers are deleted. Per-customer results remain in the report folder as today. The alternative is to keep a finished batch's numbers for 90 days as well, which keeps the API item view available longer but stores more customer numbers.\
  **A:** Yes, agreed with your suggestion (2026-11-28).
- **Q:** **API Q11 · How are operator emails and PINs stored in the database?** API Q3 moves them out of `.env`. Options: (a) encrypted in `operator_credential` with Fernet from the `cryptography` package (a new dependency), with the key in `TASKBOT_SECRET_KEY` in `.env`; (b) PostgreSQL's `pgcrypto` extension, with no Python dependency, but the key is sent to the server with each query and can appear in server logs; (c) keep `EMAIL_n` and `PIN_n` in `.env`, with only the other operator data in the database.\
  **S:** (a). The API can write a credential but never read it back, and a database dump alone does not reveal it. The trade-off is one dependency and a key that must be backed up. Without the key, the stored credentials cannot be recovered.\
  **A:** Yes, agreed with your suggestion (2026-11-28).
- **Q:** **API Q12 · What happens to a batch item whose attempt failed for a technical reason?** `error` and `failed_puzzle_solve` are not business outcomes.\
  **S:** It goes back to `pending` and is retried in a later run, at most 3 attempts. After the third it is `done` with its failure outcome and counts as processed. Otherwise one unsolved puzzle would keep a batch from ever finishing, or would be lost on the first try.\
  **A:** Yes, agreed with your suggestion (2026-11-28).

#### Operator API Q13 · Database-queue switch

**Q:** What should happen to an already-queued `database_queue` run when `database_queue_enabled` becomes `false`? New database-queue requests return `409 database_queue_disabled`. Before this decision, the worker still claimed database runs queued before the switch was turned off. Options are (a) keep current behavior and manually cancel queued database-queue runs before starting the worker, (b) cancel a database-queue run at claim time while the switch is off with `status_reason` `database_queue_disabled`, or (c) also cancel queued database-queue runs in the same transaction that switches the setting off. [Run controller](../../src/controllers/runs.py) · [Claiming runs](../../src/controllers/run_execution.py) · [Worker](../../api_worker.py) · [Current procedure](../guides/operator-api-usage-5w1h.md#how)\
**S:** Choose (b), with (c) as an optional addition for immediate feedback. Let a running sale finish.\
**A:** Use both (b) and (c) (2026-11-30, D1). Cancel queued database runs in the switch-off transaction and at claim time whenever the switch is off. Set `status_reason` to `database_queue_disabled`. Runs already marked running finish.

The owner also decided how run-all works in input mode (2026-11-30, D3). An optional comma-separated list per operator creates a batch and run. An operator without an inline list can use its one open usable batch. [Run-all activity](../activities/2026-11-30-api-run-all-and-database-switch.md)

#### Operator API Q14 · GUI repository and architecture

**Q:** Should the GUI live in a `gui/` folder in this repository with its own toolchain and a client generated from `docs/api/openapi.json`, or in a separate repository? Should the backend remain one modular application with API and worker processes from one codebase plus PostgreSQL, or be split into services? [GUI architecture](2026-11-29-plan-gui.md#architecture-and-api-behavior) · [OpenAPI contract](../api/openapi.json) · [API layers](2026-11-28-plan-operator-api.md#layers-model-controller-api)\
**S:** Use this repository and a modular monolith now. Keep the GUI's server URL configurable so the API, worker and database can later run on a server and avoid dependence on the operator's device staying unlocked. Approve server deployment as a separate phase that covers TLS, stronger authentication than a single loopback token, CORS or same-origin serving, a server location for the quota journal, and a check that the shop accepts logins from a server IP.\
**A:** answered 2026-12-01: `gui/` in this repository, as suggested. The backend stays a modular monolith. Server deployment remains a separate, unapproved phase. *(Applied: DEC-042.)*

#### Operator API Q15 · Queue preview order

**Q:** The queue preview (`GET /v1/operators/{operator_id}/queue-preview`) shows the same selection and order a database-queue run uses (DB2). It lists new customers first, then the stock retry, the registration retry, the previous-month maximum-quota retry on the first processing day, and then the oldest update. Rows held for a later day or month follow with their reason. The owner's ad-hoc SQL put previous-month "Max quota reached" first and sorted by `MAX_KUOTA`. Should the preview keep showing the run's actual order? [Customer views](../activities/2026-12-01-queue-preview-and-daily-list.md) · [Usage](../guides/operator-api-guide.md#preview-the-queue-and-list-daily-updates)\
**S:** Keep the run's order, so the preview always shows what the next run will process. A different priority would change the run's own selection (DB2) and needs a separate decision and golden-master comparison.\
**A:**

#### Operator API Q16 · Stop an account when a quota event opens mid-run

**Q:** When a sale's outcome cannot be confirmed during a run, the open quota event makes every remaining customer fail immediately. On 2026-11-30 this produced 1,255 errors and a crashed account thread, instead of the clean stop that happens at account start. Should the account stop at once instead? [F293](../activities/2026-12-01-operator-02-quota-block-and-swagger-placeholders.md#f293--verified--a-quota-event-left-open-mid-run-fails-each-remaining-customer-instead-of-stopping-the-account)\
**S:** Yes. Stop the account cleanly at the first refusal and record the remaining customers as not attempted. Keep the rule that no sale happens while an event is open. Implement it as a separate reviewed change, checked against the golden master.\
**A:** Close it, keeping the DEC-077 exception (2026-12-14, DEC-085). *(Background: by default, since the December 3 safety fixes, an unconfirmed sale stops the operator at once as `needs_review` with the event kept open ([F481](../activities/2026-12-03-unconfirmed-sale-keeps-event.md#f481--verified--the-operator-stops-with-an-open-receipt-check), DEC-054). The [2026-12-05 handoff, D9](../handoff/2026-12-05-handoff.md#d9--close-api-q16-carried-over) asks whether that closes this question. Exception since DEC-077: with `TASKBOT_QUOTA_DEFERRED_EVENTS=1`, the operator continues after a confirmation timeout if the same session is still fit for another sale, and stops after 2 holds in a row or 3 in a run. Closing this question keeps that exception.)*

#### Operator API Q17 · End-of-run Rekap reconciliation

**Q:** On 2026-12-03 the owner chose to process every customer first and then correct outcomes from Rekap Penjualan, instead of observing each customer's puzzle result (DEC-055). The owner's capture runs showed that the sales list comes from two GET endpoints on the shop's API host: `/general/v3/transactions/report`, with `startDate`, `endDate`, `search` and `sort`, and `/general/transactions/v1/summary`. The list arrives complete in one response, each row has `createdAt`, and the row count matches the summary total. The design still needs the report's other field names and the `createdAt` format. How should those reach the agents? [Rekap capture v3–v4](../activities/2026-12-04-rekap-capture-v3.md) · [Owner guide](../guides/how-to-use-taskbot.md#capture-rekap-penjualan-for-review)\
**S:** The owner reads the report response in the browser's developer tools and shares the key names only, plus the `createdAt` pattern with every digit replaced and whether it ends in `Z` or `+07:00`. The capture tool masks unknown key names, so it cannot supply them as built. Then design the reconciliation as its own reviewed plan.\
**A:** *(Settled by DEC-055 and DEC-056: reconciliation runs at the end, with guarded read-only reads in the operator's own session. The field names and time format are known, so no new sample is needed. Closed 2026-12-14.)*

#### Operator API Q18 · Technical errors overwrite customer status

**Q:** A technical error, such as a closed browser, writes "error" over the customer's status in the operator table. On 2026-12-03 the overlay loop overwrote 79 rows this way, and on 2026-12-04 three customers were marked "error" when the owner closed the browser. Agent D's design keeps the customer's status on a technical error and records a separate error label for the run. Should it be built? The owner chose to leave the 79 December 3 rows as they are. [Overlay incident](../activities/2026-12-03-overlay-error-loop.md#f460--verified--a-visible-tile-concealed-a-blocked-dashboard)\
**S:** Yes, as a separate reviewed change checked against the golden master. Leave the three December 4 rows, like the 79, until the end-of-run Rekap check (API Q17) covers them.\
**A:** Yes, as suggested (2026-12-14, "ya, setuju", DEC-086). Merged only after pilot 6, because it changes the backend. What it means for the next queue is [API Q28](#operator-api-q28--retry-on-the-same-day-after-a-technical-error).

#### Operator API Q19 · Full customer numbers in summary.json

**Q:** Each run's report `summary.json` holds full customer numbers on disk. The API masks them when it returns a summary ([F321](../activities/2026-12-02-live-run-summary.md#f321--verified--summary-routes-expose-reason-codes-and-current-masking)), but a copied report folder exposes them. Should the file itself hold masked numbers?\
**S:** First list every reader of `summary.json`. If none needs the full number, write masked numbers in a reviewed change. Until then, never share a report folder.\
**A:** Keep the choice in the masking setting (2026-12-14, DEC-085). The owner sometimes needs the full number to verify a customer. No change is needed: the file already follows the setting of its run. With **Customer-number masking** on, a new run writes masked numbers to `summary.json`; with it off, full ones. Older files stay as they were written. Do not share a report folder written with masking off.

#### Operator API Q20 · Small follow-ups after the safety fixes and the launcher

**Q:** May these be fixed as one small reviewed batch on the dummy shop? N2: a failure before the sale click stops the operator, though no sale is at risk. N3: the run summaries do not show `sale_unconfirmed`. The GUI's 180-second stop timeout is not pinned by a test. A run claimed while waiting behind the concurrency limit still logs in after a stop. The loaded-profile wait ([F515](../activities/2026-12-04-profile-name-race.md#f515--verified--login-and-export-wait-for-loaded-profile-text)) has not been checked with a minimized browser window. [Graceful stop](../activities/2026-12-05-gui-shutdown-review.md#f522--verified--the-worker-stops-between-customers)\
**S:** Yes, starting with the claimed run that logs in after a stop, because a stop should mean no new login.\
**A:** Yes (2026-12-14, DEC-085). In progress, starting with the login after Stop. Merged after pilot 6.

#### Operator API Q21 · Evidence for no sale and continuation

**Q:** Phase 2 of the Rekap reconciliation settles an unconfirmed sale as sold or not sold. Concluding "not sold" needs a rule. How long should TaskBot wait for a sale to appear in Rekap before it concludes no sale, and should Phase 3 let the operator continue after an unconfirmed sale? [Reconciliation plan](2026-12-05-plan-rekap-reconciliation.md)\
**S:** Set the waiting time from the lag measured in the shadow pilot. Approve continuation (option B, stop after 2 Unverified in a row), enabled only after automatic settlement is live.\
**A:** 2026-12-05: "Cek di stoknya kosong atau tidak. Kita test dulu senin." Use the shop's stock count as evidence of whether a sale happened, and test it in the Monday shadow pilot before setting a rule. Continuation: "Ya, lanjut", option B (DEC-060).

#### Operator API Q22 · Manual no-sale also corrects reports and batches

**Q:** `recover_quota` `no-sale` (and `dismiss_no_sale`) deletes the journal event without correcting the run's report rows or batch items, so reports can keep the old outcome after the owner decides. Should a manual no-sale also correct the report and batch of that run? [Settlement plan](2026-12-06-plan-rekap-settlement-continuation.md)\
**S:** Yes, through the same ordered settlement path as Phase 2: record the decision, correct report and batch, then remove the journal event.\
**A:** Approved by the owner on 2026-12-06, as the manual fallback when automatic reconciliation cannot settle an event (and for events from runs without settlement). The owner added the same day that the correction must also be available in the API and the GUI, with a step-by-step usage guide, so the owner only reviews, corrects and decides (DEC-063).

#### Operator API Q23 · Redact receipt transaction IDs in logs and reports?

**Q:** Today, with every switch off, TaskBot already writes the receipt page address, including its `transactionId`, to the JSON application log (`transaction.outcome`, 30-day retention). It also writes it to the CSV/JSONL report `url` column when the return home and recovery fail, or when an unconfirmed result is read after the shop moved to the receipt page. The project rule says receipt IDs never go into logs or reports. Should TaskBot redact them? Added 2026-12-06. [F580](../activities/2026-12-06-rekap-receipt-recording.md)\
**S:** Yes. Add a `transactionId=` redaction to the shared privacy sanitizer (`src/shared/privacy.py`), which covers logs, report rows and workflow events at once, test first. Decide separately whether to clean existing log files and reports; the owner reads those, agents do not.\
**A:** Approved by the owner on 2026-12-06: redact `transactionId=` in the shared privacy sanitizer. Existing log files and reports stay untouched.

#### Operator API Q24 · Is the daily allocation 100 per operator?

**Q:** The Phase 2 day check holds any day with 100 or more Rekap rows as possibly truncated. The two real days captured on 2026-12-05 each had exactly 100 rows and a summary total of 100, which fits a sold-out daily allocation of 100 at least as well as a page limit. If the allocation is 100, the rule would hold every sold-out day and settlement would never run on full days. A truncated page is already caught because the row count must agree with two separate totals. Is each operator's daily allocation 100? Added 2026-12-06. [Day check](../activities/2026-12-06-rekap-day-check.md)\
**S:** If yes, hold only days with more than 100 rows (a one-line change with its test ready), and confirm in the Monday pilot that a sold-out day's row count equals its summary total.\
**A:** Yes. The owner confirmed on 2026-12-06 that each operator's daily allocation is 100 cylinders. The day check holds only days with more than 100 rows.

#### Operator API Q25 · How long are Rekap holds and held batches kept?

**Q:** With settlement on, an unverified sale is held in `taskbot_app.rekap_hold` (full customer number, no expiry), and its batch stays open beyond `batch_retention_days`. How long should holds and held batches be kept, and may they expire on their own? Added 2026-12-06. [Effective reporting](../activities/2026-12-06-rekap-effective-reporting.md)\
**S:** Never expire a hold on its own: an unresolved hold means the quota and customer state are unknown, so it stays until settlement or an owner decision resolves it. Delete a resolved hold with its batch under the normal `batch_retention_days`, and list open holds older than 7 days in the run status so they are not forgotten.\
**A:** Approved in principle by the owner on 2026-12-06: holds never expire on their own and are deleted with their batch after settlement. The owner asked for the priority order and the reason for the 7-day threshold. The agent then proposed one day (H+1) instead of 7, because a hold means the customer's quota is unknown and the next day's run already depends on it. The owner approved H+1 the same day: open holds older than one day are listed in the run status as needing action (DEC-063).

#### Operator API Q26 · Settlement claim key, retention, lookup horizon and account scope

**Q:** Settlement records each settled shop sale as a claim (an HMAC fingerprint, never the receipt ID itself) so one shop sale can never settle two TaskBot events. Four values are still open: where the HMAC key comes from, how long claims are kept, how far back a new sale is checked against old claims, and whether claims are per operator account or per database destination (today: per destination folder). Added 2026-12-06. [Settlement engine](../activities/2026-12-06-rekap-settlement-engine.md)\
**S:** Generate one random key per machine on first use and store it protected by Windows DPAPI next to the quota journal. Scope claims to the operator's shop account. Keep claims, and check new sales against them, until the end of the WIB month after the sale's month, which covers month-end lag. Revisit after the first supervised settlement run.\
**A:** Rejected as too complex by the owner on 2026-12-06. The owner asked for a simpler rule based on how many sales are already recorded (for example the quota count). Replace the keyed claim store with a count comparison per customer and day. The owner approved the count-rule design as explained the same day (DEC-062).

#### Operator API Q27 · Browser window that is covered or minimized

**Q:** With **Headless** off, clicks can stall or time out when the TaskBot browser is minimized or fully covered by another window, even when the click did arrive (F769). Should TaskBot start Firefox with the setting that keeps a covered window working? Added 2026-12-14. [Test](../activities/2026-12-14-browser-window.md)\
**S:** Yes, after pilot 6. In the test it helped the covered window only, so minimizing stays unsupported. Until then run headless or keep the window visible.\
**A:** Yes, as suggested (2026-12-14, "ya, setuju", DEC-086). Merged only after pilot 6.

#### Operator API Q28 · Retry on the same day after a technical error

**Q:** With API Q18, a technical error no longer changes the row of a customer who already has one. If the database queue could choose that customer before the error, and they have no other result today, may the next run choose them again on the same day? Today they wait until tomorrow. They keep their place in the queue (priority, then oldest update, then number), so a customer who fails every time can keep taking a place in each limited run. Customers who were blocked or waiting stay so, and a customer whose first row comes from the error still waits until tomorrow. Added 2026-12-15.\
**S:** Yes. The shop never answered for them, and a possible sale is held separately. Waiting until tomorrow would need an extra stored time and a database migration. If the same customers keep failing, the run report shows them and a limit can be added then.\
**A:** Yes (owner, 2026-12-15, "ya diperbolehkan", DEC-087). The owner added that the skipped status of the day before stays out of the queue. That holds for rows stored as `Transaction skipped` (for example `skipped_nik_mismatch`), which the queue never chooses; max-quota and out-of-stock skips wait until next month or the next day. Nothing changes. [Details](../activities/2026-12-15-rekap-shadow-pilot-6.md#skipped-customers-and-the-queue)

#### Operator API Q29 · Close the A7 pilot with the evidence that exists

**Q:** A7 asks for one operator using the GUI on normal days, a daily comparison with the operator's reports and Rekap spot checks. The evening run of 2026-12-16 selected customers from the database through the API for both operators, pilot 6 compared all 200 confirmed sales with Rekap (F770), and the P0 run evidence now summarizes each run. Daily use is not recorded. Should A7 be closed with this evidence instead of a separate pilot? Added 2026-12-21. [A7 phase](2026-11-28-plan-operator-api.md#phases-proof-and-rollback)\
**S:** Yes, once an agent confirms that `.env.example` and the README list the bootstrap values and mark the moved ones, and you share the run evidence totals of one normal day. The same answer can close the GUI acceptance pilot.\
**A:**

#### Operator API Q30 · Python diperbarui ke 3.14.9

**Q:** Memori backend terus bertambah selama run: 831 MiB dalam sepuluh menit (median lima run berisi 200 kustomer), perkiraannya 5 MiB per kustomer. Di proses Python yang berjualan, sebagian besar pertambahannya berasal dari cacat di Python 3.14.0 sampai 3.14.6: dalam sekitar 75 detik 43 MiB dengan cacat itu, 6 MiB tanpa cacat itu (median lima pasang run berisi 16 kustomer). TaskBot memakai 3.14.2. Python 3.14.7 dan sesudahnya sudah memperbaikinya. Bolehkah TaskBot pindah ke Python 3.14.9? Ditambahkan 2026-12-25. [F852](../activities/2026-12-25-deployment-measurements.md#f852--verified--memory-grows-with-every-customer-of-a-run)\
**S:** Ya. Kode TaskBot tidak berubah. Agen menguji dulu semuanya dengan Python baru: suite penuh, golden master dan run panjang. Setelah itu Anda memasangnya saat tidak ada run aktif. Tidak mendesak selama satu run berisi sekitar 200 kustomer. Run yang jauh lebih panjang belum diukur.\
**A:**

### GUI plan questions

From the [GUI plan](2026-11-29-plan-gui.md#owner-decisions-needed) and the [2026-12-02 delivery](../activities/2026-12-02-gui-phases-1-3.md).

#### GUI Q1 · Memory acceptance gate

**Q:** The idle signed-out shell measures about 100.2 MiB total working set against the plan's 100 MiB budget, and repeated runs fall on both sides of it. Its private working set is about 27.7 MiB. The rest is mostly shared graphics-driver pages. Options: (1) gate on the app's private working set, (2) raise the total budget to 110 MiB, or (3) keep 100 MiB and optimize. [F300](../activities/2026-12-02-gui-phases-1-3.md#f300--partial--startup-and-memory-measurements)\
**S:** Agent D recommends option 1. Gate private working set at 40 MiB for the shell, 50 MiB for the dashboard, and 75 MiB for the maximum-paste and large-report peaks, which are sampled lower bounds. Report total working set, with 110, 150 and 250 MiB as triggers for investigation rather than gates. The final medians pass: private 27.73, 33.81, 34.25 and 54.64 MiB, and total 100.17, 107.56, 109.31 and 131.22 MiB.\
**S (updated 2026-12-25):** Still option 1. Measured again, the medians are: private 35.4, 46.2, 47.4 and 71.1 MiB, all within 40, 50 and 75, and total 109.9, 122.5, 124.9 and 147.8 MiB. Option 2 would pass by only 0.1 MiB, and option 3 means saving about 10 MiB. The room under option 1 is small too: 4 MiB for the dashboard and the report, and one of the ten dashboards was over 50. [F847](../activities/2026-12-25-deployment-measurements.md#f847--verified--the-signed-out-window-is-over-its-proposed-limit)\
**A:**

#### GUI Q2 · Show full customer numbers on the customer screens

**Q:** Queue preview and Daily list mask customer numbers by default. When `mask_nik` is off, a per-session **Show full NIK** switch reveals them. It turns off on Lock, a settings change, an operator, day or filter change, a refresh, and navigation. Names are always shown, as requested. Is this the intended behavior? [F298](../activities/2026-12-02-gui-phases-1-3.md#f298--verified--queue-preview-and-daily-list)\
**S:** Approve as built. Raw customer numbers stay off screen unless masking is deliberately off and the owner reveals them.\
**A:**

#### GUI Q3 · Start the next GUI phase

**Q:** Queueing and cancelling runs from the GUI requires the plan's worker heartbeat: a new authenticated `GET /v1/worker/health` route and a heartbeat in the worker that keeps running while a child process sells. Approve the next phase: the heartbeat, **Queue live run** with confirmation, and queued-only cancellation, proven on the dummy shop only? A live sale from the GUI would still need separate pilot approval. [GUI API changes](2026-11-29-plan-gui.md#api-changes-needing-owner-approval)\
**S:** Approve it for the dummy shop. Keep queueing runs through Swagger until it passes.\
**A:** *(Answered by DEC-052 on 2026-12-04: the owner approved GUI run queueing that can make real sales, for one or all operators, and queued cancellation, each after review and a deliberate confirmation. The worker heartbeat route was not built; the GUI starts and stops the backend itself. [GUI launcher](../activities/2026-12-04-gui-runs-backend.md))*

#### GUI Q4 · Signed distribution

**Q:** The GUI ships as an unsigned portable ZIP whose `manifest.json` records the source commit and the executable's SHA-256. A signed installer or MSIX needs a code-signing certificate, which is an external cost. Should the project buy one, or keep the unsigned ZIP for owner-only use? [F299](../activities/2026-12-02-gui-phases-1-3.md#f299--verified--unsigned-portable-smoke)\
**S:** Keep the unsigned ZIP while only the owner uses it, and check the SHA-256 before each update. Revisit if another person installs it or SmartScreen blocks it.\
**A:**

#### GUI Q5 · Today's totals on the Dashboard

**Q:** The Dashboard card "API runs ended today" counts runs whose `ended_at` falls on today's WIB date, including failed and cancelled runs. It reads a bounded scan of the latest 100 runs and shows **Partial** when that scan cannot prove completeness. Approve this definition? [GUI plan](2026-11-29-plan-gui.md#screens-and-design-system)\
**S:** Approve it for now. If exact totals or CLI runs are needed, approve a server-side summary route later.\
**A:**

#### GUI Q6 · When should the GUI usability plan start?

**Q:** The [GUI usability plan](2026-12-13-plan-gui-usability.md) explains why a customer number cannot be revealed, adds a calendar to Customer Search and improves the live run review. When may it start? Added 2026-12-14.\
**S:** After Rekap pilot 6, beginning with the number that stays hidden after Reveal.\
**A:** The owner asked on 2026-12-14 to implement the GUI plans that were not built yet and to improve what can be improved, before pilot 6 (DEC-084). Sections 1 and 2 of the plan are built. [Activity note](../activities/2026-12-14-gui-usability.md)

#### GUI Q7 · Should the GUI use the mascot palette?

**Q:** The [mascot palette plan](2026-12-17-plan-gui-mascot-palette.md) checks orange `#F4B776`, cream `#FBF6EC`, dark brown `#3B2E29` and slate `#96A7BB` for the GUI. The raw colours fail contrast as action colours (white on orange 1.77:1, slate on cream 2.28:1), and in dark mode the orange is very close to the warning amber (OKLab distance 0.037, below the plan's 0.05 working threshold). Which direction, and decisions K2 to K5 in that plan? Added 2026-12-17.\
**S:** Option A: cream and dark brown as warm surfaces and text, slate darkened to `#4B5F77` (light) and kept as `#96A7BB` (dark) as the only action colour, and orange only around the mascot, never on buttons, status or charts. The pairs tested in section 6 of the plan pass WCAG AA; three pairs that fail (a field edge on the pane and faint text on selected rows in both themes) are avoided by explicit rules there, and any new pair needs its own check. Approve the mascot first if it should appear in the GUI.\
**A:** Partly answered on 2026-12-17: the owner approved the v3 mascot without stars (K5) with "lalu implementasikan maskot v3 tanpa bintang ke GUI". It now shows as the window icon and the header mark, and the theme colours are unchanged. [Activity note](../activities/2026-12-17-gui-mascot-v3.md). The direction (K1) and K2 to K4 are still open.
Update 2026-12-22: the plan now also lists tokens for button fills, hover, table stripes and popup edges, and they belong to K1. Fixing the contrast and button defects of today's colours (T0) and moving all colours into one file (T1) wait for no answer. [Added tokens](2026-12-17-plan-gui-mascot-palette.md#51-token-yang-ditambahkan-audit-22-desember)

#### GUI Q8 · Arti persetujuan heartbeat

**Q:** Parity Q10 butir (f) berbunyi "keep the worker heartbeat". Apakah artinya heartbeat boleh dibangun, atau tetap ditunda sampai disetujui terpisah? Dashboard sekarang hanya menunjukkan apakah supervisor hidup, bukan apa yang sedang dikerjakannya. Ditambahkan 2026-12-22. [Rancangan](2026-11-29-plan-gui.md#api-changes-needing-owner-approval)\
**S:** Boleh dibangun dalam bentuk kecil: "aktivitas terakhir" beserta waktunya pada status worker yang sudah ada, tanpa rute baru. Jangan pernah menyebutnya "sehat". Tidak mendesak.\
**A:**

#### GUI Q9 · Tutup versi web

**Q:** Rencana GUI masih menyimpan versi web sebagai pilihan. Bolehkah pilihan itu ditutup? Ditambahkan 2026-12-22. [Audit](../activities/2026-12-22-plan-audit.md#butir-gui-lain)\
**S:** Ya, tutup sampai Anda perlu membuka TaskBot dari perangkat kedua. GUI desktop sudah mencakup semuanya, dan versi web memerlukan hosting, CORS dan pengujian browser sendiri.\
**A:**

#### GUI Q10 · Sampai kapan mode privasi mati

**Q:** Owner meminta satu setelan di GUI yang berlaku untuk semua nomor kustomer, seperti `MASK` di `.env.example` tetapi untuk GUI, "agar bisa set secara global tanpa perlu satu persatu setting tiap halaman". Berapa lama nomor boleh terlihat setelah mode privasi dimatikan? Ditanyakan oleh koordinator, yang meneruskan jawabannya tanpa kata-kata pertanyaannya. Ditambahkan 2026-12-24.\
**A:** "Selama sesi aktif. Kembali tersamar saat Lock, jendela disembunyikan, atau aplikasi ditutup." (2026-12-24, DEC-108). [Cara memakainya](../guides/gui-user-guide.md#show-customer-numbers-on-every-page)

#### GUI Q11 · Nomor kustomer di Recovery

**Q:** Apakah nomor di halaman Recovery ikut mode privasi? Kata-kata pertanyaannya juga tidak diteruskan. Ditambahkan 2026-12-24.\
**A:** "Ikut mode global bila API mengizinkan. Jika masking backend aktif, tetap butuh reveal manual per kejadian." (2026-12-24, DEC-108). Dengan masking API menyala, **Show number** tetap berlaku sepuluh detik per kejadian seperti sebelumnya.

#### GUI Q12 · Batas waktu start pertama

**Q:** Batas usulan adalah 1 detik sampai jendela GUI siap. Berkas GUI yang baru, misalnya setelah pembaruan, memerlukan 1,5 detik pada start pertamanya. Setiap start berikutnya 0,3 sampai 0,5 detik. Sekitar 1 detik dari itu dipakai Windows sebelum kode TaskBot berjalan. Bolehkah start pertama berkas baru sampai 2 detik? Ditambahkan 2026-12-25. [F848](../activities/2026-12-25-deployment-measurements.md#f848--verified--the-first-start-of-a-new-gui-file-takes-longer-than-1-s)\
**S:** Ya. Itu hanya terjadi sekali per pembaruan, dan batas 1 detik tetap berlaku untuk start biasa. Tidak mendesak.\
**A:**

#### GUI Q13 · GUI dengan Narrator

**Q:** Dengan Narrator, ke-13 halaman bisa dibuka dan dilalui dengan keyboard, tetapi hasil sebuah tindakan tidak diucapkan, beberapa tombol tidak punya nama yang jelas, dan tabel dibaca kata per kata. Apakah ini diperbaiki sekarang? Ditambahkan 2026-12-25. [F849 sampai F851](../activities/2026-12-25-deployment-measurements.md#windows-narrator)\
**S:** Kerjakan dua bagian yang kecil: [hasil yang diucapkan](../../.scratch/deployment-measurements/issues/03-narrator-results-not-spoken.md) serta [nama dan pilihan](../../.scratch/deployment-measurements/issues/04-narrator-names-and-state.md). Nama yang jelas juga membantu tes otomatis. [Tabel](../../.scratch/deployment-measurements/issues/05-narrator-tables.md) ditunda sampai ada yang memakai TaskBot dengan pembaca layar.\
**A:**

### Packaged backend plan questions

From the [packaged backend plan](2026-12-05-plan-packaged-backend.md#owner-decisions-needed), added on 2026-12-05. Agent D wrote the advice.

#### Packaging Q1 · Which packaging path?

**Q:** How should the backend be installed without a checkout? Options: (1) a signed installer with a private CPython and a pinned Firefox, (2) PyInstaller one-dir, (3) Nuitka standalone, or (4) stay on the checkout launcher for now. [Options compared](2026-12-05-plan-packaged-backend.md#options-compared)\
**S:** Option 1, as Agent D recommends. Evaluate PyInstaller one-dir only if a frozen executable is required. Start with phase P1, an offline boot on a clean Windows VM.\
**A:** For a pilot, answered on 2026-12-25 (DEC-110, reported by the coordinator): "Ya, lanjutkan paket uji lokal tanpa membeli sertifikat atau membagikan installer." So: a private CPython and a pinned Firefox, unsigned and only on this PC. [The pilot is built](../activities/2026-12-25-packaged-backend-pilot.md). Whether it becomes a release is open.

#### Packaging Q2 · Target architecture and size budget

**Q:** Which Windows architecture should the package support, and how large may the offline download be? Firefox alone measured 298.1 MiB of files. [Backend contents](2026-12-05-plan-packaged-backend.md#what-the-backend-contains)\
**S:** The owner's PC architecture only. Set the budget after P1 measures the real download and installed size.\
**A:** Architecture answered on 2026-12-25 (DEC-110): this PC's, 64-bit Windows. The size is measured before a limit is set.\
**S (updated 2026-12-25):** Measured: the ZIP is 241 MiB, and each installed version takes 643 MiB, of which Firefox is 302. I suggest limits of 300 MiB for the download and 750 MiB for each installed version. **The limit is still open.** Nothing waits for it.

#### Packaging Q3 · Code-signing certificate

**Q:** A signed, timestamped installer needs a code-signing certificate, which is an external cost. GUI Q4 left this open for the GUI. Buy one for the packaged backend? [GUI Q4](#gui-q4--signed-distribution)\
**S:** Decide together with GUI Q4. One certificate signs both the GUI and the backend package.\
**A:** Not now (2026-12-25, DEC-110): no certificate is bought for the pilot. For a release the question stays open, together with GUI Q4.

#### Packaging Q4 · Update policy

**Q:** How should updates be installed? Options: (1) manual, owner-run updates that wait while any run is active, keeping the previous package for rollback, or (2) an automatic update channel later. [Safety](2026-12-05-plan-packaged-backend.md#safety)\
**S:** Option 1. Approve any automatic channel separately after rollback has been rehearsed.\
**A:** Option 1 (2026-12-25, DEC-110): updates by hand, with a way back. [Rehearsed](../activities/2026-12-25-packaged-backend-pilot.md#the-rehearsal). An automatic channel is not approved.

#### Packaging Q5 · Show the backend revision in health and the GUI

**Q:** `/v1/health` returns only the status and a database probe. May it also return the version and full commit, with the GUI showing them and turning off live controls when the package identity does not match? This is an API change. [Safety](2026-12-05-plan-packaged-backend.md#safety)\
**S:** Yes. It is useful even before packaging, because today a merge into the project folder silently changes what the next start runs.\
**A:** Postponed (2026-12-25, DEC-110, reported by the coordinator): "tunda perubahan api dan gui ini, masukan ke dalam plans dulu untuk penerapannya nanti". Nothing in the API or the GUI changed. [The design for later](2026-12-05-plan-packaged-backend.md#later-show-the-revision-packaging-q5)

### Test migration plan questions

From the [Playwright test migration plan](2026-11-29-plan-playwright-test-migration.md#owner-questions).

#### Test migration Q1 · Approve this scope under Structure Q13?

**Q:** Approve this scope under Structure Q13?\
**S:** Recommend approval for the listed repairs, targeted fixture changes, harness and conditional synthetic tests. Require case and assertion mapping before retirement.\
**A:** Approved by the owner on 2026-11-29. Implementation starts only on the owner's call.

**Q:** How should the temporary pytest exception apply until implementation starts? `AGENTS.md` says that the exception “expires on approval of the test plan.” The owner approved the plan and chose to start the work later. If Phase QR proceeds in that interval, may it add the required recovery contract tests? [Agent rules](../../AGENTS.md) · [Structure Q13](#project-structure-plan-questions) · [Phase QR proposal](2026-11-23-plan-modernization.md#4-phases-and-acceptance-gates)\
**S:** Ask the owner to clarify which gate applies during the interval.\
**A:** The owner started T0–T3 on 2026-12-01. The approved scope applies from that date, closing the interim-rule follow-up.

#### Test migration Q2 · Approve pytest-html as one new dev dependency?

**Q:** Approve pytest-html as one new dev dependency?\
**S:** Recommend yes for one locally browsable report. Retain JUnit XML for comparison and allow a short report-artifact pilot before standardizing it.\
**A:** Approved by the owner on 2026-11-29, including `pytest-html` as a new dev dependency. Implementation starts only on the owner's call.

#### Test migration Q3 · Add the AST import check?

**Q:** Add the AST import check?\
**S:** Recommend one plain pytest check after the exact allowed-imports table and exceptions are agreed. Keep the current Ruff and mypy decision.\
**A:** The owner deferred the AST import check this round on 2026-12-01.

#### Test migration Q4 · When should the repo harness become the gate?

**Q:** When should the repo harness become the gate?\
**S:** Recommend keeping the external golden master through the pilot and full side-by-side parity, then accepting the repo harness in a separate owner decision.\
**A:** Answered on 2026-12-25 (DEC-109, reported by the coordinator): "Golden master eksternal tetap wajib sampai paritas lengkap, replay independen, dan persetujuan baru." The repo harness is not the gate. [What it still lacks](../activities/2026-12-25-test-gate-evidence.md#what-the-repo-harness-still-lacks)

#### Test migration Q5 · How should Swagger assets be supplied offline?

**Q:** How should Swagger assets be supplied offline?\
**S:** Recommend a versioned local fixture for the existing pinned assets, after the owner decides whether to store them in the repo or provision them with the test environment.\
**A:** The owner kept the CDN for the Swagger test on 2026-12-01. Answered on 2026-12-25 (DEC-109, reported by the coordinator): locked files in the test environment. They stay outside the repository, and the page that TaskBot serves still uses the CDN. Done. [How it works](../activities/2026-12-25-test-gate-evidence.md#swagger-without-a-network)

#### Test migration Q6 · What evidence closes the harness gate decision in Q4?

**Q:** The confirmed-sale and NIB-close pilot matched the external harness in three fresh pairs per scenario. What additional evidence should allow the repo harness to replace the external golden master? [T4a pilot](../activities/2026-12-01-test-migration-t4a.md)\
**S:** Keep the external golden master blocking. Require T4b matrix parity, independent receipt and journal replay evidence, and owner approval of the full case mapping and comparison rules before changing the gate. Review the November fixture clock applied to database quota processing and the comparison of receipt business identity across independently generated UUIDs.\
**A:** Answered on 2026-12-25 together with Q4 (DEC-109): full parity, independent replay and a new approval, all three. The independent replay exists for the recovery cases. Full parity does not. [Claims and gaps](../activities/2026-12-25-test-gate-evidence.md#what-the-independent-checker-proves)

#### Test migration Q7 · May CI run the harness and retain its artifacts?

**Q:** Should the synthetic harness stay local, or may a dedicated CI job provision the test seed, browser and network isolation and retain its artifacts? [T4a isolation and replay](../activities/2026-12-01-test-migration-t4a.md#isolation)\
**S:** Keep T4a opt-in on the isolated Windows test host. For future CI, require equivalent isolation and agree on failure artifact access and retention first.\
**A:** Answered on 2026-12-25 (DEC-109, reported by the coordinator): "Harness lokal saja, tanpa artefak CI." Nothing changes in CI.

#### Test migration Q8 · Retire the 7 superseded fake-browser cases?

**Q:** T2 added real-page cases and kept every existing case. It proposes retiring 7 fake-browser cases whose assertions the new cases fully cover, and marks 21 others **Keep** because they check something the page cases do not (for example the 6000 ms default wait, DOM-state privacy and scoped close buttons). Should the 7 be retired? [Proposed retirements](../activities/2026-12-01-test-migration-t2.md#proposed-retirements)\
**S:** Review the 7 mappings (old ID → new ID and assertion). Retire only those whose every assertion is covered; keep the 21. Agent C's review corrected the list so no mapping claims coverage it lacks.\
**A:** Answered on 2026-12-25 (DEC-109, reported by the coordinator): "Pertahankan semua tes". None is retired. The T2 note has 12 such cases, not 7. [Mapping](../activities/2026-12-25-test-gate-evidence.md#superseded-tests-all-kept)

#### Test migration Q9 · Accept the fixed November clock, or re-baseline the golden master?

**Q:** The external golden master's seed is dated November. From December, an unpatched replay triggers the monthly quota reset (quota 0 instead of 3), so the gate passes only through the tracked replay adapter, which fixes the quota clock at the fixture date. That patch can change the verdict and removes real month-boundary behavior from the replay; T4b added a separate month-boundary case for it. Is the fixed-clock replay acceptable as the gate? [Clock patch](../activities/2026-12-01-test-migration-t4a.md) · [Month boundary case](../activities/2026-12-01-test-migration-t4b.md)\
**S:** Accept the fixed-clock replay as the gate for now, since the adapter is tracked and documented. Treat re-baselining the golden master to a new date as a separate, owner-approved task.\
**A:** Answered on 2026-12-25 (DEC-109, reported by the coordinator): keep the fixed November clock and the tests of the month boundary. The golden master is not re-baselined.

#### Test migration Q10 · Accept PARTIAL evidence for journal order?

**Q:** The crash-recovery comparison checks journal order against distinct PostgreSQL insertion transactions, but the external harness has no verifier for two journal rows, so that one comparison is labelled PARTIAL rather than VERIFIED. Is that acceptable? [T4b evidence](../activities/2026-12-01-test-migration-t4b.md)\
**S:** Accept PARTIAL for now; the repo harness checks journal order and recovery mutations made it fail. Revisit together with Q4 and Q6.\
**A:** Answered on 2026-12-25 (DEC-109, reported by the coordinator): it stays PARTIAL until it is proven independently. Status the same day: an independent checker proves the order from raw files on both sides. The archive still has no two-row case of its own. [Evidence](../activities/2026-12-25-test-gate-evidence.md#what-the-independent-checker-proves)

#### Test migration Q11 · What to do about the load-sensitive 100 ms modal test?

**Q:** During T5 the existing cannot-transact modal case `chromium-False` returned `unknown` under its 100 ms deadline while browser harnesses ran in parallel. The serial rerun passed all 1,583 cases. Should the test change? [T5 evidence](../activities/2026-12-01-test-migration-t5.md)\
**S:** Run the default suite without concurrent harness load (the documented procedure). If it recurs, widen that test's deadline in a separate, reviewed change with the old and new assertion recorded.\
**A:** Answered on 2026-12-25 (DEC-109, reported by the coordinator): "tes 100 ms dijalankan tanpa beban paralel". The test and its deadline stay. [Rule](../activities/2026-12-25-test-gate-evidence.md#the-100-ms-test)

#### Test migration Q12 · Leftover test databases

**Q:** The test cluster holds 23 `taskbot_quota_test_db3_*` databases of unverified ownership besides the five known disposable ones. The safety-fix verification left them alone. May an agent drop them? Added 2026-12-05. [F492](../activities/2026-12-03-unconfirmed-sale-keeps-event.md#f492--verified--combined-verification-on-f0da2a8)\
**S:** Yes. In a coordinated cluster turn, an agent lists them with their sizes and creation times, the owner confirms, and the agent drops them and records the before and after inventories. The cluster holds only synthetic data.\
**A:**

#### Test migration Q13 · Fix the timing of the `duplicate_mask` shadow test?

**Q:** The Rekap shadow test case `duplicate_mask-completed-match` fails in about 4 of 5 runs. The test stamps its decoy sale at test start, and the browser launch plus login (4–6 s) can push the decoy outside the attempt window. The defect is in the test only: production matching and the dummy shop are correct, and it cannot give a wrong verdict in the Monday pilot. The fix changes this existing case: the decoy gets the sale's own timestamp, the two existing assertions stay, and one stricter assertion is added (`rekap_rows`, `matched`, `unexplained` equal 3, 1, 1). A new browser-free unit test pins the counting rule. May the existing case change? Added 2026-12-05. [F571](../activities/2026-12-06-rekap-shadow-flake.md#f571--verified--the-decoys-timestamp-races-the-browser-launch) · [Proposed fix and mapping](../activities/2026-12-06-rekap-shadow-flake.md#proposed-fix-for-w1-who-owns-the-test-file)\
**S:** Yes. No assertion is removed or loosened. Without the fix, the case keeps failing at random, and a late decoy quietly switches off the guard it is meant to test (F572).\
**A:** Approved by the owner on 2026-12-06. Applied with one correction: the wrapper returns the recorded sale, because W1's dummy shop reads its transaction ID.

#### Test migration Q14 · Label the `rekap_hold` skip reason in the GUI?

**Q:** With settlement on, a batch item can be skipped with the new reason `rekap_hold`. The GUI shows it as "Unknown" because adding it to the GUI's skip-reason list changes the expected sample rows of the existing GUI test `phase_two_batch_status_state_reason_and_offset_filters` (its fixture derives rows from that list). May that existing test's expectations change to include the new reason? Added 2026-12-06. [Effective reporting](../activities/2026-12-06-rekap-effective-reporting.md)\
**S:** Yes. The change only adds the new reason to the expected rows; no existing check is removed or loosened. The exact before and after mapping will be recorded when the label is added.\
**A:** Approved by the owner on 2026-12-06. The owner then chose that the label text is selectable: the GUI offers all four suggestions (Held for Rekap check; On hold: unverified sale; Awaiting Rekap verification; Ditahan: menunggu cek Rekap) and also accepts the owner's own text (DEC-063).

#### Test migration Q15 · Skip the ports Firefox blocks in the test shop?

**Q:** Windows on this computer can give the dummy shop a port that Firefox refuses, and then a browser test fails at login. May the test tools skip those ports, including the server setup in `test_rekap_capture.py`? Added 2026-12-14. [F765](../activities/2026-12-14-rekap-connect.md#f765--verified--the-test-shop-can-get-a-port-that-firefox-blocks)\
**S:** Yes. No assertion changes. The timing failures of F755 need their own investigation.\
**A:** Yes (2026-12-14, D2). Done the same day.

### Lifecycle plan questions

From the [lifecycle plan](2026-12-12-plan-lifecycle.md) of 2026-12-12.

#### Lifecycle Q1 · Start with run ownership and the launcher?

**Q:** May work start on protecting an active run from a second supervisor (F743) and on making the launcher stop every process it started (F744)? Added 2026-12-14. [Audit](../activities/2026-12-12-audit-lifecycle.md)\
**S:** Yes, as one release, merged after Rekap pilot 6. Until then, run only one backend at a time.\
**A:** Yes (2026-12-14, D1, DEC-085). Merged after Rekap pilot 6.

#### Lifecycle Q2 · Keep 170 seconds for the customer when no GUI can confirm a force stop?

**Q:** A stop from the console, or after the GUI that started the backend has closed, now ends within 180 seconds in total, as the plan's decision table asks: 170 seconds for the customer being sold to, then 10 for the force and its check. With the GUI open nothing changes; you still decide when to force. In 229 live run logs, a stop at a random moment while an operator sells finds a customer who needs more than 170 more seconds 0.74% of the time per selling operator, against 0.55% for 180 and 0.19% for 240. A forced run moves to **Needs review**. Keep 170? Added 2026-12-21. [W15 note](../activities/2026-12-21-lifecycle-gui-shutdown.md#stop-limit-from-the-live-logs)\
**S:** Yes. A forced stop is rare, loses no record and is checked in **Needs review** and **Rekap Penjualan**. Raise the total limit only if forced stops appear after normal stops; the GUI's three-minute wait would then change with it.\
**A:**

### CLI, API and GUI parity questions

From the [parity plan](2026-12-06-plan-cli-api-gui-parity.md), 2026-12-05. The owner asked for every CLI feature in the API and every API feature in the GUI.

#### Parity Q1 · DB2 customer-selection preview stays CLI-only

**Q:** Keep the DB2 preview (including its comparison and outside modes)
CLI-only under Database Q13?

**S:** Yes. It shows real customers. The API's queue preview already gives
the approved, masked view.

**A:** The owner decided on 2026-12-06 that the DB2 preview must be available in the API and GUI.

#### Parity Q2 · Session export stays CLI-only

**Q:** Keep `user_sessions.py` session export CLI-only?

**S:** Yes. Cookies and browser storage are credentials and stay out of any
API.

**A:** The owner decided on 2026-12-06 that session export must be available in the API and GUI.

#### Parity Q3 · Rekap capture from the GUI or API

**Q:** Should the GUI or API be able to start a Rekap capture (G16)?

**S:** No for now. Keep the owner-run CLI (DEC-051/059). If wanted later, only
a local GUI button that is an explicit owner action with the same read-only
guards, no HTTP route, no retry and no unattended run.

**A:** The owner decided on 2026-12-06 that a Rekap capture must be startable from the API and GUI.

#### Parity Q4 · Terminal client for the API

**Q:** Add a first-party terminal command (`python -m scripts.taskbot_api`)
that covers every existing API operation (G01)?

**S:** Yes. It uses only existing routes, keeps the token and customer
numbers out of command arguments, and leaves `main.py` unchanged.

**A:** *(Built on 2026-12-06 under the owner's request that every CLI feature be usable from the API. No separate answer was recorded. Confirm it or ask for its removal. [Guide](../guides/taskbot-api-cli.md))*

#### Parity Q5 · Standalone run history in the API and GUI

**Q:** Should runs started with `main.py` (not through the API) appear in the
API and GUI (G02)?

**S:** Not yet. Keep them local. If wanted, a read-only index of one
configured folder with masked summaries and a retention rule, as a separate
approval.

**A:** The owner decided on 2026-12-06 that standalone `main.py` run history must appear in the API and GUI.

#### Parity Q6 · API docs and settings-history limit in the GUI

**Q:** May the GUI open the backend's API docs and schema (when docs are
enabled) and let the owner choose how much settings history to load (G03,
G04)?

**S:** Yes. Both use existing endpoints and no new data.

**A:** *(Built on 2026-12-06 under the owner's request that every API feature be usable from the GUI. No separate answer was recorded. Confirm it or ask for its removal. [Activity note](../activities/2026-12-06-parity-p2-docs.md))*

#### Parity Q7 · Database queue switch in the GUI

**Q:** May the GUI turn the database queue on and off (G04)? Turning it off
cancels queued database runs (Operator API Q13).

**S:** Only after DB6 is approved. Then as a separate card with two
confirmations that lists the runs it will cancel.

**A:** Approved by the owner on 2026-12-06 (DB6 was approved on 2026-11-30).

#### Parity Q8 · Rekap shadow control and bounds

**Q:** Should the API or GUI show or choose the Rekap shadow switch and its
seven read bounds (G05–G06)?

**S:** After the Monday pilot and W3: first show what each run actually used
(read-only). Later, if wanted, a per-run on/off choice. Keep the bounds
deployment-owned. Never let this field enable Phase 2 or 3.

**A:** Approved by the owner on 2026-12-06.

#### Parity Q9 · Recovery actions in the API and GUI

**Q:** Approve API and GUI actions for drain, confirmed sale and no sale
(G09–G11), run by the worker under the journal lease, with the contract in P5?

**S:** Yes, after W2 is accepted. Settle one event at a time with a review
and a second confirmation; keep an undated or uncertain event open. Keep the
CLI unchanged.

**A:** Approved by the owner on 2026-12-06.

#### Parity Q10 · Diagnostics, logging and backend lifecycle

**Q:** Which logging, browser diagnostics and process controls belong in the
API or GUI (G07, G08, G15)?

**S:** Show logging levels read-only if useful. Keep interaction debug and
pause, log storage, server bind, bootstrap secrets and process start/stop
local. A worker heartbeat needs its own approval.

**A:** Approved by the owner on 2026-12-06 after the agent explained items a–f: (a) show logging levels read-only in the API and GUI; (b) keep interaction debug and pause local; (c) keep log storage local; (d) keep server bind, port and bootstrap secrets local; (e) keep starting and stopping the backend from the GUI's Backend panel on the same PC; (f) keep the worker heartbeat (DEC-063).

#### Parity Q11 · Database initialization and report re-sync

**Q:** Approve `POST /v1/database/init` and
`POST /v1/runs/{run_id}/sync-report` (G12–G13) as in P6?

**S:** Yes, limited to creating missing approved tables in the existing
database and re-syncing a managed run's own report. Keep database creation,
file uploads and table overrides CLI-only.

**A:** Approved by the owner on 2026-12-06.

#### Parity Q12 · Guided setup

**Q:** Should the GUI have a guided first-run setup (G14)?

**S:** Yes, as a checklist over the existing screens. Keep the `.env` import
CLI-only. An atomic import endpoint needs separate approval.

**A:** Approved by the owner on 2026-12-06: the `.env` import stays a CLI command; the GUI keeps the setup checklist (DEC-065).

#### Parity Q13 · Local developer tools

**Q:** Keep test harnesses, `compare_junit`, `export_openapi`, native shell
actions and bootstrap key generation as local tools only?

**S:** Yes. They have no operator use and some handle secrets.

**A:** Approved by the owner on 2026-12-06.

Added on 2026-12-06 from Agent D's design of Parity Q1, Q2, Q3 and Q5 (DEC-061). [Parity plan section 4](2026-12-06-plan-cli-api-gui-parity.md#4-owner-questions)

#### Parity Q14 · Owner passphrase for actions that sign in to the shop

**Q:** Session export (P10) and a Rekap capture start (P11) sign in to the
shop and sign out any other session on that account. The API has one bearer
token that does not identify a person ([F604](../activities/2026-12-06-parity-q1-q5-design.md)), so any local program that holds
it could start them. May TaskBot add an owner passphrase (step I2)? You set
it once with a local command; `.env` keeps only a scrypt verifier; the GUI
asks for it every time and never remembers it; each request also needs a
single-use, two-minute confirmation that you type (for example
`capture operator_01 2026-12-06`); five wrong tries lock these actions for
15 minutes; every try is recorded without the passphrase.

**S:** Yes. It is the only factor an agent or script on this machine cannot
read from disk. Without a verifier both actions stay off.

**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Parity Q15 · Full customer numbers in the DB2 preview

**Q:** The DB2 preview in the API and GUI (P9) shows the same rows as the
CLI. Should full numbers follow the `mask_nik` setting, as the existing Queue
Preview, Daily List and Customer Search do, or should the preview always
mask and offer a per-row reveal behind the owner passphrase?

**S:** Follow `mask_nik`, with masking on by default and the GUI masking on
screen until you reveal. Comparisons return counts only in both cases. A
second reveal path would show more than the approved screens.

**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Parity Q16 · Where the daily comparison keeps its opening list

**Q:** The CLI's "compare today" keeps the opening queue in the terminal's
memory until the closing capture. Over HTTP the API must keep it between two
requests. May the API keep it in its own memory only (keyed fingerprints,
positions and reasons; no file or database), one per operator, expiring at
the end of the WIB day or after 12 hours, and lost if the API restarts?

**S:** Yes. It matches the CLI, where closing the terminal ends the
comparison, and stores no customer list.

**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Parity Q17 · Session export folder, retention and download

**Q:** Where do API session exports go, how long are they kept, and may the
API return the files?

**S:** `%LOCALAPPDATA%\TaskBot\session-exports`, only the latest export per
operator, deleted after 24 hours or when you press "Delete now". The API
returns the folder name, file names and counts only, never the files or
their contents; the GUI opens the folder on this machine. The CLI keeps its
own folder and behavior.

**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Parity Q18 · Rekap capture from the GUI: search, day range and output

**Q:** For a capture started from the GUI (P11): may the first version leave
out the CLI's hidden customer search, allow days from 31 days ago to today,
and return only the counts and stop reason while `capture.json` stays in the
local folder for you to review?

**S:** Yes. The search would need the API to hold a customer number between
the request and the worker; add it later only with its own approval. You
review the file before sharing, as DEC-051 requires.

**A:** The owner asked why the search is left out. After the explanation (a customer number typed in the GUI would travel through the API and the job queue, which are stored), the owner chose on 2026-12-06 to include the search in the first version under these rules: the number is typed in the GUI and sent once, is kept only in the worker process's memory and never in the job table, a log or a file, the result shows counts and masked numbers only, and the owner passphrase of Parity Q14 is required (DEC-065).

#### Parity Q19 · Shop-login actions and manual selling

**Q:** A session export or capture signs out a manual selling session on
the same account (DEC-056). TaskBot can refuse while TaskBot runs that
operator, but it cannot see your manual selling. Is a warning in the review
enough?

**S:** Yes, the review states it and you confirm with the typed text.

**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Parity Q20 · Standalone run history window and labels

**Q:** For runs started with `main.py` (P12): show the last 7 days by
default and at most 92 days, from the repository's `reports/` folder only,
with counts and statuses only; label as "started outside the API" every
folder not linked to an API run; and never delete report folders?

**S:** Yes. Report folders stay your files (Structure Q6, Operator API Q19);
the window only limits what the API reads.

**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Parity Q21 · Terminal client commands for the new features

**Q:** Should the terminal API client (P1) also get commands for the new
features?

**S:** Yes for the read-only DB2 preview and standalone history. No for
session export and capture: their CLI originals remain, and the passphrase
belongs to the GUI flow.

**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Parity Q22 · Order of the remaining parity packages

**Q:** P4 (Rekap shadow policy view), P6 (database init and report re-sync), I2 (owner passphrase), P10 (session export) and P11 (Rekap capture with search) are approved and not built. The built DB2 preview, standalone run history and logging view are off by default, and their use is not recorded. In which order should the rest be built, and which switches do you use today? Added 2026-12-21. [Recap](../activities/2026-12-21-plan-handoff-recap.md#3-effectiveness-and-efficiency-of-completed-plans)\
**S:** Keep the default order: P6 first, because it replaces two CLI-only maintenance steps, then P4, then I2 with P10 and P11 together, since both need the passphrase. Work follows this order without waiting for an answer, and an answer only changes the order. Update 2026-12-22: P6, P10 and P11 all need the shared job table I1 first, which is part of the approved plan but not built, so the order is I1, P6, P4 at any time, I2, P10, P11. Tell us which of `TASKBOT_API_DB2_PREVIEW`, `TASKBOT_API_STANDALONE_RUNS` and `TASKBOT_API_DIAGNOSTICS` you turned on, so features you use come first.\
**Note 2026-12-24:** All five packages are built, P4 as its read-only stage A, so the order needs no answer any more. Only the part about the three switches is open, and no work waits for it.\
**A:**

#### Parity Q23 · Nomor kustomer di profil browser saat penjualan

**Q:** Saat run penjualan, Firefox menyimpan nomor kustomer yang diketik TaskBot di profil sementaranya. Profil itu terhapus saat browser ditutup, tetapi bisa tertinggal di folder sementara Windows bila TaskBot atau PC mati mendadak. Capture Rekap sudah tidak menyimpannya. Bolehkah browser penjualan memakai pengaturan yang sama? Ditambahkan 2026-12-24. [F828](../activities/2026-12-24-rekap-capture.md#f828--verified--the-browser-of-a-sale-run-writes-typed-customer-numbers-into-its-profile)\
**S:** Ya, sebagai perubahan kecil tersendiri dengan golden master, lalu satu run yang Anda awasi. Yang dimatikan hanya riwayat, isian formulir, cache di disk dan teks ketikan dalam catatan sesi. Bila halaman toko menampilkan nomor di alamat atau judulnya, bagian itu masih bisa tersimpan. Tidak mendesak, dan tidak ada yang berubah sampai Anda menjawab.\
**A:**

### Manual correction and logging questions

Added on 2026-12-06 from Agent D's design for Operator API Q22 and Parity Q10a (DEC-063). [Manual correction plan section 9](2026-12-06-plan-manual-correction-and-logging.md#9-owner-questions)

#### Manual correction Q1 · May a customer with a no-sale decision be added to a new batch

**Q:** May a customer with a no-sale decision be added to a new batch? After a no-sale (manual or automatic) the Rekap hold stays and blocks that customer from every later batch, with no way to release it (F622).\
**S:** Yes, but only when the owner adds the customer to a new batch. A hold whose decision is final `not_sold` and acknowledged no longer blocks intake. An open hold or a sold hold still blocks. The old batch item is never retried automatically.\
**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Manual correction Q2 · For a run without settlement, close the batch item or retry it

**Q:** For a run without settlement, close the batch item or retry it? Today an Unverified customer's batch item goes back to `pending` and is retried after the event is cleared (F620).\
**S:** Close it as `no_sale`, the same as with settlement. The owner adds the customer to a new batch on purpose (Q1).\
**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Manual correction Q3 · Should a manual confirmed sale also correct reports and batches

**Q:** Should a manual confirmed sale also correct reports and batches? `recover_quota confirmed` and parity G10 have the same gap: the report keeps `sale_unconfirmed` and a held item is never released.\
**S:** Yes, through the same path with `decision: "sale"` and a receipt time inside the attempt window. Build it after the no-sale.\
**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Manual correction Q4 · How long after an attempt may a no-sale be recorded

**Q:** How long after an attempt may a no-sale be recorded? The shop's report can show a sale late, and the lag is not yet measured.\
**S:** Refuse until 60 minutes after the attempt finished (or started, if the finish is unknown). Revisit with the pilot's lag numbers.\
**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Manual correction Q5 · May the correction require the deferred journal format

**Q:** May the correction require the deferred journal format? P1's decision store exists only for a journal opened with deferrals, which upgrades an older journal one way, the same as starting a run with `TASKBOT_QUOTA_DEFERRED_EVENTS=1`.\
**S:** Yes. With that switch off, the correction refuses and the old CLI `no-sale` remains available, with its known gap.\
**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Manual correction Q6 · Its own switch

**Q:** Its own switch?\
**S:** Yes, `TASKBOT_REKAP_MANUAL_CORRECTION`, so the owner can use the manual fallback without turning on automatic settlement.\
**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Manual correction Q7 · Should the CLI `no-sale` use the corrected path

**Q:** Should the CLI `no-sale` use the corrected path?\
**S:** Yes, when the manual-correction switch is on. With it off, the CLI stays exactly as it is.\
**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Manual correction Q8 · How long is the correction audit kept

**Q:** How long is the correction audit kept? It holds event IDs, run IDs and fixed codes, no customer data.\
**S:** Keep it indefinitely. It is a few rows per day.\
**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Manual correction Q9 · Audit holds: show only

**Q:** Audit holds: show only? These are confirmed or definitive local outcomes that Rekap contradicted. The quota may already be delivered.\
**S:** Show them in the list for information, without an action. Reversing a delivered quota stays out of scope until the owner asks for it.\
**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

#### Logging Q1 · Which configuration does the logging view show

**Q:** Which configuration does the logging view show?\
**S:** The configuration the API process read at start, which is the same as the worker's when both are started by `taskbot_serve.py` or the GUI's Backend panel. Label it as such. Per-run applied levels can follow later.\
**A:** Approved by the owner on 2026-12-06 as suggested (DEC-064).

### Rekap pilot questions

From the [first Rekap shadow pilot](../activities/2026-12-07-rekap-shadow-pilot-1.md) of 2026-12-07.

#### Rekap pilot Q1 · Does the sale receipt page count as a confirmed sale

**Q:** After a sale the shop opens `/merchant/app/sale/struk` with a `transactionId`. On 2026-12-07 one attempt reached that page but was recorded as unconfirmed, because the **KEMBALI KE HALAMAN UTAMA** button did not appear within 10 seconds; the stock shows the sale happened ([F652](../activities/2026-12-07-rekap-shadow-pilot-1.md#f652--verified--a-sale-on-the-receipt-page-was-recorded-as-unconfirmed)). Should the receipt page also count as proof of a sale?\
**S:** Yes. Record the sale as completed when the page is on the sale receipt route with a `transactionId`, and keep the button as the other proof. Add a fake-shop test where the button is late. Until this ships, Phase 2 settlement covers such sales through Rekap.\
**A:** Yes, for reconciliation only (owner, 2026-12-08, DEC-067). The sale receipt route counts as sale evidence in the Rekap reconciliation and settlement; the live sale step keeps the return-home button as its only proof, so `sales_check_page.py` does not change.

#### Rekap pilot Q2 · Mask the customer number in screenshot file names

**Q:** Puzzle screenshots are named with the full customer number ([F655](../activities/2026-12-07-rekap-shadow-pilot-1.md#f655--verified--screenshot-file-names-contain-the-full-customer-number)). Should new screenshots use a masked number or the event ID instead?\
**S:** Yes, for new runs only: the masked number plus the time. Existing files stay as they are.\
**A:** No masking (owner, 2026-12-08, DEC-068). Screenshot names keep following `mask_nik`, as now. The owner had asked how to find a customer's screenshots when the number is masked.\
**S (revised):** File names already use the project's masked form `artifact_nik` when `mask_nik` is on. It hides only the middle 4 of the 16 digits, so the first 6 and the last 6 stay in the name. With `mask_nik` off, as now, the full number is used. Proposal: always use the masked form in screenshot names, whatever `mask_nik` says, and leave logs and reports as they are. To find a customer's screenshots, search the run's screenshot folder for the last 6 digits; the date and time in the name narrow it further. Turning `mask_nik` on instead would also mask the numbers in logs and reports.

#### Rekap pilot Q3 · Approve the Rekap matching limits

**Q:** Pilot 6 matched 200 of 200 confirmed sales with Rekap, with no ambiguous or unmatched result ([F770](../activities/2026-12-15-rekap-shadow-pilot-6.md#f770--verified--pilot-6-compared-every-sale-with-rekap)). It used the values of `TASKBOT_REKAP_SKEW` and `TASKBOT_REKAP_WINDOW_SECONDS` that the backend read at start. The run does not record them, and agents do not read `.env`; the code defaults are 5 and 300 seconds. Settlement accepts only the limits you approve. Does your `.env` set either variable, and which values do you approve? Added 2026-12-15.\
**S:** The values pilot 6 used. If `.env` sets neither variable, that is 5 seconds and 300 seconds. The pilot does not record per-sale time differences, so tighter limits would need another pilot first. After your answer a reviewed change sets `rekap_settlement.APPROVED`; settlement stays off until you also apply migration 007 and turn on the switches.\
**A:** 5 seconds and 300 seconds (owner, 2026-12-15, "ya keduanya pakai default, saya setuju 5/300 detik", DEC-088). The owner confirmed that pilot 6 ran with the default values. Whether `.env` names the variables was not stated, so pilot 6 used the defaults. [Change](../activities/2026-12-15-rekap-approve-limits.md)

#### Rekap pilot Q4 · Continue after the shop signs out

**Q:** Most stops come from this rule: after an uncertain sale the operator continues only when the same shop session is still healthy (DEC-077, DEC-078). If the shop signs the operator out, the run stops. May TaskBot log in again once and continue with the next customer? The uncertain customer stays held and is never retried. Added 2026-12-22. [Diagnosis](../activities/2026-12-22-recovery-continuation.md)\
**S:** Yes, as a separate change behind a switch that is off by default: one new login per run, only after the uncertain sale is stored as a hold, and with the existing limits of 2 holds in a row and 3 in total. The first use is a supervised run.\
**A:** Yes, as the default, without a switch (owner, 2026-12-22, "Setujui login ulang sekali sebagai default", DEC-094). The question the owner approved: "Aturan saat ini menghentikan operator jika sesi toko hilang setelah transaksi yang belum pasti. Apakah Anda menyetujui login ulang otomatis sekali per run setelah hold tersimpan, lalu lanjut ke kustomer berikutnya tanpa mengulang penjualan? Batas 2 hold beruntun atau 3 total tetap berlaku." [Change](../activities/2026-12-22-login-after-hold.md)

#### Rekap pilot Q5 · Start a new run while a hold is open

**Q:** An open hold blocks the operator's whole next run until it is settled. May the next run start while the held customers alone stay blocked? Added 2026-12-22.\
**S:** Not yet. First see in the next supervised runs whether the automatic check can match a held sale at all ([F806](../activities/2026-12-22-recovery-continuation.md) is still a hypothesis). If holds still block runs, allow at most 2 open holds per operator.\
**A:**

#### Rekap pilot Q6 · Hold limits and automatic no-sale

**Q:** Keep the stop at 2 holds in a row or 3 in total, and keep automatic no-sale off? Added 2026-12-22.\
**S:** Yes, keep both. Several uncertain sales together usually mean that the shop has a problem, and an empty search does not prove that no sale happened.\
**A:**

#### Rekap pilot Q7 · Login otomatis khusus untuk recovery

**Q:** Sebelum run yang antre dimulai, bolehkah worker login sendiri ke akun operator itu, hanya untuk membaca Rekap dan menyelesaikan hold lama? Login ini mengeluarkan sesi lain di akun yang sama. Aksi login yang diminta lewat API memakai frasa sandi owner (Parity Q14), sedangkan login ini dimulai worker sendiri. Ditambahkan 2026-12-22. [Izin login dan pembatalan](2026-12-22-plan-automatic-recovery.md#izin-login-dan-pembatalan)\
**S:** Ya, tanpa frasa sandi, karena run yang antre adalah permintaan owner untuk akun itu. Izin gugur bila run dibatalkan. Paling banyak 1 percobaan per run dan 3 per hari per operator. Mulai dengan mode amati, dan terapkan hanya setelah [gerbang pengamatan](2026-12-22-plan-automatic-recovery.md#gerbang-pengamatan-tahap-1c) terpenuhi.\
**A:** "Pertahankan recovery tanpa login otomatis dan fallback manual" (owner, 2026-12-24, DEC-105, disampaikan koordinator). Pertanyaan yang dijawab owner: "Jika ada run antre dan transaksi belum pasti, bolehkah worker login sendiri untuk membaca Rekap? Login dapat mengeluarkan sesi manual pada akun itu. Izin ini diperlukan karena worker akan login tanpa frasa sandi. Mode amati tetap meminta Anda memutuskan hasil, maksimal sekali per run dan tiga kali sehari per operator."

Akibatnya, ditetapkan koordinator dan agen, bukan kata-kata owner:

- **Ditutup:** worker tidak login sendiri untuk memeriksa penjualan lama, baik ada run antre maupun saat operator idle. Tahap 1c dan bagian tahap 3 yang memerlukan login tidak dibangun.
- **Tetap berjalan:** jalur paralel tanpa login mencatat keputusan owner dan hasil yang sudah pasti (DEC-096). Operator yang buktinya kurang tetap terkunci, GUI menyebut alasannya, dan owner memutuskan di **Recovery**.
- **Tidak terkena:** satu login ulang di dalam run yang sedang berjualan (DEC-094, Q4), ekspor sesi dan capture yang dimulai owner dengan frasa sandi (P10, P11), dan `scripts/rekap_reconcile.py` yang dijalankan owner sendiri.

#### Rekap pilot Q8 · Recovery saat operator punya run antre

**Q:** Bolehkah keputusan recovery dijalankan saat operator punya run yang antre? Sekarang worker menolaknya, padahal run itu menunggu hold selesai. Ditambahkan 2026-12-22, sudah ditanyakan koordinator pada hari yang sama. [Jalan buntu antrean](2026-12-22-plan-automatic-recovery.md#3-jalan-buntu-antrean-dan-operator_busy)\
**S:** Ya, bersama aturan eksklusif per operator. Run yang sedang berjalan tetap menghalangi. Layar mengingatkan bahwa kustomer "tidak terjual" bisa langsung dijual lagi oleh run yang antre.\
**A:** Ya (owner, 2026-12-23, DEC-096, disampaikan koordinator): "bukannya bisa pararel pengecekannya? [...] kalau bisa yang minim interaksi/automatis dan tidak membuat saling tunggu dalam antrian yang dapat menyebabkan bottleneck proses. Buatkan fallbacknya agar di selesaikan recovery manual di akhir sesi run atau sebelum menjalankan run baru kunci per operator dan peringatan di GUI." Sudah dibangun: keputusan recovery dan penyelesaian hasil yang sudah diketahui berjalan paralel dengan penjualan operator lain, tanpa login. Hanya run yang sedang berjalan yang menahan operatornya. [Perubahan](../activities/2026-12-23-recovery-lane.md)

#### Rekap pilot Q9 · Masa tunggu keputusan recovery

**Q:** Keputusan yang menunggu lebih dari 10 menit ditolak, juga bila worker hanya sibuk. Perlukah batas itu diperpanjang? Pilihan ini terpisah dari Q8 dan tidak menahan pekerjaan lain. Ditambahkan 2026-12-22.\
**S:** Belum perlu. Pertahankan 10 menit, lalu ubah menjadi 60 menit hanya bila penolakan ini sering terjadi setelah Q8 dibangun. Bukti tetap diperiksa ulang sebelum diterapkan.\
**A:**

#### Rekap pilot Q10 · Recovery paralel dan recovery saat idle

**Q:** Dua izin yang bisa dijawab terpisah. (a) Bolehkah recovery satu operator berjalan bersamaan dengan penjualan operator lain? (b) Bolehkah worker login untuk operator yang idle tanpa run antre, dan untuk operator mana, pada jam berapa dan sampai tanggal berapa? Ditambahkan 2026-12-22. [Rencana, tahap 3](2026-12-22-plan-automatic-recovery.md#tahap-3--recovery-paralel-di-latar-belakang)\
**S:** (a) Ya, satu recovery pada satu waktu, setelah tes di toko dummy lulus dan dimulai dengan pilot terawasi. (b) Belum. Login itu mengeluarkan Anda bila sedang memakai akun yang sama. Bila nanti diizinkan, paling banyak 1 percobaan per jendela jam, dalam jatah 3 per hari.\
**A:**\
**Catatan 2026-12-23:** Bagian yang tidak memerlukan login sudah berjalan paralel (DEC-096, lihat Q8). Pertanyaan ini sekarang hanya tentang recovery yang **login sendiri** ke toko. Bagian itu tidak dibangun dan tetap menunggu jawaban.\
**Catatan 2026-12-24:** Koordinator membaca jawaban Q7 (DEC-105) sebagai penutup semua recovery yang login sendiri, termasuk saat idle. Jadi Q10 tidak menahan pekerjaan apa pun. Kolom jawabannya tetap kosong karena owner tidak menjawab Q10 secara terpisah.

#### Rekap pilot Q11 · Bukti detail Rekap lebih dari satu halaman

**Q:** Bila detail Rekap satu kustomer lebih dari satu halaman, TaskBot selalu menahan penjualannya untuk ditinjau. Bentuk halaman kedua belum pernah terlihat, jadi pembacanya belum bisa dibangun. Bila ada kustomer yang detailnya lebih dari satu halaman, bersediakah Anda sendiri menjalankan satu capture dengan pencarian kustomer itu (DEC-051), lalu memeriksa hasilnya sebelum dibagikan? Agen tidak menjalankannya. Ditambahkan 2026-12-22, sudah ditanyakan koordinator. [Status](2026-12-06-plan-rekap-settlement-continuation.md)\
**S:** Ya, hanya bila kasus itu muncul sendiri. Jangan membuat penjualan untuk pengujian. Sampai ada contoh, penahanan tetap perilaku yang aman.\
**A:** Belum ada contoh (owner, 2026-12-23, disampaikan koordinator): "gimana maksudnya? ada contoh yang kamu maksud seperti apa? kalau dari saya rekap saat ini menggunakan report summary.json yang ada di tiap run operator. Kalau maksudnya recovery rekap, saya belum menemukan dan menggunakannya, jadi lihat rekap manual yang ada di target aplikasi."\
**Penjelasan:** Yang dimaksud adalah halaman **Rekap Penjualan di aplikasi toko**, bukan `summary.json`. `summary.json` ditulis TaskBot sendiri, jadi tidak bisa membuktikan apa yang tercatat di toko. Contoh dengan data karangan:

| Yang tampil saat satu baris Rekap dibuka | Yang dilakukan TaskBot |
| --- | --- |
| Satu penjualan, 10.02 WIB, dan tidak ada halaman berikutnya | Dibaca otomatis dan bisa membuktikan penjualan |
| Dua penjualan, 10.02 dan 15.40 WIB | Tidak dibaca otomatis. Penjualan tetap ditahan |
| Satu penjualan, dan toko memberi tanda masih ada halaman berikutnya | Tidak dibaca otomatis. Penjualan tetap ditahan |

Baris kedua dan ketiga belum pernah terlihat di toko nyata, jadi bentuk aslinya tidak diketahui dan pembacanya tidak dibuat. Bila terjadi, halaman **Recovery** menulis bahwa Rekap menunjukkan lebih dari satu penjualan atau halaman. Anda lalu membuka Rekap Penjualan, mencocokkan jam percobaan itu, dan memilih **Record verified sale** atau **Record no sale**. Tidak ada yang perlu dilakukan sekarang. Bila kasusnya muncul, beri tahu agen sebelum menutup halamannya, tanpa mengirim nomor kustomer. [Bukti](../activities/2026-12-23-recovery-lane.md#detail-with-more-than-one-page)

**Koreksi 2026-12-24:** Capture dengan pencarian **tidak** bisa menjadi bukti untuk pertanyaan ini, berbeda dari saran di atas. Pencarian hanya menghitung baris yang tampil dan tidak membuka kustomernya ([F829](../activities/2026-12-24-rekap-capture.md#f829--verified--a-capture-with-a-search-does-not-open-the-searched-customer)). Yang aman dan sudah berguna adalah keterangan dengan kata-kata Anda:

1. Berapa penjualan yang tampil di detail itu, dan jam berapa saja.
2. Bagaimana sisanya dibuka: tombol, nomor halaman, atau muncul sendiri saat digulir.

Jangan mengirim nomor kustomer, alamat halaman, atau screenshot yang memuat nama. Keterangan itu belum cukup untuk membuat pembacanya. Untuk itu capture perlu diubah agar membuka kustomer yang dicari, sebagai paket terpisah, dan baru dikerjakan bila kasusnya benar-benar muncul.

**Catatan 2026-12-25:** Aturan bukti untuk beberapa halaman sudah dibuat dan diuji dengan halaman karangan, tetapi **tidak disambungkan** ke toko. TaskBot tetap hanya membaca halaman pertama dan menahan penjualannya. Jadi pertanyaan ini tetap terbuka, dan tidak ada yang perlu Anda lakukan sekarang. [Yang masih diperlukan](../activities/2026-12-25-rekap-detail-pages.md#before-it-can-be-connected)

Bila satu kustomer tampil di **dua baris** pada hari yang sama, misalnya karena juga membeli di konter, TaskBot tidak membuka satu pun dan hanya penjualan itu yang ditahan (F845). Bila Anda melihatnya, keterangan tambahan ini berguna: apa yang membedakan kedua baris itu di layar, misalnya jam.

### Status mapping questions

From the [status mapping plan](2026-12-16-plan-status-mapping.md) of 2026-12-16. The owner
already decided two rules (DEC-089): `Unusual transaction at another base` never queues
again, and `NIK parsing failed` needs the owner's manual check.

#### Status Q1 · How should the queue treat a customer whose number could not be parsed?

**Q:** `NIK parsing failed` is stored when TaskBot cannot validate the number: it is not 16
digits, a region code is missing from `nik_region_mapping`, the birth-day code or birth date
is invalid, or the mapping file cannot be loaded. You check these customers by hand
(DEC-089). Today the queue tries them again every day. Fixing the mapping alone does not
change the stored status. Should the queue hold them during your review, and what should
return them to the queue? Added 2026-12-16.\
**S:** Hold them (plan P3): the queue does not offer them and shows `NIK parsing failed needs
owner check`, and a not-sold settlement does not return them to a batch. Return one to the
queue only through a step you review, which parses the number again with the corrected
mapping freshly loaded. The command and what it stores are decided with your answer.\
**A:** Approved as suggested on 2026-12-16 (DEC-090). Built in the [status rules change](../activities/2026-12-16-status-rules.md).

#### Status Q2 · Should a number mismatch keep a customer out for good?

**Q:** When the shop says the number does not match (`skipped_nik_mismatch`), TaskBot stores
the general `Transaction skipped`, and the queue never offers the customer again. Is that
right, or should it get its own label and rule? Added 2026-12-16.\
**S:** Give it its own label, `Consumer NIK mismatch`, and keep it out for good as today. Old
rows with `Transaction skipped` stay out too.\
**A:** Approved as suggested on 2026-12-16 (DEC-090). Built in the [status rules change](../activities/2026-12-16-status-rules.md).

#### Status Q3 · What happens with a skip TaskBot does not know?

**Q:** A new or reworded shop message becomes `Transaction skipped` and keeps the customer out
for good, without anyone deciding it. Should it go to your review instead? Added 2026-12-16.\
**S:** Yes. Store `Unknown skip, needs owner check`, keep the customer out of the queue, and
list them for you, so you decide the rule once.\
**A:** Approved as suggested on 2026-12-16 (DEC-090). Built in the [status rules change](../activities/2026-12-16-status-rules.md).

#### Status Q4 · Unknown results and other errors

**Q:** Two fallbacks handle results TaskBot does not know. A status that contains `error`
(and is not a skip) becomes `Transaction error`, code 500: for a customer who already has a
row, the row stays as it was; otherwise a new row is written and the customer waits until the
next day. Anything else becomes `Unknown transaction status`, code 520, which replaces an
existing row; the customer waits until the next day. Keep both? Added 2026-12-16.\
**S:** Keep both, and add the count of such results to the run report so they stay visible.
None appeared in the runs of December 14 and 15.\
**A:** Approved as suggested on 2026-12-16 (DEC-090). Built in the [status rules change](../activities/2026-12-16-status-rules.md).

### Wait time questions

Dari [inventaris waktu tunggu](../activities/2026-12-24-configurable-waits.md) 2026-12-24 untuk [#25](https://github.com/refido/TaskBot/issues/25). Owner menjawab ketiganya pada hari yang sama, lewat koordinator (DEC-107). [Yang dibangun](../activities/2026-12-24-configurable-waits.md#what-was-built)

#### Waits Q1 · Empat waktu tunggu yang bisa diatur

**Q:** Bolehkah empat waktu tunggu ini bisa diatur, dengan nilai bawaan dan batas berikut? Bila tidak diisi, tidak ada yang berubah. Nilainya hanya bisa diperpanjang, tidak bisa dipersingkat. Ditambahkan 2026-12-24.

| Yang ditunggu | Bawaan | Paling lama |
| --- | --- | --- |
| Puzzle hilang setelah slider dilepas | 3,5 detik | 10 detik |
| Dua gambar puzzle pertama setelah **PROSES PENJUALAN** | 5 detik | 20 detik |
| Tombol kembali ke beranda setelah puzzle | 10 detik | 30 detik |
| Angka stok setelah login pertama | 5 detik | 30 detik |

**S:** Ya, keempatnya. Risikonya: satu kustomer bisa 82,5 detik lebih lama, sehingga stop lebih mungkin dipaksa. Seberapa sering, belum diukur. Manfaatnya baru terlihat di toko dummy. Waktu tunggu yang lebih lama juga tidak menjamin bahwa penjualan tidak terjadi ([F836](../activities/2026-12-24-configurable-waits.md#f836--verified--a-late-puzzle-result-is-recorded-as-a-failed-puzzle)).\
**A:** Ya, keempatnya (2026-12-24, DEC-107): "pertahankan nilai saat ini, tapi buat agar bisa di atur secara parameterized dari API/GUI/.env (untuk CLI) dengan suggestion rentang waktu yang recomendasi ketika suatu waktu koneksi internet lemot atau target website aplikasinya yang lemot". Nilai bawaan tidak berubah. Rentang saran per waktu tunggu: 6–8, 10–15, 15–20 dan 10–20 detik. [Dasar rentangnya](../activities/2026-12-24-configurable-waits.md#why-these-suggested-ranges)

#### Waits Q2 · Tempat mengaturnya

**Q:** Cukup di `.env`, atau juga di GUI? Ditambahkan 2026-12-24.\
**S:** `.env` saja. GUI memerlukan migrasi database baru, perubahan API dan bangun ulang GUI, untuk nilai yang jarang diubah.\
**A:** Berbeda dari saran (2026-12-24, DEC-107): "GUI, API, MIGRASI database, .env (CLI)". Run dari API dan GUI memakai setelan di database, dan `.env` hanya berlaku untuk CLI.

#### Waits Q3 · Nilai di luar batas

**Q:** Bila nilainya di luar batas atau bukan angka, bolehkah TaskBot menolak mulai dengan pesan yang jelas? Ditambahkan 2026-12-24.\
**S:** Ya, sebelum login. Memakai nilai bawaan diam-diam akan membuat Anda mengira setelannya berlaku.\
**A:** Berbeda dari saran (2026-12-24, DEC-107): "Pakai default dengan peringatan". Peringatannya muncul di log CLI, di GUI sebelum dan sesudah menyimpan, dan di jawaban API. Nilai yang salah tidak pernah ditampilkan ulang di sana.

### Publication and privacy questions

From the [December 17 handoff](../handoff/2026-12-17-handoff.md#9-prioritas-18-desember) and the [December 21 recap](../activities/2026-12-21-plan-handoff-recap.md#4-publication-readiness). Nothing is pushed until three gates hold: fresh, reviewed checks of the final tip and of the remote, privacy questions resolved including Publication Q3 and Q4, and your explicit authorization of that exact tip after the agents confirm it is ready (Publication Q2). Publication Q1 and Privacy Q1 are decisions, not gates. **Update 2026-12-21:** the [W01 check](../activities/2026-12-21-w01-publication-check.md) found the GitHub repository **public**, so everything pushed, including the whole history, becomes readable by anyone. Its review covers `254bfbf..4c6c405` only, so the check runs again on the final tip. **Update 2026-12-22:** you answered Publication Q3 yes and Q4 no (DEC-093). The history of `forge` holds the target application's name and hosts, so the original `forge` and every branch made from it must never be pushed, even after the latest files are cleaned. Publication goes only through a separate sanitized snapshot based on `origin/forge`, prepared and history-checked in its own dispatch. [Push rule](../activities/2026-12-22-publication-push-rule.md) · [Snapshot](../activities/2026-12-22-publication-sanitize.md#publication-snapshot)

#### Publication Q1 · License

**Q:** The repository has no `LICENSE` file, so it grants no written permission to reuse the code. Should the project add a license, and which one? This is not legal advice, and no documented requirement makes a license a gate for pushing. Added 2026-12-21. Updated the same day: W01 read the repository as public. [Publication docs](../activities/2026-12-17-publication-docs.md#open-risks)\
**S:** If the repository stays private or is meant for you alone, add no open-source license and say "All rights reserved" in the README. Choose an open-source license such as MIT only if you want others to reuse the code. The publication check reads the repository's visibility first, which no agent has verified. For legal questions, ask a qualified adviser. **Update 2026-12-21 (W01):** the repository is public, so anyone can read what is pushed, and it still has no `LICENSE` file. The choice stays yours. Making the repository private is a separate choice in GitHub's settings (see Publication Q4).\
**A:**

#### Publication Q2 · Push `forge` to GitHub

**Q:** Local `forge` is 978 commits ahead of the cached `origin/forge`, so a push would be a fast-forward only if GitHub still matches that cached ref, which is unverified. May an agent push the exact tip it names, once fresh checks of that tip and of the remote are reviewed, Publication Q3 is resolved and the agents have confirmed to you that the tip is ready? Added 2026-12-21. Earlier answer: "not yet" (2026-12-14, December 14 D3). **Update 2026-12-21:** after a fetch, W01 found `origin/forge` still at `254bfbf` and `4c6c405` 980 commits ahead and 0 behind, so that tip was a fast-forward. Later commits, including the W01 correction, need a fresh check before the agents name a SHA. Publication Q4 must be resolved as well.\
**S:** No push of `forge`. **Replaced 2026-12-22 (Publication Q4 no, DEC-093):** the earlier suggestion was to push local `forge` itself. The original `forge` and every branch made from it must never be pushed, because their history keeps the name and hosts. Leave this question open until the agents name the SHA of the separate sanitized snapshot, based on `origin/forge` and checked commit by commit (G1), then answer for that SHA only. If the snapshot changes after your answer, the checks and your authorization are repeated. Right before that push, the agent fetches again and confirms `origin/forge` is still an ancestor of the snapshot. Never push with `--mirror` or a wildcard refspec: hundreds of local Orca and Codex checkpoint refs must stay local. The snapshot was built the same day as one commit on top of `origin/forge` ([note](../activities/2026-12-22-publication-sanitize.md#publication-snapshot)); the agents name its SHA to you directly, because a commit cannot hold its own SHA. After such a push, your local `forge` differs from GitHub's on purpose: never pull or sync in the main folder.\
**A:**

#### Publication Q3 · Numbers in the test history

**Q:** The history of `forge` holds 27 structurally valid 16-digit numbers. Twenty-one, all under `tests/`, would reach GitHub for the first time. You checked all 27 and called them dummy (2026-12-17). May they reach GitHub as they are? Replacing them in the latest files hides them from the current tree only. Removing them from history would rewrite the commits that added them and all their descendants, changing many of the SHAs that the records cite. Added 2026-12-21. [Audit](../handoff/2026-12-17-handoff.md#81-audit-riwayat-dan-privasi-analisis)\
**Correction 2026-12-21 (W01, [F784](../activities/2026-12-21-w01-publication-check.md#f784--verified--the-december-17-split-of-6-and-21-does-not-reproduce)):** under the strict definition, a standalone 16-digit number whose province, regency and district codes exist in `nik_region_mapping.json` and whose birth date is valid, there are 27 such numbers and none was added since `d7a8f24`. **5 are already on GitHub and 22 would be published for the first time**, not 6 and 21. All 22 are in seven test files at the tip, listed with line numbers in the [W01 note](../activities/2026-12-21-w01-publication-check.md#16-digit-numbers). The December 17 audit kept counts only, so the record cannot show that these 22 are among the numbers you checked. Please compare them at those locations with your list. The repository is public, so "reach GitHub" means readable by anyone. The extra number the first W01 revision raised is a fragment of a digest, not a customer number, and needs no decision ([F785](../activities/2026-12-21-w01-publication-check.md#f785--verified--the-extra-number-is-a-digest-fragment)).\
**S:** Yes, push them as they are, but only once you have confirmed that the 22 at the listed locations are among the numbers you checked. Optionally replace them in the latest test files with synthetic numbers that stay structurally valid. Do not rewrite history. Any number the fresh check finds outside these 27 comes back to you first.\
**A:** Yes ("ya, boleh"), recorded on 2026-12-22 (DEC-093). The 22 numbers in the test data may be published. A number the fresh check finds outside the 27 still comes back to you first.

#### Publication Q4 · The target application's name and hosts

**Q:** The W01 check found that the name of the real target application appears 0 times in the remote history it scanned, which is everything reachable from the fetched `origin` branches. The push would add it in 104 blobs, 10 of them files at the tip. The repository is public, so the name, and any host names of that application in the same files, would become readable by anyone through the history, even if the latest files change later. Host names were not counted separately; the final-tip check counts them. May the push publish the name and host names? Added 2026-12-21. [W01 note](../activities/2026-12-21-w01-publication-check.md#results)\
**S:** Decide this before any push. Options: (A) publish them as they are; (B) make the repository private in GitHub's settings before the push, which keeps every SHA; (C) rewrite history to replace them, which changes many cited SHAs. Replacing them only in the latest files hides them from the current tree, not from the history. Choose A only if you are sure the application may be named in a public repository; otherwise B.\
**A:** No ("tidak"), recorded on 2026-12-22 (DEC-093). Neither the name of the target application nor the addresses of its real site may be visible in the public repository. Agents neither change the repository's visibility nor rewrite history. The original `forge` keeps both in its history and must never be pushed ([push rule](../activities/2026-12-22-publication-push-rule.md)). The public tree names neither ([sanitization note](../activities/2026-12-22-publication-sanitize.md)).

#### Privacy Q1 · Leftover Orca temporary index

**Q:** A temporary Orca index left on 2026-12-11 is still inside `.git`. It holds only file names, including tabular, SQLite and dotenv names from a scratch folder that no longer exists. It is local and never pushed. Delete it? Added 2026-12-21. [Checkpoint guard](../handoff/2026-12-17-handoff.md#82-guard-checkpoint-privat-f777)\
**S:** Yes, delete only that leftover file while no Orca checkpoint is being written. Leave Orca's current index folder alone.\
**A:**

### Agent rules questions

From the open items of the [plan review](../activities/2026-11-25-plan-review-structure-and-database.md#open-items).

- **Q:** **Agent rules Q1 · Should the agent rule files be tracked in git?** `AGENTS.md` and `CLAUDE.md` are ignored ([F142](../activities/2026-11-25-plan-review-structure-and-database.md#f142--verified--the-agent-rule-files-are-not-tracked-by-git)), so the new naming and Q&A rules reach only this machine.  
  **S:** remove the two lines from `.gitignore` and commit both files in a `chore:` commit, so every developer and agent gets the same rules.  
  **A:** Approve tracking both rule files in a dedicated chore commit.

### Questions answered before Phase 1

From §5 of the [modernization plan](2026-11-23-plan-modernization.md#5-risks-and-owner-questions), recorded before this question format existed. The chosen dummy shop and starting quotas appear in the [Phase 1 notes](../activities/2026-11-23-phase-1-behavior-baseline.md#9-whole-app-test-in-the-local-dummy-shop).

1. Is there a practice shop where a dummy sale is allowed? If there is, what does the operator see when a sale really finishes — for example, a success message or a receipt? A description is enough. If there is no practice shop, use a local mock and label its scope.
2. For a dummy customer starting at quota 2, are “confirmed sale → 3” and “business skip → 2” the answers you expect in the same month? Which one skip should the first practice example cover? The engineer can generate dummy operators and IDs from those answers.

## How to check the questionnaire

Run `npm.cmd exec --offline -- markdownlint-cli2 docs/plans/2026-11-26-plan-owner-questions-and-answers.md` to check this file, or `npm.cmd run --silent lint:md` to check the workspace. Both reported `Summary: 0 issues in 0 files` with markdownlint-cli2 0.24.2.
