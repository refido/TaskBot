# Plan and handoff recap · 2026-12-21

Task `task_c1f8657bc6d1`, base local `forge` at `d98ca9d`. Docs only: no code,
database, shop, backend, push or GitHub request. This replaces the
[December 14 status audit](2026-12-14-docs-status-audit.md) as the current
snapshot. That audit and the older handoffs stay as dated history. The
[December 21 handoff](../handoff/2026-12-21-handoff.md) turns this note into
the owner's checklist and the order of the next dispatches.

**Owner report, not observed.** On 2026-12-21 the owner reported that the
[recovery activation](../guides/recovery-activation.md) is done and switched on.
Agents did not see the installation, its database, its configuration or which
GUI executable and backend revision it runs. Do not repeat the activation. The
guide stays the reference for rollback.

**Update 2026-12-22.** The [cross-plan audit](2026-12-22-plan-audit.md) orders this register by
urgency, places every W row, and corrects four of them: W15 and W16 are built, W18 covers 18
switch-gated operations, W28 is built inside one run, and the anomaly rule in W40 is already
decided. The rows below stay as written on December 21.

**Update 2026-12-24.** W17 to W21 and the anomaly rule in W40 are built since then. W17 and W18 are tests
and need no installation. What runs on the owner's PC is not verified for the others, and no record says that
migrations 010 to 012 are installed. The other rows were not checked again one by one. The current order is in
the [December 24 handoff](../handoff/2026-12-24-handoff.md#prioritas-berikutnya).

## Method

- Read the 21 files that `git ls-tree -r --name-only d98ca9d docs/plans`
  lists: 17 plans and 4 records (decisions, findings, owner Q&A and accepted
  risks). Read the 12 files under `docs/handoff/` and the activity notes they
  cite for open items or evidence.
- Cross-checked the claims with Git on `forge`. Twenty-nine cited SHAs are
  ancestors of `forge` (`git merge-base --is-ancestor`). Twenty-one planned
  files were checked with `git cat-file -e forge:<path>`. API operations were
  counted from `docs/api/openapi.json` (39) and
  `docs/api/openapi-all-switches.json` (51).
- Counted open owner questions by their blank `A:` lines in the
  [owner Q&A](../plans/2026-11-26-plan-owner-questions-and-answers.md), and
  recounted the findings index.
- Nothing was fetched. `origin/forge` is the cached ref. `.git/FETCH_HEAD` was
  last written on 2026-12-21 at 09:52 local time by a process outside this
  task. GitHub's live state, including the repository's visibility, is
  **UNVERIFIED**. Update the same day: the [W01 check](2026-12-21-w01-publication-check.md)
  read it after a fetch. The repository is public.

## 1. Sources

### 1.1 Plans

**Done** means the agreed scope is in `forge`. It does not mean proven in daily
live use. W-numbers point to the [open-work register](#2-open-work-register).

| Plan | Status on 2026-12-21 | Git evidence | Open |
| --- | --- | --- | --- |
| [Modernization](../plans/2026-11-23-plan-modernization.md) | Done. Live evidence items stay UNVERIFIED | Golden master passed on 12-19 and 12-20 | W12, W14, W31, W41 |
| [Database customer selection](../plans/2026-11-25-plan-database-customer-selection.md) | DB1–DB6 done. DB6 approved on 2026-11-30 | DB6 approval in the owner Q&A | W14, W23, W40 |
| [Project structure](../plans/2026-11-25-plan-project-structure.md) | R0–R10 done. R9 owner review open. R11–R16 proposed only | `1bd9fb6`, `0781fbd`, `7ff7a25` | W05, W24, W30, W39 |
| [Split of `process_single_nik`](../plans/2026-11-27-plan-split-process-single-nik.md) | Done | `dd05657` | First normal-day observation unrecorded (W10) |
| [Operator API](../plans/2026-11-28-plan-operator-api.md) | A0–A5 done. A6 recovery done and activated (owner report). Database init and re-sync open. A7 unrecorded | `63602c2`, `3ccdab8` | W18, W19, W39, W42 |
| [Desktop GUI](../plans/2026-11-29-plan-gui.md) | Phases 1–3, launcher, live monitor done. Heartbeat, signed package, web build and acceptance pilot not done | `d7fbdee` shows the worker lock, not a heartbeat | W33, W34, W43, W44, W45 |
| [Test migration](../plans/2026-11-29-plan-playwright-test-migration.md) | T0–T5 done. External golden master remains the gate | `80334a4` | W17, W27, W31, W32 |
| [Packaged backend](../plans/2026-12-05-plan-packaged-backend.md) | Plan only | None | W34 |
| [Rekap reconciliation](../plans/2026-12-05-plan-rekap-reconciliation.md) | Phase 1 proven by pilot 6 (F770). Phase 2 built and on. Phase 3 not started | `68ac67d`, `80fe4e8` | W09, W28 |
| [CLI, API and GUI parity](../plans/2026-12-06-plan-cli-api-gui-parity.md) | Waves 1, 1b, 1c and P5 done. P4, P6, I2, P10, P11 open | 12 switch-gated operations in the all-switches spec | W19, W20, W21 |
| [Manual correction and logging](../plans/2026-12-06-plan-manual-correction-and-logging.md) | LG1 done. MC1–MC6 built behind `TASKBOT_REKAP_MANUAL_CORRECTION=0` (W16, [note](2026-12-21-manual-correction.md)). Owner rehearsal and activation open | `rekap_correction.py`, migration 009 and the correction guide on `feature/manual-correction` | W16 |
| [Rekap settlement and continuation](../plans/2026-12-06-plan-rekap-settlement-continuation.md) | P1–P5b, run connection, limits, normal-run settlement and F778 done. Held-sale settlement not yet seen live | `bc3d723`, `bcdde2c`, `63602c2` | W08, W09, W28, W29 |
| [GUI live monitor](../plans/2026-12-12-plan-gui-live-monitor.md) | Done | Plan header and its activity note | W13 |
| [Lifecycle](../plans/2026-12-12-plan-lifecycle.md) | Stages 1–3 (F743–F745) done. Stages 4–5 (F746, F747) built by W15 on 12-21 ([note](2026-12-21-lifecycle-gui-shutdown.md)) | `4cda381`, merged by `662aec1`. Stages 4–5 on `fix/lifecycle-stages-4-5` | W15 |
| [GUI usability](../plans/2026-12-13-plan-gui-usability.md) | Done, including the folder move | `56ea297`, `1cd7a70`, `cb47eaf` | W13 |
| [Status mapping](../plans/2026-12-16-plan-status-mapping.md) | Done (DEC-090) | `14a56e1`, `src/shared/status_rules.py` | W10 |
| [GUI mascot palette](../plans/2026-12-17-plan-gui-mascot-palette.md) | K5 done (mascot v3). K1–K4 open | `6812b12` | W35, W46 |

### 1.2 Records

| Record | State | Change in this task |
| --- | --- | --- |
| [Decisions](../plans/2026-11-23-decisions.md) | Ends at DEC-092 | None |
| [Findings index](../plans/2026-11-23-findings.md) | Ended at F780, with a stale count | Count corrected, F781–F783 added. Later the same day the [W01 note](2026-12-21-w01-publication-check.md#findings) added F784–F786 |
| [Owner Q&A](../plans/2026-11-26-plan-owner-questions-and-answers.md) | Open list last checked on 12-14 | Rechecked, three entries dated, seven questions added |
| [Accepted risks](../plans/2026-12-12-accepted-risks.md) | R1 closed by `5de9510`. A batch with a hold that cannot be settled can be neither deleted nor expired | None |

### 1.3 Handoffs

| Handoff | Role now | Open items carried into |
| --- | --- | --- |
| [11-29](../handoff/2026-11-29-handoff.md) | History. Its open list moved to the owner Q&A | W12, W14, W31–W43 through the Q&A list |
| [11-30](../handoff/2026-11-30-handoff.md) | History. Its live checklist was carried on 12-01. Its setup items remain in the owner Q&A list | W14 |
| [12-01](../handoff/2026-12-01-handoff.md) | History | W31, W32 |
| [12-02](../handoff/2026-12-02-handoff.md) | History. Its checklist and decisions were carried by 12-05 and 12-14 | W38, W39 |
| [12-05 Rekap](../handoff/2026-12-05-handoff-rekap.md) | History. Its next steps ran as pilots 1–6 | W09 |
| [12-05](../handoff/2026-12-05-handoff.md) | History. D1 was answered by DEC-055, and D2, D3, D5 and D9 in the 12-14 table. D4, D6, D7 and D8 stay open | W34, W33, W03, W32 |
| [12-06](../handoff/2026-12-06-handoff.md) | History. GUI redesign D1 and the waiting plans | W36, W16, W19–W21, W28 |
| [12-14](../handoff/2026-12-14-handoff.md) | Marked historical. Checklist b, e, f and g, Q-b and D3 stay open | W12, W13, W38, W03 |
| [12-16](../handoff/2026-12-16-handoff.md) | Open items in §7 and §8 | W09, W10, W11, W22, W25, W03, W12, W13 |
| [12-17](../handoff/2026-12-17-handoff.md) | Checklist a and b closed since. Checklist d, e, f, g, i, j, k, l and m stay open | W01–W06, W09, W10, W35, W46 |
| [12-19](../handoff/2026-12-19-handoff.md) | Step 1 reported done by the activation. Steps 2 and 3 open | W08, W09 |
| [12-20](../handoff/2026-12-20-handoff.md) | Owner activation reported done. Event review and publication open | W08, W01–W04, W15, W16, W46 |

## 2. Open-work register

Each row merges every source that names the same work. Priority: **P1** is
needed for the owner's push goal or the safety of live sales, **P2** is approved
or needed and can be done now, **P3** waits for one decision or one piece of
evidence, **P4** is later or optional. A decision is not a technical gate
unless a documented requirement makes it one. Owner rows are live actions or
decisions that agents never perform.

### Publication

| ID | Work | Sources | Who | Priority and gate |
| --- | --- | --- | --- | --- |
| W01 | Fresh, reviewed checks of the final tip and of the remote: history audit of the push range and a read of GitHub's live state. Ran on `4c6c405` on 2026-12-21, reviewed for `254bfbf..4c6c405` only ([W01 note](2026-12-21-w01-publication-check.md)). Runs again on the final tip, which includes the W01 correction | [12-17 §9.3](../handoff/2026-12-17-handoff.md#9-prioritas-18-desember), [12-20](../handoff/2026-12-20-handoff.md#prioritas-lanjutan) | Agent | P1 gate, open for the final tip. The coordinator allows the fetch and the read-only `gh` calls |
| W02 | `LICENSE` choice. The repository is public (W01) | [Publication docs](2026-12-17-publication-docs.md#open-risks), [12-17 §3](../handoff/2026-12-17-handoff.md#3-dokumen-publikasi-dan-aturan-ignore) | Owner | P2 decision, not a gate. Publication Q1 |
| W03 | Explicit authorization of the exact tip to push. **Replaced 2026-12-22 (DEC-093):** the tip is the separate sanitized snapshot. The original `forge` and every branch made from it must never be pushed | 12-05 D7, 12-14 D3 ("not yet"), 12-17 checklist g | Owner | P1 gate. Publication Q2, after W01 on the final tip, W04 and W47 |
| W04 | 27 structurally valid 16-digit numbers in the history of `tests/`. Under the strict definition 5 are already on GitHub and 22 would reach it for the first time, all in seven test files at the tip (W01, 2026-12-21). The earlier split of 6 and 21 does not reproduce ([F784](2026-12-21-w01-publication-check.md#f784--verified--the-december-17-split-of-6-and-21-does-not-reproduce)) | [12-17 §8.1](../handoff/2026-12-17-handoff.md#81-audit-riwayat-dan-privasi-analisis), [W01 note](2026-12-21-w01-publication-check.md#16-digit-numbers) | Owner | P1 gate (G2). Publication Q3. The owner called the numbers they checked dummy, which is not an answer about pushing them. Whether the 22 are among them is not on record. Answered yes on 2026-12-22 (DEC-093) |
| W05 | Scope of R11–R13 (root files, session export, thin `main.py`) | [12-17 §6](../handoff/2026-12-17-handoff.md#6-review-root-rekomendasi-dan-usulan) | Owner, then agent | P3 optional decision. Structure Q37 |
| W06 | Leftover Orca temporary index inside `.git` | [12-17 §8.2](../handoff/2026-12-17-handoff.md#82-guard-checkpoint-privat-f777) | Owner | P3 decision. Privacy Q1. Local only, never pushed |
| W07 | Close GitHub issue #19 with a link to the matrix evidence | [12-20](../handoff/2026-12-20-handoff.md#prioritas-lanjutan) | Agent | P2. After a push, with permission to write to GitHub |
| W47 | The real target application's name, absent from the remote history W01 scanned, would be added by the push in 104 blobs, 10 of them tip files. Host names not yet counted | [W01 note](2026-12-21-w01-publication-check.md#results) | Owner | P1 gate (G2). Publication Q4. Answered no on 2026-12-22 (DEC-093), so the original `forge` must never be pushed. The [sanitized public tree](2026-12-22-publication-sanitize.md) names neither |

### Live operation and owner checks

| ID | Work | Sources | Priority and gate |
| --- | --- | --- | --- |
| W08 | Decide the two December 19 review events in **Recovery**, or leave them open | [12-19](../handoff/2026-12-19-handoff.md#langkah-pemilik), [12-20](../handoff/2026-12-20-handoff.md#instalasi-lokal) | P1. Rekap must be conclusive. Share totals only |
| W09 | First real held sale: compare its settlement with Rekap Penjualan | [12-16 §8 c](../handoff/2026-12-16-handoff.md#8-review-checklist), 12-17 checklist m | P1. Acceptance gate of Phase 2 and of W28, W29 |
| W10 | Status counts before and after the next normal run, and its run diagnosis | 12-16 §8 b, 12-17 checklist l | P2. Totals only |
| W11 | One small supervised input-mode run, only when new numbers exist | 12-16 §8 d | P3 |
| W12 | Older held or unconfirmed events, including Modernization Q12 and Q13 | [12-14 checklist b](../handoff/2026-12-14-handoff.md#6-review-checklist), owner Q&A Modernization | P2. Now possible from the Recovery page |
| W13 | Read the settlement guide and try the GUI screens listed on December 14 | 12-14 checklist e and f | P4 |
| W14 | Operational checks: WIB clocks, live schema comparison, A0–A5 grants and import reruns | Owner Q&A Database and Operator API lists | P3. Read-only, owner-run |
| W46 | Confirm what runs: the GUI header shows the v3 mascot, Dashboard shows the worker line, and the backend runs the `forge` revision with recovery | 12-17 checklist j, [12-20](../handoff/2026-12-20-handoff.md#instalasi-lokal) | P2. The 12-20 note records the replaced release executable, but not that the owner's shortcut opens it |

### Agent implementation

| ID | Work | Sources | Priority and gate |
| --- | --- | --- | --- |
| W15 | [#27](https://github.com/refido/TaskBot/issues/27): GUI must not write `finished` itself (F746), measure and fix socket retention (F747), stop timeout | [Lifecycle stages 4–5](../plans/2026-12-12-plan-lifecycle.md#urutan-pengerjaan), [F744 note](2026-12-14-run-ownership-and-stop.md#the-launcher-ends-what-it-started-f744) | P2. Contract changes follow the plan's decision table. Built on 12-21 ([note](2026-12-21-lifecycle-gui-shutdown.md)). Takes effect when the owner rebuilds the GUI and restarts the backend from `forge` |
| W16 | Re-baseline MC1–MC6 on the recovery actions of `63602c2`, then build them behind `TASKBOT_REKAP_MANUAL_CORRECTION=0` | [MC packages](../plans/2026-12-06-plan-manual-correction-and-logging.md#8-packages-ownership-and-order), [#24](https://github.com/refido/TaskBot/issues/24) | P2. Approved by DEC-064. Built on 12-21 with the switch off ([note](2026-12-21-manual-correction.md)). Supervised dummy-shop rehearsal before the owner turns it on (F787) |
| W17 | Test flakes: F755 (fake-shop timing, about 1 in 5), F772 (all-digit replay key printed masked), and the order dependence of F791 and F792 | [Findings index](../plans/2026-11-23-findings.md) | P2. Never weaken an assertion |
| W18 | Extend the operation matrix to the 12 switch-gated operations ([F783](#f783--verified--the-operation-matrix-covers-the-default-spec-only)) | [#19](https://github.com/refido/TaskBot/issues/19) | P2 |
| W19 | Parity P6: database init and report re-sync | [P6](../plans/2026-12-06-plan-cli-api-gui-parity.md#p6--database-maintenance-g12g13) | P2. Approved by Parity Q11 |
| W20 | Parity P4: Rekap shadow policy view | [P4](../plans/2026-12-06-plan-cli-api-gui-parity.md#p4--rekap-shadow-policy-and-diagnostics-view-g05g07) | P2. Approved by Parity Q8 |
| W21 | Parity I2, P10 and P11: owner passphrase, session export, Rekap capture with search | [I2](../plans/2026-12-06-plan-cli-api-gui-parity.md#i2--owner-action-confirmation-shared-by-p10-and-p11), [P10](../plans/2026-12-06-plan-cli-api-gui-parity.md#p10--session-export-g18), [P11](../plans/2026-12-06-plan-cli-api-gui-parity.md#p11--rekap-capture-trigger-g16) | P2. Approved (DEC-064, DEC-065). Update the P11 brief for search first |
| W22 | [#23](https://github.com/refido/TaskBot/issues/23): maintenance under a minimal role, and a proposal for a dedicated deduplication writer login | [12-14, December 15 update](../handoff/2026-12-14-handoff.md#update-on-december-15), 12-16 §7 | P2. Before the first live deduplication. The login needs owner approval |
| W23 | [#20](https://github.com/refido/TaskBot/issues/20): independent DB1 replay on a second machine | [Database open items](../plans/2026-11-25-plan-database-customer-selection.md#open-items) | P3. Normalized schema adoption is a separate decision |
| W24 | Shared totals rule: `_print_run_summary` calls `read_run_totals` | R9 open items | P4. When the CLI is next changed |
| W25 | Mark held customers in the queue preview | [Settlement open points](2026-12-16-settlement-normal-runs.md#open-points) | P3. After W09 |
| W26 | Old Markdown anchors (F154), SQL reference links (F162), guide line links | Owner Q&A Modernization and Database | P4 |
| W27 | Deferred strict typing, legacy path contracts, observer typing, AST import check | Owner Q&A Restructuring and Test migration | P4 |
| W28 | Phase 3 continuation (DEC-060) | [Owner gates](../plans/2026-12-06-plan-rekap-settlement-continuation.md#owner-gates-and-supervised-pilots) | P4. Only after W09 |
| W29 | [#26](https://github.com/refido/TaskBot/issues/26): settlement validation and a detail page | 12-17 §5 | P3. Build allowed, release after W09 |
| W30 | Remaining dashboard extraction (Structure Q32) | Owner Q&A Restructuring | P4 |
| W44 | Worker heartbeat. P0 shows only whether the supervisor holds its lock | [GUI plan](../plans/2026-11-29-plan-gui.md), [P8](../plans/2026-12-06-plan-cli-api-gui-parity.md#p8--deferred-backend-lifecycle-g15), owner Q&A GUI | P3. Needs its own approval (GUI plan, Parity Q10) |

The default order of the approved parity packages is P6, P4, then I2 with P10
and P11. [Parity Q22](../plans/2026-11-26-plan-owner-questions-and-answers.md#parity-q22--order-of-the-remaining-parity-packages)
may reorder them. It does not hold them.

### Owner decisions without a build

| ID | Decision | Record | Priority |
| --- | --- | --- | --- |
| W31 | Test gate and CI: Test migration Q4–Q7, Modernization Q5, optional dotenv guard ([#21](https://github.com/refido/TaskBot/issues/21)) | Owner Q&A | P3 |
| W32 | Test housekeeping: Test migration Q8–Q12 | Owner Q&A | P3 |
| W33 | GUI memory gate (GUI Q1) and the measurements of [#22](https://github.com/refido/TaskBot/issues/22) | Owner Q&A, 12-05 D6 | P3 |
| W34 | Packaging Q1–Q5, GUI Q4 signing, R14–R16 ([#28](https://github.com/refido/TaskBot/issues/28)) | Owner Q&A, 12-05 D4 | P4 |
| W35 | Palette K1–K4 (rest of GUI Q7) | [Palette plan](../plans/2026-12-17-plan-gui-mascot-palette.md#12-keputusan-pemilik) | P4 |
| W36 | Icon font and translation dependency (DEC-065) | [12-06 D1](../handoff/2026-12-06-handoff.md#d1--gui-redesign-approvals) | P4 |
| W37 | Shortlist of adjustable waits ([#25](https://github.com/refido/TaskBot/issues/25)) | 12-17 §5 | P4 |
| W38 | Confirm what exists: API Q15, GUI Q1, GUI Q2, GUI Q5, Test migration Q9–Q11, Parity Q4, Parity Q6 | [12-14 Q-b](../handoff/2026-12-14-handoff.md#q-b--older-questions-without-an-answer) | P4 |
| W39 | Close the R9 review and the A0–A5 review, and A7 with existing evidence (Operator API Q29) | Owner Q&A Restructuring and Operator API | P4 |
| W40 | Database follow-ups: three-month anomaly rule, outside area evidence, exact resume position, overlap cleanup, more queue operators | Owner Q&A Database | P4 |
| W41 | Modernization leftovers: VS Code tasks, Ruff counts, old global mypy, alternate schema fixtures, load benchmarks, `[redundant-expr]` review, outside consumers | Owner Q&A Modernization | P4 |
| W42 | CLI reads database settings or becomes an API client; shared composition module | [API open items](../plans/2026-11-28-plan-operator-api.md#open-items) | P4 |
| W43 | GUI web build, large report pagination, historical identifiers, client and server versions, today's totals | Owner Q&A GUI | P4 |
| W45 | GUI acceptance: approve a live pilot or close it with recorded daily use, as Operator API Q29 proposes for A7 | [GUI plan](../plans/2026-11-29-plan-gui.md) status lines | P3 |

### Closed since the December 17 handoff

- 12-17 checklist a: the Rekap shadow flake is explained and fixed (F779,
  `877712d`).
- 12-17 checklist b: #19 passed for all 39 default operations (`3ccdab8`).
  The GitHub issue state is unknown (W07).
- 12-19 owner step 1 and the 12-20 owner step: activation, reported done.
  W08 remains.
- 12-17 checklist j is **not** closed. The activation report does not say which
  GUI executable or backend revision runs (W46).

## 3. Effectiveness and efficiency of completed plans

Effective asks whether the outcome reached its goal. Efficient asks what it
cost in rework, waiting or overhead. Ratings: **verified live** (seen in the
shop or the operational database), **verified in tests** (synthetic, fixture or
disposable database only), **unknown** (no record). Every row names its
evidence and the next check.

| Plan or delivery | Outcome evidence | Efficiency evidence | Rating | Next check |
| --- | --- | --- | --- | --- |
| Modernization | Golden master, 7 pairs and 56 comparisons, passed on 12-19 and 12-20. Full suite 3,932 passed on 12-20. Production version, live sale evidence and peak memory stay UNVERIFIED (Modernization Q1) | Seventeen Modernization entries stay open. Eight are local editor, lint or link chores from 11-24 to 11-26 | Verified in tests. Live items unknown | Owner closes W41 in one pass |
| Database customer selection | DB6 approved on 11-30. The 12-16 evening database-mode run selected customers for both operators, and every confirmed sale matched in Rekap ([12-16 §3](../handoff/2026-12-16-handoff.md#3-the-evening-run)) | DB3/DB4 normalized schema rehearsed and not adopted. WIB clocks, live schema and the anomaly rule unchecked | Verified live for selection | #20 decision (W23), W14 |
| Project structure | R0–R10 merged, each with the golden master. `tests/unit/test_import_boundaries.py` enforces the service boundaries. Whether the layout sped up later work was not measured | R0–R9 merged on 11-26 and 11-27. R10 needed one review fix-up. No effort measured | Verified in tests. Benefit unknown | W39, W05 |
| Split of `process_single_nik` | 32 contract tests of 15 paths passed before and after, golden master passed ([F263](2026-11-27-split-process-single-nik.md#f263--verified--tests-golden-master-and-logs)) | One branch, approved on 11-29 | Verified in tests. Normal-day observation unrecorded | Run evidence of one normal day (W10) |
| Operator API | 39 default operations, 78 checks, real HTTP on synthetic data (12-20). A database-queue run through the API, which DB6 approved, is recorded on 12-16. The first attempt on 11-30 stopped before selection. A0–A5 review and A7 unrecorded | Not measured | Verified in tests. Verified live for database-queue runs | Operator API Q29, W18, W39 |
| Desktop GUI | Phases 1–3 delivered on 12-02 with fixtures and an API-only rehearsal (F297). Startup and memory measured once (F300, PARTIAL). Heartbeat and acceptance pilot not done | The memory gate has no decision (GUI Q1) | Verified in tests. Acceptance unrecorded | W33, W44, W45 |
| Test migration | T0–T5 merged. Passing Python tests grew from 1,583 (12-01) to 3,932 with 252 skipped (12-20). GUI 348 passed (12-19). The F778 regression test failed before its fix | Both the external golden master and the repo harness are kept, as Test migration Q4 has no answer since 12-01. F779 needed 24 isolated reruns on two revisions to explain. F755 stays PARTIAL and F772 open. A full suite took 30 min 17 s on 12-16 ([status rules](2026-12-16-status-rules.md)). The 12-19 and 12-20 notes record no time | Verified in tests | W31, W17, record suite time |
| Packaged backend | Plan only | None | Not rated | W34 |
| Rekap reconciliation, Phase 1 | Pilot 6 compared all 200 confirmed sales (F770) | Six owner pilots from 12-07 to 12-15 and five fix rounds (RS1–RS4, F749). Pilots 1–5 ended without a complete comparison. RS3 reproduced the in-tab navigation in the fake shop after pilot 3 | Verified live | Recommendation: reproduce a live failure in the fake shop before asking for another live pilot |
| CLI, API and GUI parity | The built packages have contract tests (`test_api_db2_preview.py`, `test_api_standalone_runs.py`, `test_api_recovery_actions.py`, `test_api_diagnostics.py`). Their switches are off by default | Use of the switch-gated features is not recorded | Verified in tests. Use unknown | Owner names the switches in use (Parity Q22) |
| Manual correction and logging | LG1 has contract tests. MC1–MC6 built on 12-21 with unit, PostgreSQL, GUI and mutation tests | MC1–MC6 were designed on 12-06 against branches that changed. The 12-21 re-baseline (RB1–RB10) reuses the quota decision and hold update of `63602c2`, so nothing is duplicated | Verified in tests. Live use waits for the owner rehearsal (F787) | W16 |
| Rekap settlement and continuation | Settlement on since 12-16. The 12-16 evening run settled `nothing_held` for both operators. No real held sale is settled in the records. The 12-19 events exposed F778, fixed in `63602c2` with tests | Synthetic, PostgreSQL and harness checks per change | Verified in tests. Held sales unknown live | W09 |
| GUI live monitor | 275 GUI tests passed with 5 ignored, 215 Python tests passed with 19 skipped, Ruff and mypy passed ([note](2026-12-12-gui-live-monitor.md)) | Not measured | Verified in tests. Owner benefit unknown | W13 |
| Lifecycle, stages 1–3 | Full suite 3,758 passed, 0 failed. 10 run-ownership tests on PostgreSQL. Harness `api_sequence`, `api_crash` and `api_direct` exit 0. The note says the real shop was not tested ([note](2026-12-14-run-ownership-and-stop.md#verification)) | Shipped as one release as the plan asked | Verified in tests. Live unknown | W15. Owner reports any refused start or `needs_review` after a normal stop |
| Lifecycle, stages 4–5 | F746 and F747 fixed with tests that fail on the old code, and F747 measured before and after on loopback. Stop limits proven exactly on a fake clock, and the plan's joint crash-and-replacement scenario passes on the isolated stack ([note](2026-12-21-lifecycle-gui-shutdown.md#revision-after-review)) | The measurement came first, so the socket fix is limited to what it proved. The stop budget comes from 229 live run logs. The first candidate's real-clock tests could not see a 0.2 s overrun (F801); the fake clock now checks the arithmetic. The joint scenario's guard check was first proven only by passing runs and could not fail closed (F803); a subprocess test now makes it fail | Verified in tests. Live unknown | Owner checks that a normal GUI stop shows **Exited**, not **shutdown not verified** |
| GUI usability | 331 GUI tests passed on `1cd7a70`, 332 after the folder move ([note](2026-12-14-gui-usability.md#verification)) | Not measured | Verified in tests. Owner benefit unknown (12-14 checklist f open) | W13 |
| Status mapping | Full suite 3,825 passed, golden master passed ([note](2026-12-16-status-rules.md)) | Question, approval and merge on the same day (12-16) | Verified in tests. No live counts yet | W10 |
| GUI mascot (palette K5) | 345 GUI tests passed with 4 new brand tests, and a mutation was caught ([note](2026-12-17-gui-mascot-v3.md)). The plan flags readability at 16–32 px | Not measured | Verified in tests. Appearance on the owner's screen unconfirmed | W46, W35 |
| P0 run diagnosis (DEC-092) | Full suite 3,911 passed. 51 diagnosis contract tests. Golden master passed ([note](2026-12-16-run-diagnosis-p0.md)) | Not measured | Verified in tests. Not seen on a real run | W10 |
| Checkpoint guard (F777) | 13 tests and 4 mutations caught. The first real checkpoint after the install held 0 private paths ([note](2026-12-17-checkpoint-privacy-guard.md)) | Not measured | Verified once live | Install again on each new clone. Names only |
| Accepted risk R1 | Closed by `5de9510` according to the risk record | Not measured | Per record | None |
| Records | Every claim cites a source | Status is written in four places (plan header, owner Q&A list, handoff, activity note) and drifts ([F782](#f782--verified--status-lines-drifted-after-december-14)). The owner Q&A had 1,302 lines before this change | Mixed | Keep this register as the single status snapshot. Update plan headers on merge |

## 4. Publication readiness

Facts from local Git and cached refs only:

- According to the cached `origin/forge` (`254bfbf`), `forge` is 978 commits
  ahead and 0 behind, and `origin/forge` is an ancestor. A push would be a
  fast-forward only if GitHub still matches the cache. That is unverified
  until a fresh fetch.
- 12 commits (64 files, 4,077 added lines) landed after `d7a8f24`, where the
  last privacy audit stopped. This change adds more.
- The cached `main` (`10d5ffa`) is not an ancestor of `forge`. That does not
  affect a fast-forward of `origin/forge`. The owner merges into `development`.
- 12 local `refs/codex/turn-diffs/...` refs exist. Never push with `--mirror`
  or a wildcard refspec.
- Tracked files include `tests/fixtures/quota/legacy.sqlite3` and four
  reviewed mascot PNGs. No dotenv file other than `.env.example` is tracked,
  and `.scratch/` is not tracked.
- No `LICENSE` file exists. Whether the GitHub repository is public or
  private is unverified.

**W01 update, 2026-12-21.** The [W01 check](2026-12-21-w01-publication-check.md) fetched once
and read GitHub without writing. Its review covers `254bfbf..4c6c405` only.

- The repository is **public**. Branch protection, secret scanning and push
  protection are off. Issues #19–#28 are open and no pull request is open.
- `origin/forge` was still `254bfbf`. `4c6c405` was 0 behind and 980 ahead.
- Besides the 12 Codex refs, 273 local `refs/orca/...` checkpoint refs existed
  (279 later the same day). The never-`--mirror` rule covers them too.
- 16-digit numbers: 27 under the strict definition, 0 new since `d7a8f24`,
  5 on GitHub and 22 first-time (W04, F784). The extra value the first revision
  raised is a digest fragment (F785).
- Secrets: none confirmed within the scan limits. The first revision's
  `PGPASSWORD` hit was a false positive (F786).
- The real target application's name is absent from the remote history W01
  scanned (all fetched `origin` branches) and would be added by the push (W47).

Gates before any push:

| ID | Gate | Cleared when |
| --- | --- | --- |
| G1 | Fresh checks of the final tip and of the remote | W01 runs on the exact tip to push, finds no new sensitive value, confirms the fast-forward after a fetch, and the coordinator reviews it. Reviewed for `254bfbf..4c6c405` only on 2026-12-21, so open for the final tip |
| G2 | Privacy questions resolved | The owner answers Publication Q3 and Q4, and any value W01 finds is resolved |
| G3 | Explicit owner authorization of that tip | The owner answers Publication Q2 after the agent confirms readiness. If `forge` moves afterwards, G1 and G3 repeat |

**Update 2026-12-22.** The owner answered Publication Q3 yes and Q4 no
(DEC-093). The original `forge` and every branch made from it must never be
pushed, because their history keeps the target application's name and hosts. G1
to G3 now apply to a separate sanitized snapshot based on `origin/forge`, which
its own dispatch prepares. [Push rule](2026-12-22-publication-push-rule.md) ·
[Snapshot](2026-12-22-publication-sanitize.md#publication-snapshot)

Decisions that are not gates, since no documented requirement makes them one:
the license (Publication Q1), R11–R13 (Structure Q37), replacing fixture
numbers in the latest files (Publication Q3, option B) and the leftover Orca
index (Privacy Q1, local only).

## 5. Findings

### F781 · VERIFIED · The findings count drifted

The coverage line of the findings index said 633 findings, while
`grep -oE "^\| F[0-9]+ " | sort -u | wc -l` counted 638 unique rows before this
change. The line now states 641, which includes F781–F783.

### F782 · VERIFIED · Status lines drifted after December 14

- The [lifecycle plan](../plans/2026-12-12-plan-lifecycle.md) said nothing had
  started, although F743–F745 merged through `4cda381` and `662aec1`.
- The [Rekap reconciliation plan](../plans/2026-12-05-plan-rekap-reconciliation.md)
  said Phase 1 waited for pilot 6, which passed on 12-15 (F770).
- The owner Q&A open list (last checked 12-14) said the recovery actions were
  not built (`63602c2`), that an account could log in after Stop (fixed with
  F745) and that the GUI shows **Worker status unknown** (`d7fbdee` shows the
  worker lock).

Each now carries a dated status note. The older text stays as history.

### F783 · VERIFIED · The operation matrix covers the default spec only

`tests/contract/test_api_operation_matrix.py` reads `docs/api/openapi.json`
(39 operations). The 12 operations that exist only with switches on, in
`docs/api/openapi-all-switches.json`, are outside it. They have their own
contract tests (`test_api_recovery_actions.py`, `test_api_db2_preview.py`,
`test_api_standalone_runs.py`, `test_api_diagnostics.py`). Issue #19 asked for
the default spec, so this is a coverage limit, not a failed gate. W18 closes it.

## 6. Records changed

- [Findings index](../plans/2026-11-23-findings.md): count corrected, F781–F783.
- [Owner Q&A](../plans/2026-11-26-plan-owner-questions-and-answers.md): open
  list rechecked on 2026-12-21, three stale entries dated, and new questions
  Publication Q1–Q3, Privacy Q1, Structure Q37, Operator API Q29 and Parity Q22.
- Dated status lines in seven plans: lifecycle, Rekap reconciliation, Rekap
  settlement, operator API, parity, manual correction and GUI.
- [December 21 handoff](../handoff/2026-12-21-handoff.md).

## Verification

See the [handoff](../handoff/2026-12-21-handoff.md#8-bukti) for the commands and
results of this change.
