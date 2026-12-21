# Owner decisions and the R5 post-commit crash check

The owner approved the six DB1 queue orders for a read-only preview and approved the R4 database move. The owner subsequently approved the R5 reporting move after the post-commit crash comparison. [Recorded answers](../plans/2026-11-26-plan-owner-questions-and-answers.md#owner-answers-recorded-on-november-26)

## How to check

Run these commands from the repository root in PowerShell. The first counts the remaining blank owner-answer fields. Expected result after final R5 approval is `0`.

```powershell
@(Select-String -Path docs/plans/2026-11-26-plan-owner-questions-and-answers.md -Pattern '^A: \[I will fill it in later as an answer\]).Count
npm.cmd run --silent lint:md
```

At revision `c96298e`, before the final owner reply, the questionnaire count was `3`. Markdownlint-cli2 0.24.2 reported `Summary: 0 issues in 0 files` for the edited files and the workspace. Run the scoped check with:

```powershell
npm.cmd exec --offline -- markdownlint-cli2 docs/activities/2026-11-26-owner-decisions-and-r5-crash-check.md docs/activities/2026-11-26-structure-r5-reporting-service.md docs/plans/2026-11-23-plan-modernization.md docs/plans/2026-11-25-plan-database-customer-selection.md docs/plans/2026-11-25-plan-project-structure.md docs/plans/2026-11-26-plan-owner-questions-and-answers.md
```

Commit checks on the R5 code:

```text
uv run --locked ruff format --check .
198 files already formatted
uv run --locked ruff check .
All checks passed!
uv run --locked mypy .
Success: no issues found in 195 source files
uv run --locked pytest
1452 passed in 51.42s
```

Pytest ran via `suite.ps1 -Stage current -Label 'owner-decisions-full'` in the isolated R5 snapshot on `127.0.0.1:55432`, database `taskbot_quota_test_c74a579e5a73`. The new crash comparison below ran separately.

## F203 · VERIFIED · The nine owner replies are recorded

The owner’s November 26 replies include “Yes, approved” for R4, “Yes, check” for the R5 crash comparison and “Yes, keep them and update the plan” for the browser-facing slider actions. The [structure plan](../plans/2026-11-25-plan-project-structure.md#proposed-target-layout) now assigns the slider actions to the puzzle service. The [database plan](../plans/2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback) records the requested day-to-day or seven-day comparison and the SQL safeguards for the preview.

The two receipt replies establish how to decide each attempt. Neither supplies an individual result. The owner also reports that VS Code colors the file in Explorer before opening it and shows Markdown findings in Problems once it is opened. [Receipt and editor answers](../plans/2026-11-26-plan-owner-questions-and-answers.md#owner-answers-recorded-on-november-26)

## F204 · VERIFIED · Recovery after a committed sale matches on R4 and R5

This supersedes the after-commit coverage gap in [F201](2026-11-26-structure-r5-reporting-service.md#f201--verified--the-golden-master-passes-including-the-interruption-cases). The isolated snapshots came from R4 `80faaad` and R5 `7b686b9`. Each started with quota 2, zero database receipts and the same synthetic sale. The harness stopped the application after the database write returned and before the journal acknowledged it. Each process exited with the injected code 77.

The first recovery cleared the single pending entry. The second recovery produced identical state. Both sides retained one completed CSV row and one completed JSONL row. Their file bytes, both operator tables and all receipt columns matched. The dummy shop saw one submission and issued one sale receipt per revision.

The local evidence folder is `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\owner-r5check-aef46c95`. To replay on this machine with the test cluster running, use the saved launcher. It creates fresh synthetic databases and prints their names before setup.

```powershell
$proof = Join-Path $env:LOCALAPPDATA 'TaskBot/phase1-pg18/verification/owner-r5check-aef46c95'
& (Join-Path $proof 'run-after-commit.ps1')
```

Recorded command after the harness loaded the existing local test credential:

```powershell
& .\.venv\Scripts\python.exe -I -B $script
```

Here `$script` was `compare-after-commit.py` in the evidence folder. PostgreSQL 18.4 on `127.0.0.1:55432` checked the expected cluster identity before creating either database. Selected output from `comparison-final.log`:

```text
reference DB 127.0.0.1:55432 p1w_aef46c95_df85e6321a
reference exit=77 CSV=1 JSONL=1 quota=3 receipts=1 pending=1->0 second_drain=identical shop_sales=1
current DB 127.0.0.1:55432 p1w_aef46c95_177e63058b
current exit=77 CSV=1 JSONL=1 quota=3 receipts=1 pending=1->0 second_drain=identical shop_sales=1
PASS after_commit: CSV and JSONL bytes, both operator tables, all receipt columns and shop receipts match
```

## F205 · VERIFIED · The owner approved R5 and identified the receipt lookup

Following the comparison in F204, the owner answered “Yes approved reporting move”. The [final approval](../plans/2026-11-26-plan-owner-questions-and-answers.md#final-r5-approval) closes the review previously open at `c96298e`.

The supplied screenshot shows the active **Rincian Penjualan** tab, **Atur Rentang Waktu**, **Cari data berdasarkan NIK**, and masked identifiers in the results. The owner reports the same page layout for both operators with different customers. The later lookup must use each operator’s own records. **UNVERIFIED:** neither specific attempt has been matched to a sale. [Receipt lookup and operator-specific outcomes](../plans/2026-11-26-plan-owner-questions-and-answers.md#receipt-checks-and-reporting-approval)

For the final approval update, the blank-answer count was `0`. The isolated `uv run --locked pytest` gate reported `1452 passed in 48.81s` (launcher label `r5-owner-approval`). The scoped check below and `npm.cmd run --silent lint:md` both reported `Summary: 0 issues in 0 files` with markdownlint-cli2 0.24.2.

```powershell
npm.cmd exec --offline -- markdownlint-cli2 docs/activities/2026-11-26-owner-decisions-and-r5-crash-check.md docs/activities/2026-11-26-structure-r5-reporting-service.md docs/plans/2026-11-23-plan-modernization.md docs/plans/2026-11-25-plan-project-structure.md docs/plans/2026-11-26-plan-owner-questions-and-answers.md
```

## Open items

- Record the two sale outcomes after the later read-only scrape has checked the correct operator, period and customer. [Receipt checks](../plans/2026-11-26-plan-owner-questions-and-answers.md#receipt-checks-and-reporting-approval)
- Independent DB1 replay and operational clock verification remain outstanding. The optional DB6 switch, customer-overlap cleanup and later structure phase reviews have separate approvals. [Database plan](../plans/2026-11-25-plan-database-customer-selection.md#waiting-on-the-owner) · [Structure plan](../plans/2026-11-25-plan-project-structure.md#waiting-on-the-owner)
