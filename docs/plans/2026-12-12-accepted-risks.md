# Accepted risks

This file lists known risks that the owner has decided to leave in place for now. Each entry says what can go wrong, how likely it is, what limits the damage, and what would close it. When a risk is closed, keep its entry, mark it **Closed**, and add the commit or decision that closed it.

Decisions are in the [decision record](2026-11-23-decisions.md). Defects found during reviews are in the [findings record](2026-11-23-findings.md).

## R1 · A held customer can be queued again after their batch is deleted

- **Status:** Accepted by the owner on 2026-12-12 (DEC-080). **Closed** by
  `5de9510`, which blocks deletion and retention expiry while the batch has
  a recorded unsettled sale.
- **Known limit after closing.** A batch whose hold cannot be settled, for example because the operator's journal is lost, can be neither deleted nor expired. No tool covers that case yet; report it instead of editing the database.
- **Source:** review RUC of DEC-077 (branch `refido/unconfirmed-continue`, 2026-12-11), reviewer's residual-risk note.
- **What can go wrong.**
  1. In mode 1 (`TASKBOT_QUOTA_DEFERRED_EVENTS=1`), a sale that could not be confirmed is held. Its batch item stays pending until the owner settles it with `recover_quota confirmed` or `no-sale`.
  2. If that batch is deleted before settlement, nothing marks the customer as held.
  3. A later batch, for the same operator or another one, can then select the customer again.
  4. If the held sale in fact went through, the customer could be sold a second time.
- **Why it is accepted.** Mode 0 has the same gap today. The Phase B design of DEC-077 rejected a permanent exclusion of held customers across operators.
- **What limits it.**
  - The quota event of every held sale stays in the operator's journal until it is settled.
  - The next run of that operator fails closed while holds are outstanding, and names `recover_quota list`.
  - The owner settles holds right after each mode 1 run, before deleting batches.
- **Owner practice while open.** After a mode 1 run, run `recover_quota list` and settle every hold before deleting or rebuilding a batch.
- **What would close it.** One of these:
  - Refuse to delete a batch that still has a held item.
  - Exclude held customers from selection until they are settled.
  - Settle automatically from Rekap evidence (Phase 2 / DEC-060).
