# Rekap switches in the template and the status mapping plan

On 2026-12-16 the owner asked whether `.env.example` already holds the Rekap variables. They
also asked which skipped statuses stay out of the queue, gave two status rules (DEC-089) and
reported the settlement steps. Documentation and `.env.example` only: no code, SQL or live
change. Base `forge` at `bc3d723`.

## What changed

- **`.env.example`** lacked four switches that the code reads:
  `TASKBOT_REKAP_RECEIPT_CAPTURE`, `TASKBOT_REKAP_SETTLEMENT`, `TASKBOT_REKAP_RECOVERY` and
  `TASKBOT_REKAP_NO_SALE`. They are added, each at `0`, with what it needs. A comment marks
  the skew and window as the approved limits (DEC-088).
- **[How to use TaskBot](../guides/how-to-use-taskbot.md#reconcile-a-stopped-run-with-rekap):**
  `TASKBOT_REKAP_NO_SALE=1` alone settles nothing, because no no-sale rule is approved. With
  `TASKBOT_REKAP_SETTLEMENT=1` the API worker starts only batch runs
  (`run_execution.SettlementSourceUnsupportedError`). Only the API worker makes this check,
  and turning the switch off does not make the database queue skip held customers.
  Superseded by DEC-091 the same day: see
  [settlement for normal runs](2026-12-16-settlement-normal-runs.md).
- **[Status mapping plan](../plans/2026-12-16-plan-status-mapping.md):** the inventory from
  the run report through the operator table, the queue and the settlement re-queue, six
  ambiguities, the two approved rules, proposals, migration safety and test cases.
- **Records:** DEC-089, Status Q1 to Q4 in the owner questions file, and the
  [December 16 update](../handoff/2026-12-14-handoff.md#update-on-december-16) of the handoff
  with the owner's report and a short table of the switches.

## Verification

- A script parsed `.env.example` with python-dotenv. The seven read limits equal the defaults
  of `rekap_shadow.Settings`. The six switches are `0`, which every reader treats as off
  (each enables only on exactly `1`). No `TASKBOT_REKAP_*` or `TASKBOT_QUOTA_*` name that
  `src/` or `scripts/` reads is missing.
- No code or test reads `.env.example`, so no contract depends on its keys.
- Related tests, unchanged: `test_rekap_receipt.py`, `test_rekap_settlement_run.py`,
  `test_operator_database.py` and `test_db2_preview.py`, 288 passed.
- The two target statuses: no golden-master harness case produces them (search of
  `tests/harness`).
- The full suite and the golden master were not run: no Python, SQL or test file changed.
