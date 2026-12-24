# DB2 and DB6 operator guide

Use one normal TaskBot processing day to collect both comparisons. DB2 checks how the eligible database queue changes between opening and final sync. DB6 compares the prepared manual list with the opening database queue and uses those results to review a later database-input pilot.

## 1. Prepare before the first transaction

1. Open an interactive PowerShell terminal in the TaskBot checkout. To use the processing-mode flag, run the `feature/database-customer-source` branch or a revision that includes `9445a00`. Confirm the checkout and revision with `git status --short --branch` and `git rev-parse --short HEAD`.
2. Prepare the manual list in its intended processing order for each participating operator. Use the numbered customer number lists for the two operator slots, or the single-account list for an existing single-operator setup ([keys in `.env.example`](../../.env.example)). Keep the same list for the DB6 prompt and the normal run. [TaskBot configuration](../../README.md#configuration)
3. Identify the `DB_HOST`, `DB_PORT`, and `DB_NAME` used by the normal quota writer. Use the same endpoint and database for both comparisons so they see the rows updated by today's run.
4. Confirm you have a dedicated PostgreSQL preview login with `CONNECT` on that database, `USAGE` on `public`, and `SELECT` on both `public."OPERATOR_1"` and `public."OPERATOR_2"`. The preview checks both tables for overlapping ownership. Supply the password through the PostgreSQL passfile. If your passfile is outside its default location, set `$env:PGPASSFILE` to its path in each terminal that uses the preview login. [Preview setup](../activities/2026-11-27-db2-customer-selection-preview.md#run-the-preview)
5. Confirm the operator and area for each comparison. The commands below use inside Lowokwaru, the area supported by the current database-input pilot. If today is the operator's first actual processing day of the WIB month, add `--first-processing-day` to the preview arguments. [Outside preview](#outside-lowokwaru-preview)

## 2. Run the DB6 comparison before processing

1. Open one preview terminal for each operator you want to check. Use `'1'` for the first operator and change it to `'2'` in the second terminal. Enter the database connection values and the preview login name at the prompts.

   ```powershell
   Set-Location 'D:\MyProject\TaskBot'
   $previewArgs = @(
     '--host', (Read-Host 'DB_HOST'),
     '--port', (Read-Host 'DB_PORT'),
     '--database', (Read-Host 'DB_NAME'),
     '--user', (Read-Host 'DB_PREVIEW_USER'),
     '--operator', '1'
   )
   ```

   If this is the operator's first processing day of the WIB month, run `$previewArgs += '--first-processing-day'` in that terminal.

2. Run the DB6 comparison in each preview terminal.

   ```powershell
   uv run --locked python -m src.database.customer_selection_preview @previewArgs --compare-manual
   ```

3. At the hidden prompt, paste the prepared comma-separated customer numbers in processing order. Enter only the list values. Keep customer numbers out of command arguments, terminal transcripts and shared notes.
4. Record the date, operator, area, manual entries, duplicates, eligible preview count, compared prefix count, shared count, manual-only and preview-only counts, manual-only reasons, and relative order of shared customers. The compared prefix uses the number of manual entries and ends sooner if the eligible queue is shorter. The normal run uses its own stock and transaction stop rules. [DB6 comparison](../activities/2026-11-27-db6-daily-input-rehearsal.md#compare-the-manual-list)

## 3. Capture the DB2 opening queue

1. In each preview terminal, run the following command with the same arguments and area used for DB6. Start this before the operator's first transaction. Use `--compare-day` in its own invocation.

   ```powershell
   uv run --locked python -m src.database.customer_selection_preview @previewArgs --compare-day
   ```

2. Check the printed WIB date, operator and area, and wait for `Opening queue captured in memory.` Leave each terminal at the prompt. The command closes its database connection after opening capture and keeps the opening queue in memory until you finish the comparison. [DB2 comparison](../activities/2026-11-27-db2-customer-selection-preview.md#compare-one-processing-day)

## 4. Run TaskBot with the manual list

1. Open a separate PowerShell terminal for the normal production run. Set the mode explicitly for this terminal, then start TaskBot.

   ```powershell
   Set-Location 'D:\MyProject\TaskBot'
   $env:USE_DATABASE_CUSTOMERS = 'FALSE'
   uv run --locked main.py
   ```

2. Use the existing operator settings, manual list, and quota destination. Let TaskBot complete the normal processing and database sync. Note the run ID from the run report or log and confirm the final sync for each participating operator. If a sale or delivery is unresolved, reconcile it through the existing quota recovery procedure before treating its result as final. [Run results and quota](../../README.md#find-an-operators-input-result-and-quota)

## 5. Capture the DB2 closing queue

1. After the final database sync, return to the waiting terminal for that operator and press Enter. Repeat for each participating operator on the same WIB date as the opening capture.
2. Record the eligible count before and after, added and removed counts, reasons for removals, count retained with a changed eligibility reason, and whether the relative order stayed the same for retained customers with the same reason.
3. If you missed the opening capture, closed its terminal, or reached a new WIB date before closing capture, schedule a fresh pair on the next normal processing day. The operator tables hold the latest stored state, and the day comparison requires both captures on the same WIB date.

## 6. Review and share the results

1. **DB2.** Check that additions, removals and changed eligibility reasons agree with confirmed outcomes and the selection rules. Check the order of customers that kept the same reason. Investigate unexpected changes, including changes that leave the total count the same. [Selection rules](../activities/2026-11-27-db2-customer-selection-preview.md#what-the-preview-checks)
2. **DB6.** Review duplicates, differences in membership and any ordering changes. An `Eligible below compared prefix` reason means the customer is eligible but lies beyond the positions compared. Use the usual preview command with the same `$previewArgs` and without either comparison flag if you need to investigate rows locally. Record which differences are explained and which need a decision. [Manual-list comparison](../activities/2026-11-27-db6-daily-input-rehearsal.md#compare-the-manual-list)
3. Share one aggregate summary per operator and area. Keep customer numbers, names, credentials and row-level evidence local. Use this template for the owner review.

   ```text
   WIB date / operator / area:
   Manual-source run ID:
   Final database sync confirmed:

   DB2 eligible opening / closing:
   DB2 added / removed:
   DB2 removal reasons and counts:
   DB2 retained with changed reason:
   DB2 retained with same reason and relative order result:

   DB6 manual entries / duplicate entries:
   DB6 eligible preview / compared prefix:
   DB6 shared / manual-only / preview-only:
   DB6 manual-only reasons and counts:
   DB6 shared relative order result:

   Differences explained by confirmed outcomes or rules:
   Open differences and owner decision needed:
   ```

DB2 needs an actual operator opening and closing pair reviewed against confirmed outcomes. DB6 needs an actual manual-list comparison reviewed for the planned scope. Bring unresolved differences to the owner before a pilot. Daily adoption requires explicit owner cutover approval. [Database plan](../plans/2026-11-25-plan-database-customer-selection.md#phases-proof-and-rollback) · [DB6 acceptance items](../activities/2026-11-27-db6-daily-input-rehearsal.md#open-acceptance-items)

## 7. Run the approved database-input pilot

1. Confirm the owner-approved operator scope and inside Lowokwaru area. Check that all operators enabled for the invocation are in scope. The mode flag applies to the invocation as a whole.
2. Configure `DB_PREVIEW_USER` in the operator's `.env` and make its passfile available to the run. Keep the normal `DB_*` writer settings and operator mapping so the quota journal and receipt lookup stay paired. Set `DB_PREVIEW_FIRST_PROCESSING_DAY=TRUE` only on the first processing day of the WIB month for the run. Leave it unset or false on other days. [Pilot setup](../activities/2026-11-28-database-customer-source-test-mode.md#configuration)
3. Enable database input in the run terminal and start the normal workflow.

   ```powershell
   Set-Location 'D:\MyProject\TaskBot'
   $env:USE_DATABASE_CUSTOMERS = 'TRUE'
   uv run --locked main.py
   ```

   `TRUE`, `True`, and `1` select the eligible database queue. `FALSE`, `False`, `0`, and an unset or blank flag select the configured manual list. Invalid values produce a configuration error. The PowerShell value overrides `.env` in that terminal. If you set the flag in `.env`, use a terminal without an old override or clear it with `Remove-Item Env:USE_DATABASE_CUSTOMERS -ErrorAction SilentlyContinue`.

4. Read the run summary and reconcile confirmed outcomes using the usual process. An empty queue ends before browser startup. An unresolved sale blocks startup. If TaskBot recovers a previous delivery and exits before opening the browser, verify recovery before starting another invocation, which selects from the updated database. A selection or configuration error ends the affected account run and needs to be resolved before retrying. [Startup and recovery](../activities/2026-11-28-database-customer-source-test-mode.md#configuration)
5. If the owner approves a return to manual input, pause new runs and reconcile pending receipts or uncertain shop outcomes. Restore the verified remaining manual list from the next customer after the last confirmed outcome. Start TaskBot with `USE_DATABASE_CUSTOMERS=FALSE` using the command in [Step 4](#4-run-taskbot-with-the-manual-list). [Fallback procedure](../activities/2026-11-27-db6-daily-input-rehearsal.md#proposed-first-switch-and-fallback)

## Outside Lowokwaru preview

For a comparison in an operator's outside area, add the area, confirmed inside and outside month-to-date sales counts, and current outside-selection state before running either preview command. Use the confirmed values for that operator and WIB month.

```powershell
$previewArgs += @(
  '--area', 'outside',
  '--confirmed-monthly-sales', (Read-Host 'Confirmed inside sales'), (Read-Host 'Confirmed outside sales'),
  '--outside-state', (Read-Host 'Outside selection state (open or closed)')
)
```

For `--compare-day`, enter the updated sales counts and state at the closing prompt after final sync. The database-input pilot covers inside Lowokwaru. Expanding it depends on confirmed outside sales and closure data. The preview also prints whether the [three-month rule](three-month-rule.md) works and how many customers it holds back. [Outside preview rules](../activities/2026-11-27-db2-customer-selection-preview.md#run-the-preview) · [Pilot scope](../activities/2026-11-28-database-customer-source-test-mode.md#db2-and-db6)
