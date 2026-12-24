# Next priorities after point 5, 2026-12-24

Branch `docs/next-priorities` from `forge` `f69da58`. Documents only: no code,
test, database, build, shop or push. The order of work itself is in the
[December 24 handoff](../handoff/2026-12-24-handoff.md#prioritas-berikutnya).

## Owner answer

The owner answered Rekap pilot Q7 on 2026-12-24: "Pertahankan recovery tanpa login otomatis dan fallback
manual". It is recorded as DEC-105. The [register](../plans/2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q7--login-otomatis-khusus-untuk-recovery)
keeps the question as it was asked, the owner's words, and apart from them the consequences that the
coordinator and the implementer set. Nothing was filled in for any other question.

## Is point 5 finished

Every package that the owner approved is in the code. Point 5 as a whole is not finished:

| Left | Who |
| --- | --- |
| Rehearsal of the hold limits: a second hold in a row, an owner stop, a restart | Agent, no answer needed. **Done later the same day** ([note](2026-12-24-hold-rehearsal.md)) |
| Migration 010 with every condition of its [guide](../guides/three-month-rule.md#syarat-sebelum-memasang), and the check of the switches | Owner |
| First real held sale compared with Rekap (W09), and the evidence for F806 | A normal run that the owner supervises |
| A new run while a sale is held | Rekap pilot Q5 and Q6, after W09 |
| A reader for a detail with more than one page | A real example (Q11) and a changed capture (F829) |

The rehearsal was found by comparing the owner gates of the
[settlement plan](../plans/2026-12-06-plan-rekap-settlement-continuation.md#owner-gates-and-supervised-pilots)
with the harness. `consecutive_holds_limit` appears only in `tests/contract/test_transaction_processor.py`
and `tests/unit/test_rekap_settlement_run.py`. No case in `tests/harness/run.ps1` reaches it.

## Read again in the code

All on `f69da58`.

| Claim | Result |
| --- | --- |
| Recovery does not sign in | True. Outside a sale run, a shop login is started only by the owner: the session export, the Rekap capture and `scripts/rekap_reconcile.py` |
| The operation matrix covers every operation | 41 default and 30 behind a switch, counted from the OpenAPI document |
| The worker needs a new module for its turn (R14a) | Mostly not any more. Recovery and the maintenance jobs have their own modules, and only deduplication is still inside the supervisor |
| R13 has to wait | No. The packages that change `api_worker.py` are merged, and the worker still imports `main` |
| R12 has to come before P10 | No longer applies. P10 was built on the old paths |
| The contrast and focus defects (F813 to F815) are still there | Yes, in the same files |
| `/v1/health` shows the revision | No, only the status. There is no heartbeat, and `/v1/runs/{run_id}/items` has no paging |

## Corrected claims

- Rekap pilot Q8 and Q11 were still called unanswered in the register and the audit. Q7 was still called
  open in the recovery plan, both Rekap plans and the handoffs of December 22 and 23.
- Stage 1c and the login part of stage 3 are marked closed. Their text stays as history. Stage 2 is marked
  as needing a new design, because its conditions use stage 1c.
- The priority table in section 3 of the December 24 handoff is replaced by one entry at its beginning.
- Dated status lines were added to the structure plan, the operator API plan, the December 21 register and
  the audit. Older text was kept.

## Checks

| Check | Result |
| --- | --- |
| Relative links and anchors of the 14 changed files | 1,016 checked, 0 broken. A broken file name and a broken anchor put in on purpose were both reported |
| `markdownlint-cli2` 0.24.2 over the repository | 0 issues in 234 files. Two faults put in on purpose were both reported |
| Decision log | One row added, no earlier row changed |
| Owner answers in the register | Only the answer field of Rekap pilot Q7 changed |
| Added lines | No long numbers, addresses, private paths or tokens |
| `git diff --check` | Clean |

Not run: the tests, the golden master and the harness, because no code changed. The suite result in the
handoff comes from the [record of the same day](2026-12-24-stable-suite.md).

## Open

- **Agents can start** A1 to A4 of the handoff without an owner answer. B1 to B5 wait for one answer each,
  and C1 to C4 for evidence from the shop.
- **Not verified:** which revision, switches and migrations the owner's PC runs. The register rows other than
  W17 to W21 and W40 were not checked again one by one.
- **Empty in the register:** Rekap pilot Q5, Q6, Q9 and Q10, Packaging Q5, Parity Q23, GUI Q8 and Q9,
  Structure Q38, and K1 to K4 of the palette plan, among older questions.
