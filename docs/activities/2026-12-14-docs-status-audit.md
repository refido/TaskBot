# Plan and documentation status · December 14

Checked on `forge` at `1cd7a70`. This updates the
[December 12 audit](2026-12-12-audit-status-plan.md), which stays as a dated snapshot.
Status comes from merged code, the [decisions](../plans/2026-11-23-decisions.md) and the
activity notes. What needs the owner is in the
[handoff](../handoff/2026-12-14-handoff.md#4-what-needs-you-most-urgent-first), in order of
urgency.

## Plans

**Done** means the agreed work is in `forge`. It does not mean proven in daily live use.

| Plan | Status | What is missing |
| --- | --- | --- |
| [Modernization](../plans/2026-11-23-plan-modernization.md) | Done | Owner confirmations of live evidence, pinned tools and CI (approved for later) |
| [Project structure](../plans/2026-11-25-plan-project-structure.md) | Done | Owner review of R9 |
| [Database customer selection](../plans/2026-11-25-plan-database-customer-selection.md) | Done | Adopting the normalized schema needs its own decision |
| [Split of `process_single_nik`](../plans/2026-11-27-plan-split-process-single-nik.md) | Done | Nothing |
| [Test migration](../plans/2026-11-29-plan-playwright-test-migration.md) | Done | The external golden master stays the gate until Test migration Q4 is answered |
| [GUI live monitor](../plans/2026-12-12-plan-gui-live-monitor.md) | Done | Nothing |
| [GUI usability](../plans/2026-12-13-plan-gui-usability.md) | Done | Folder restructuring, deferred |
| [Rekap reconciliation](../plans/2026-12-05-plan-rekap-reconciliation.md) | Ongoing | Proof in the shop by pilot 6 (F749) |
| [Rekap settlement and continuation](../plans/2026-12-06-plan-rekap-settlement-continuation.md) | Ongoing | Pilot 6, approved limits, backup and migration 007, then a supervised run. Phase 3 has not started |
| [Operator API](../plans/2026-11-28-plan-operator-api.md) | Partly built | Recovery actions, database init and report re-sync (A6), pilot evidence (A7) |
| [Desktop GUI](../plans/2026-11-29-plan-gui.md) | Partly built | Worker heartbeat, signed package, pilot evidence |
| [CLI, API and GUI parity](../plans/2026-12-06-plan-cli-api-gui-parity.md) | Partly built | P4, P5, P6, I2, P10 and P11 |
| [Manual correction and logging](../plans/2026-12-06-plan-manual-correction-and-logging.md) | Partly built | MC1–MC6, approved by DEC-064 |
| [Lifecycle](../plans/2026-12-12-plan-lifecycle.md) | Plan only | Waits for Lifecycle Q1 |
| [Packaged backend](../plans/2026-12-05-plan-packaged-backend.md) | Plan only | Waits for Packaging Q1 to Q5 |

## Notes that were unclear and are now corrected

- **Status lines.** Twelve plans said "not started", "on a branch" or "nothing is built"
  about work that is merged, or had no current status. They now state it and keep the original
  text as history.
- **Owner questions file.** R10, Phase QR and bulk queueing were listed as open although they
  are done. The December 1 ranking decision was overtaken by the DB6 approval. A6 and the
  heartbeat now say what is missing.
- **Answers that existed elsewhere.** API Q17 (DEC-055 and DEC-056) and GUI Q6 (DEC-084) are
  filled in. Parity Q4 and Q6 were built without a recorded answer, so they ask for a
  confirmation.
- **Format.** Test migration Q8 to Q11 had the question, suggestion and answer on one line.
- **Handoff.** The owner's list is ordered by urgency. Database Q26, Test migration Q15 and
  Lifecycle Q1 were missing from its list of blank questions.

Older handoffs and activity notes were left alone because they record what was true on their
date. No application test, database, pilot or golden master was run for this audit.
