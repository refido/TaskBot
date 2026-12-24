# Database plan · Who goes next?

- **Goal.** Let the database choose tomorrow’s customer list instead of a hand-made list, without changing what a run does with the list it gets.
- **Owner answers recorded (2026-11-26).** Q1–Q25 are answered. The [agreed rules](#rules-agreed-with-the-owner) turn them into one ordering, and the [proposed selection formula](#proposed-selection-formula) answers your request for a better formula.

- **Status.** Both operators completed the DB2 day comparison and DB6 manual-list comparison. [November 28 operator results](../activities/2026-11-28-db2-db6-operator-comparison.md). DB6 has a local manual-list comparison and a verified synthetic restart, fallback and restore rehearsal. DB5 retained the baseline index configuration after testing both candidates. [DB6 comparison and evidence](../activities/2026-11-27-db6-daily-input-rehearsal.md) · [DB2 operator command](../activities/2026-11-27-db2-customer-selection-preview.md#compare-one-processing-day) · [DB5 measurements](../activities/2026-11-27-db5-index-measurements.md) · [DB4 evidence](../activities/2026-11-27-db4-writer-recovery-rehearsal.md) · [DB3 evidence](../activities/2026-11-27-db3-customer-selection-schema-copy.md) · [Owner decisions](2026-11-26-plan-owner-questions-and-answers.md)
- **Related.** [Project structure plan](2026-11-25-plan-project-structure.md) (the database code moves in its Phase R4) · [Modernization plan](2026-11-23-plan-modernization.md)

## Anomaly rule and monthly history · status 2026-12-23

The rule is decided (Q16, Q23) and built (DEC-097). **It is not installed.** It starts when the owner applies migration 010, and **every month without recording delays it by a month.** [Owner steps](../guides/three-month-rule.md) · [What was built and proved](../activities/2026-12-23-three-month-rule.md)

| Step | State | Waits for |
| --- | --- | --- |
| 1 · Record | Built. One row per customer, WIB month and operator table, in the transaction that stores the status. Without the tables nothing is recorded and quota delivery works as before | The owner installs migration 010 after a backup, best before 1 January 2027 |
| 2 · Fill in earlier months | Will not be built. The owner answered Database Q27 no (DEC-101): count from the first full month after the installation | – |
| 3 · Read | Built. Three consecutive complete months, each with a limit and no confirmed sale. Sales are the receipts minus the voids, hand-synced sales without their own receipt, and the sale times on the customer rows | Step 1 |
| 4 · Use | Built. The queue leaves these customers out. The preview, the API, the terminal and the GUI show them in a separate review list. Only the owner returns one, and the decision is kept | Three complete months of history |

- **When it takes effect.** If recording starts before 1 January, the first complete months are January to March, so the first exclusion is possible on 1 April 2027. Earlier months are never filled in (DEC-101).
- **Missing data never excludes.** A month without recording is unknown, not zero. Missing rights never release a customer who already waits.
- **Not needed for this:** adopting the normalized schema of DB3 and DB4. Its `customer_month` table was the rehearsed model.
- **Open:** Database Q28 (when the count starts again after a return).

## Resume on December 1, 2026 (WIB)

**Status 2026-12-14.** This section is history. The owner approved the DB6 daily cutover on 2026-11-30, so the pilot decision below no longer waits. The normalized schema and writer stay rehearsed only.

Work paused on November 28 with the inside-Lowokwaru pilot and both cannot-transact fixes on local `forge` at `023b2e9`. The November 28 processing run used manual input. DB3 and DB4 rehearsed the normalized schema and writer on test data. DB5 finished with the decision to keep the existing indexes.

**First decision on December 1.** Review which customers should go first when stock is limited. All 30 manual entries were eligible. Operator 1 shared 11 of 15 entries with the database’s first 15, and Operator 2 shared 2 of 15. The other entries ranked lower. Review those differences and decide whether to authorize an inside-only pilot and for which operators. [November 28 comparison and fixes](../activities/2026-11-28-db2-db6-operator-comparison.md)

**2026-11-30.** The owner approved DB6 daily cutover to database-queue runs through the API. The first live request queued two runs, and both failed before customer selection. [DB6 approval](2026-11-26-plan-owner-questions-and-answers.md#db6-daily-cutover-approval) · [Live follow-up](../activities/2026-11-30-api-run-all-and-database-switch.md#live-follow-up-2026-11-30)

- **Broader rollout.** Connect outside-Lowokwaru selection to verified per-operator monthly sales totals and the monthly closure state. The three-month anomaly rule has its monthly history since DEC-097 ([status](#anomaly-rule-and-monthly-history--status-2026-12-23)). [Pilot scope](../activities/2026-11-28-database-customer-source-test-mode.md)
- **Verification.** Repeat the DB1 replay on a second machine (a clean clone on the same PC [passed on 2026-12-24](../activities/2026-12-24-queue-adoption-rehearsal.md#the-replay)), check the operational machine and database-session time zones, and compare the live schema with the reference export. [Open items](#open-items)
- **Separate decisions.** Operational adoption of the normalized schema and writer, and cleanup of cross-operator customer overlaps, each require approval. The adoption is rehearsed and not approved (DEC-106, [Database Q30](2026-11-26-plan-owner-questions-and-answers.md#database-q30--adopsi-skema-dan-penulis-ternormalisasi)). [DB6 cutover and fallback](../activities/2026-11-27-db6-daily-input-rehearsal.md#proposed-first-switch-and-fallback)

## Waiting on the owner

### Not finished

- The owner approved all six queues for the read-only preview and scheduled the actual DB2 before-and-after comparison for **November 28, 2026 WIB**. The comparisons are recorded in the [November 28 operator results](../activities/2026-11-28-db2-db6-operator-comparison.md). The cannot-transact exclusion was corrected and verified on synthetic data. Owner review of the DB6 ordering differences remains open. The DB1 replay on a second machine and the operational clock check remain open. [DB2 comparison instructions](../activities/2026-11-27-db2-customer-selection-preview.md#compare-one-processing-day)
- The database-source test branch adds an opt-in switch to the normal processing entry point for the DB6 pilot. [Test-mode setup](../activities/2026-11-28-database-customer-source-test-mode.md)
- The saved query gives some customers priority. It does not remember where yesterday’s operator stopped ([F120](#f120--verified--eligibility-comes-before-priority)).
- Two area headings disagree with their filters ([F121](#f121--verified--two-area-labels-disagree-with-their-filters)).
- The legacy reference launcher is machine-specific ([F140](#f140--partial--the-dummy-example-can-be-repeated-on-one-machine-only)).
- The overlap cleanup remains a separate approval.

### Questions

Every question for this plan, with its suggested and owner answers, is in [Owner questions and answers](2026-11-26-plan-owner-questions-and-answers.md#database-plan-questions). Database Q1–Q25 are answered. Q25 approves the six queue orders for a read-only preview.

### Confirmations

Open and confirmed decisions are in [Owner questions and answers · Confirmations](2026-11-26-plan-owner-questions-and-answers.md#confirmations). The owner confirmed all four database proposals.

## Questions and answers

Moved on 2026-11-26 to [Owner questions and answers](2026-11-26-plan-owner-questions-and-answers.md#database-plan-questions), word for word. A question number in this plan, such as Q9, is the same number in that file.

## F120 · VERIFIED · Eligibility comes before priority

The first query reads only `public."OPERATOR_1"`. A row must match the Lowokwaru prefix, avoid the five excluded descriptions and pass `"KUOTA" <= 5`. An otherwise first-priority row at 6 is absent. The exclusions cover invalid registered ID, unregistered consumer, under 17, cannot transact at this base and data needs update. The result includes nine named columns and then `*`. An application preview should explicitly define its fields before anyone relies on that result shape. [Saved SELECT, filters and returned fields](<../db_query/basic query.sql#L4>)

| Priority | Which eligible row comes next? |
| --- | --- |
| 0 | “Max kuota reached” with `UPDATED_TIME` before the first day of the current month. |
| 1 | “Sellable stock unavailable” with an update date earlier than today. |
| 2 | Any other eligible description, including a completed customer if it passes the filters. |
| 3 | The two waiting descriptions whose dates did not qualify above. These rows are still returned. |

Within a priority, lower `MAX_KUOTA` comes first, nulls last, then older `UPDATED_TIME`. There is no final unique sort key or row limit. If both keys tie, either order satisfies the query. A stable customer key could settle ties in a future recipe. Keeping yesterday’s positions would require information about yesterday’s list. [CASE and final sort keys](<../db_query/basic query.sql#L28>) · [PostgreSQL 18 ordering](https://www.postgresql.org/docs/18/queries-order.html)

**The owner’s drawing, checked with dummy rows.** Customers 1 and 2 finished yesterday, 3 ran out of stock, and 4–6 have other eligible statuses. We gave 4, 5 and 6 increasing maximum quotas. We added an old monthly case at quota 5, another at 6, one outside-area row, one blocked row and one waiting today. On PostgreSQL 18, the saved query returned the following labels in this order:

```text
old_month_at_5, customer_3, customer_4, customer_5, customer_6, customer_1, customer_2, wait_today
```

Customer 3 moved ahead of 4. Customer 4 beat 5 because of the fixture’s maximum quotas. The query never received yesterday’s list position. Customers 1 and 2 came back into the results. **UNVERIFIED** whether this is the order the owner wants with different quotas or newly arrived customers. The example uses a read-only transaction and synthetic rows.

## F121 · VERIFIED · Two area labels disagree with their filters

One “BUKAN LOWOKWARU” heading uses `= '357305'`. Another “LOWOKWARU” heading uses `<> '357305'`. Before copying a recipe, record its operator, actual filter and purpose. For the other SQL blocks, preserve the distinction between a next-customer list, a combined list, and an inspection or count. The existing catalogue gives locations without reproducing customer records. [First mismatch](<../db_query/basic query.sql#L108>) · [Second mismatch](<../db_query/basic query.sql#L274>) · [SQL catalogue](2026-11-23-plan-modernization.md#sql-catalogue)

## F122 · VERIFIED for the supplied schema and writer · Quota is stored per operator and customer

The export declares two tables with the same 14 columns. Each has its own `PRIMARY KEY ("NIK")`. It stores `NIK` as bigint, non-null current and maximum quota, update time without a time zone and two nullable sale times. The writer selects a table with `f"OPERATOR_{suffix}"`, has rules for newer, older and month-changing updates, and can reset old-month nonzero quota to 0 without replacing the update timestamp in that statement. The app reads `NIK_{suffix}` into an ordered list and stops that operator’s loop on the stock exception. **UNVERIFIED** whether the live schema matches this export or all configured customers already have DB rows. [Exported columns](<../db_query/schema backup.sql#L33>) · [Keys](<../db_query/schema backup.sql#L83>) · [Table selection](../../src/database/operator_quota_store/operator_targets.py#L117) · [Quota rules](../../src/database/operator_quota_store/_operator_sql.py#L143) · [Monthly reset](../../src/database/operator_quota_store/operator_store.py#L99) · [Input](../../src/shared/settings.py#L143) · [Operator loop](../../src/business_workflow/customer_transaction/transaction_processor.py#L188)

## F140 · PARTIAL · The dummy example can be repeated on one machine only

The ordered example in F120 comes from a private launcher outside the repo (`%LOCALAPPDATA%\TaskBot\phase1-pg18\verification\plans-20261125-db5e95a\`). The launcher is safe. Before it runs the query, it checks the cluster name, data directory, port and major version, and the Python part asserts a read-only session:

```text
fixture.ps1:13  select current_setting('cluster_name'), current_setting('data_directory'), inet_server_port(), current_setting('server_version_num')::int / 10000
fixture.py:13   assert cur.fetchone() == ("taskbot_phase1", "on")
```

But it hard-codes this checkout’s drive path and the PostgreSQL install path, and it reads a password protected by Windows (DPAPI) for the current user. Another developer cannot run it. **PARTIAL:** the safety checks are verified; whether the result repeats on another machine is **UNVERIFIED** (question Q12). The old [How to check](#how-to-check) command also wraps `powershell` in `uv run --locked`, which is not needed for a PowerShell script.

## F141 · PARTIAL · The app and the saved query may use different clocks

The app stores times as the machine’s local wall time, with the time zone removed:

```python
# src/infrastructure/database/operator_store.py:L1269-L1272
def _normalize_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone().replace(tzinfo=None)
```

The saved query decides “earlier than today” and “before this month” with PostgreSQL’s `CURRENT_DATE`:

```sql
-- db_query/basic query.sql:L32 and L37
AND "UPDATED_TIME" < DATE_TRUNC('month', CURRENT_DATE::timestamp)
AND "UPDATED_TIME"::date < CURRENT_DATE
```

`CURRENT_DATE` follows the session’s `TimeZone` setting. **VERIFIED** for the code above. **UNVERIFIED** whether the operator machine and the database session use the same time zone. Check it with `SHOW TimeZone;` in pgAdmin and `Get-TimeZone` in PowerShell on the operator machine (question Q9). [Time normalization](../../src/database/operator_quota_store/report_payload_records.py#L290) · [Saved query dates](<../db_query/basic query.sql#L32>)

## F144 · PARTIAL · A restarted run does not read the earlier run’s `items.jsonl`

Every run gets its own folder, named from a timestamp and four random hex characters:

```python
# src/application/dto/run_context.py:L76-L83
resolved_suffix = suffix or uuid.uuid4().hex[:4]
...
run_id = f"{timestamp:%Y%m%d_%H%M%S}_{resolved_suffix}"
```

The reporter creates `items.jsonl` inside that folder ([transaction_report_coordinator.py:552](../../src/reporting/transaction_report_coordinator.py#L552)). The original search for `jsonl_path` found the same-run database sync as the reader outside the file writer ([report_syncer.py:100](../../src/database/quota_delivery/report_syncer.py#L100)). DB6 later verified that the existing app submits again on a dummy restart when the already completed customer remains in the configured list. That result covers the local shop fixture for Q20. [DB6 restart evidence](../activities/2026-11-27-db6-daily-input-rehearsal.md#synthetic-rehearsal)

## F145 · VERIFIED · The saved query and the owner’s month-start example disagree

In the saved query, last month’s “Max kuota reached” rows are priority 0, and “Sellable stock unavailable” from before today is priority 1 (F120). The owner’s example for the first day of a month is “20, 3, 4, 5, 21 …”, with 20 the out-of-stock customer and 3–5 the maximum-quota customers. That puts out-of-stock first. On the 1st, the saved query would return 3, 4, 5, 20. [Saved query priorities](<../db_query/basic query.sql#L28>) (Q15)

## F146 · VERIFIED · The code matches the owner’s meaning of `MAX_KUOTA` and resets quota at app start

`MAX_KUOTA` keeps the highest quota reached, as the owner described in Q4:

```sql
-- src/infrastructure/database/_operator_sql.py:L113-L115
WHEN EXCLUDED.{kuota} > 0
    THEN GREATEST(target.{max_kuota}, {next_kuota})
ELSE GREATEST(target.{max_kuota}, target.{kuota})
```

Last month’s quota is set to 0 when the app sets up the database, which happens at every start, not at midnight:

```python
# src/infrastructure/database/operator_store.py:L358-L360
self.ensure_database_exists()
self.ensure_tables_exist()
self.reset_monthly_quotas()
```

The reset sets `KUOTA = 0` where `date_trunc('month', UPDATED_TIME)` is before the current month ([reset](../../src/database/operator_quota_store/operator_store.py#L83)). Revision `974451c`. (Q18, Q19)

## Rules agreed with the owner

From Q1–Q24 (2026-11-26). Times are WIB (Asia/Jakarta).

| Rule | Owner’s answer |
| --- | --- |
| Area | Lowokwaru (six-digit prefix) is the default source. Outside Lowokwaru is a second option, used only when Lowokwaru is exhausted. It should stay at or below 30% of the month, and never above 50%. The prefix decides, not where the customer lives. (Q2) |
| Order | Oldest `UPDATED_TIME` first, so every customer comes around in turn. (Q3) |
| Out-of-stock | Yesterday’s out-of-stock retry follows new customers and precedes registration-limit retries. (Q1) |
| New customers | New data is processed first, then the usual order. (Q5) |
| Maximum quota | Customers who hit the maximum quota last month come early on the first day of the new month only. Doing it every day would disrupt regular customers. (Q1) |
| Anomaly | A customer who hits the maximum quota for three consecutive calendar months in a row without one successful sale is flagged and removed from the daily list. (Q1) |
| Quota | Quota is 0 for everyone from the start of each month. `MAX_KUOTA` is the highest quota ever reached. The normal cap is 4 a month. (Q4) |
| Stop | Today’s stop-on-stock behavior stays. (Q5) |
| Restart | Do not process again a customer who already has a final status. (Q5) |
| Identity | Exclusive operator ownership. Customer counts are split 50:50 per area. Transfers require operator and owner approval. (Q6) |
| History | Report history is archived once a year, on 1 January. Old pgAdmin queries, spreadsheets and exports are not used outside this project. (Q7) |
| Clock | WIB, Asia/Jakarta. (Q9) |
| Safety | Read-only preview account (Q10), numbered SQL files with undo files (Q11), dummy example in the repo (Q12), preview visible to the operator only (Q13). |

## Proposed selection formula

You asked for a better formula. This one combines all the rules above into one sort key. It needs no extra state except the anomaly history (Q23). Every eligible row of one operator gets a **bucket**, and the list is sorted by bucket, then by oldest `UPDATED_TIME`, then by customer number. The customer number is the last key so that ties always come out in the same order (F120 found no unique last key).

| Bucket | Who | When |
| --- | --- | --- |
| 0 | New customers: no sale time and no status yet (Q14) | Every day |
| 1 | “Sellable stock unavailable”, last updated before today | Every day |
| 2 | Registration request limit reached before today | Every day |
| 3 | “Max kuota reached”, last updated before this month, not an anomaly | First processing day of the month only (Q15). On other days these customers fall into bucket 4. |
| 4 | Every other eligible customer | Every day |
| — | Excluded: the five blocked descriptions, anomalies (Q16), customers with a final status updated today (Q20), customers over the quota filter (Q18) | Shown in a separate review list, never processed |

Area is a filter on top of the buckets. The Lowokwaru list is built first. The outside list is offered only when the Lowokwaru list is empty and the month’s outside share allows it (Q17).

Why this is better than special cases in many queries:

- **One query per operator and area.** The bucket is a single `CASE` expression, so today’s two dozen notebook variants (F121) can shrink to one parameterized preview.
- **Resuming needs no saved position.** The out-of-stock customer moves to the front through bucket 1. Everyone after them still has an older `UPDATED_TIME` than the customers served yesterday.
- **The month start rule fires once.** It is tied to “first processing day of the month”, not to “day 1”, so a month that starts on a day off still gets it.
- **Stable and testable.** Each DB1 dummy example becomes a short table of rows → expected labels.

## Review of this plan: what to improve

The earlier revision was a good start. The questions, dummy example and phases were clear. This review adds what was missing:

| Gap in the earlier revision | Change in this revision |
| --- | --- |
| No risk table. | [Risks](#risks) added. |
| No backup and restore step before the first schema change. | DB3 now starts with a backup and a timed restore of the test instance. |
| The preview could use the app’s writing account. | Q10 asks for a read-only account. DB2 uses a read-only transaction. |
| Customer identifiers could appear in a preview that is saved or shared. | Q13 limits who sees the preview and where it may be stored. |
| “Today” could mean two different clocks. | F141 and Q9. DB1 records both time zones. |
| No rule for how schema changes are written, numbered and undone. | Q11. Each change is a numbered SQL file with an undo file. |
| The dummy example could not be repeated by the next developer. | F140 and Q12. DB1 adds it to the repo as dummy data. |
| Two operators writing at the same time was only mentioned in passing. | DB4 now tests two operators writing at once. |
| The database plan and the restructuring plan could move the same code at once. | Shown in [Phases](#phases-proof-and-rollback): DB4–DB6 wait until structure Phase R4 is done, or happen before it starts, never in the same branch. |
| Question IDs (`DB-Q1`) and phase IDs carried no meaning on their own. | Every ID is shown next to its full title. |

## Proposed table design

Start with a read-only query over today’s tables. It is the cheapest way to check DB-Q1–Q5 and can be discarded independently. A second option is one shared state table keyed by operator and customer. It avoids one table definition per operator. A third option separates shared identity, operator state and optional visit history. Choose that design only after DB-Q6–Q7 establish which facts really are shared (F122).

| Proposed record | Key and meaning | What to prove before adopting it |
| --- | --- | --- |
| Operator | One stable operator ID. Keep a mapping to the existing suffix and display name. | Renaming a display name cannot merge accounts. |
| Customer | One internal customer ID and a unique external number *if* the owner confirms that identity rule. | Review conflicts using aggregate counts. A bigint export cannot tell us whether a leading zero was lost before import. Define the input format before converting it. |
| Operator customer state | One row per `(operator_id, customer_id)`. Keep quota, peak quota, status, problem/conflict, timestamps and operator-specific attributes here. | Reconstruct every old column, NULL, empty string and timestamp per operator. Only move a name or type to Customer if conflicting values can be handled without loss. Keep status code and description until a one-to-one mapping is demonstrated. |
| Optional daily list or visit | A list records operator, business date, position and outcome for each entry. A visit records a single attempt and its time. | Add the one needed for resume or reporting. Define repeated entries, retention and access. Preserve the writer’s separate delivery receipts and retry behavior. [Receipt guard](../../src/database/operator_quota_store/operator_table_setup.py#L170) |

## Phases, proof and rollback

Each phase runs on its own branch and ends with its own activity doc. A phase that changes database code waits for, or comes before, structure Phase R4 (moving the database service), never at the same time.

| Phase | Proposed work and documentation | Accept it when | How to undo or stop |
| --- | --- | --- | --- |
| **DB1 · Write tomorrow’s list on paper** | Record owner answers, a rule glossary and expected labels for day change, month change, an exact tie, prior success, untouched customer and outside-area customer. Distinguish units of stock from customer quota. Record the operator machine’s and the database’s time zone (Q9). Add the dummy example to the repo (Q12). | Owner can read each dummy list and agree on its exact order or on which ties may vary. Record deliberate differences from F120. Another developer repeats the dummy example from the repo. | Edit examples only. |
| **DB2 · Preview on the existing tables** | Catalogue notebook recipes and create a separate read-only preview for each approved operator/area choice. Show eligibility, reason and order. Use the read-only account (Q10) and a read-only transaction. Keep the daily app using its configured list. | Compare labels, duplicates and order with DB1 on dummy tables for both operators, before and after reset. Compare before and after a processing day and, when useful, across the last seven days (Q25). Bind data values as parameters and allowlist dynamic identifiers (Documentation Q1). If exact resume is required, demonstrate it across an interruption using a saved list prototype. The preview output is stored nowhere (Q13). | Drop the preview from the pilot. The manual list still works. |
| **DB3 · Design and copy dummy data** | Back up the test instance and time a full restore first. Draw the relationships in the table design above. Map all 14 columns, types, defaults, keys, receipts and existing readers. Write each change as a numbered SQL file with an undo file (Q11). Rehearse copying into separate tables on the local test instance. | Per-operator counts match. Compare old-shaped and reconstructed rows in both directions, including duplicate multiplicity, both operators sharing one identifier, conflicts, missing names, NULL times and stale events. Each undo file restores the old schema exactly, compared with a schema-only export. | Discard the new test copy and retain the originals. Block on any unexplained difference. |
| **DB4 · Prove writes and recovery** | On the test instance only, exercise the existing writer and the proposed writer separately from identical starting data. Document transaction boundaries and who owns startup/reset/replay. Include two operators writing at the same time. | Compare golden files, each committed row and receipt after success, skip, restart, duplicate delivery and a failure halfway. Replay twice without a second quota increment. Re-run DB2 on both copies. | Keep using the existing writer. Do not send the same real sale twice. |
| **DB5 · Measure, then decide on indexes** | Measure the baseline query, then one candidate at a time, on identical dummy data. Try an operator/region key for the shared table or a prefix expression index for the existing predicate. | Record PostgreSQL version, row counts, region/status mix, planner statistics, plans and buffers, median query time and peak memory over ≥5 runs. Include write/reset cost and index size. Result rows and agreed order must match. Keep an index only for a repeatable benefit that meets Q8. | Skip or remove the candidate on the test copy. Keep the baseline and measurements. |
| **DB6 · Optional daily input switch** | Separately approve the new selection rules and any schema cutover. First compare a read-only preview against a manually prepared list. Rehearse restore and document who can switch back. | Explain every membership/order difference, prove same selected inputs give the same outcomes, verify current backlog/receipts survive restart and demonstrate safe fallback before a daily rollout. Require the owner’s explicit go-ahead. | Stop starting new runs. Reconcile in-flight writes and receipts before reverting the reader/writer. Restore the previous input list at a known position. Never replay an uncertain sale. |

**DB5 result.** The legacy preview used its existing primary key for overlap lookup and a sequential scan on the selected operator. The normalized trial index reduced shared buffer hits using its leading operator key. The best preview reduction was 1.47 ms (3.87%), and both trials exceeded the 10% reset-cost limit. Keep the baseline index configuration for the tested workload. [DB5 plans, timings and memory](../activities/2026-11-27-db5-index-measurements.md) · [Examining query plans](https://www.postgresql.org/docs/18/using-explain.html) · [Expression indexes](https://www.postgresql.org/docs/18/indexes-expressional.html)

## Risks

| Risk | Evidence | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| The preview picks a different list than the owner expects, and nobody notices because the app still runs. | F120, Q1–Q5 | High | High | DB1 examples with exact expected order. DB6 compares with a hand-made list before any switch. |
| “Today” and “this month” mean different days for the app and the query. | F141 | Unknown | High | Record both time zones in DB1. Use one explicit zone in the new design. |
| A schema change cannot be undone. | — | Low | High | Backup and timed restore first, an undo file per change, rehearsal on the test instance only. |
| A preview or a review document shows customer identifiers. | Q13, agent rules §4 | Medium | High | Read-only account, nothing stored, dummy labels in all documents. |
| A second quota increment after a replay or restart. | F122 | Medium | High | DB4 replays twice and compares receipts. |
| Two operators writing at once overwrite each other in a shared table. | F122 | Medium | Medium | DB4 tests concurrent writes before a shared table is adopted. |
| An index slows down writes or the monthly reset more than it speeds up the preview. | F122, DB5 | Medium | Low | DB5 measures write and reset cost and keeps an index only for a repeatable benefit. |
| Database work and the restructuring move the same code in parallel. | Structure plan R4 | Medium | Medium | Never in the same branch or phase. |

## How to check

Evidence date 2026-11-25. Source revision `db5e95a`, Python 3.14.2. The SQL notebook and schema export are the owner’s local reference files. From the project root on the verification machine, these commands identify the revision and repeat the synthetic example. The helper checks the test cluster’s name, data directory, port and major version before executing. It substitutes an in-memory dummy row source for the operator table in the first SELECT. No customer table is read.

```powershell
uv run --locked git rev-parse --short HEAD
uv run --locked python --version
$p=Join-Path $env:LOCALAPPDATA 'TaskBot/phase1-pg18/verification/plans-20261125-db5e95a'
uv run --locked powershell -NoProfile -File (Join-Path $p 'fixture.ps1')
```

```text
DB 127.0.0.1:55432 postgres
cluster=taskbot_phase1 transaction_read_only=on
ordered=old_month_at_5, customer_3, customer_4, customer_5, customer_6, customer_1, customer_2, wait_today
```

To repeat this on another machine, feed the first saved SELECT a dummy row source with the following labels. “Old month” means the day before the first of this month. All entries except `outside` use a synthetic key with the matching prefix. Set the two sale times to NULL and the numeric status code to 0. Print only the ordered labels. The private launcher and the owner’s SQL reference files are local to this checkout.

| Label | Description | Updated | KUOTA / MAX_KUOTA |
| --- | --- | --- | --- |
| customer_1, customer_2 | Completed | Yesterday | 1 / 4 and 1 / 5, respectively |
| customer_3 | Sellable stock unavailable | Yesterday | 0 / 0 |
| customer_4, customer_5, customer_6 | Empty string | Two days ago | 0 / 1, 0 / 2 and 0 / 3 |
| old_month_at_5, old_month_at_6 | Max kuota reached | Old month | 5 / 9 and 6 / 9 |
| wait_today | Sellable stock unavailable | Today | 0 / 0 |
| outside | Empty string | Two days ago | 0 / 0 |
| invalid | Consumer not registered | Two days ago | 0 / 0 |

Live schema inspection, index benchmarking, migration and production preview were **NOT RUN**. They belong to the proposed phases.

This is the original evidence from revision `db5e95a`, kept as it was recorded. For this review, the agent read `fixture.ps1` and `fixture.py` to confirm their safety checks (F140) and did **not** run them again. Revision `741166c` has no change under `src/` since `db5e95a` (`git log --oneline db5e95a..HEAD -- src main.py` prints nothing).

## Open items

- Review the [DB1 examples](../activities/2026-11-26-db1-owner-decisions.md).
- **UNVERIFIED:** whether the live schema matches the export (F122). Check it with a schema-only export compared with `db_query/schema backup.sql`.
- **PARTIAL:** the development machine and local test database clocks were checked in [DB1](../activities/2026-11-26-db1-owner-decisions.md). The operational machine and its database session remain unverified (F141, Q9). Check with `Get-TimeZone` and `SHOW TimeZone;`.
- **PARTIAL:** the dummy example repeats from a clean clone with a new server on the same PC ([2026-12-24](../activities/2026-12-24-queue-adoption-rehearsal.md#the-replay)). Another machine remains unverified (F140).
- **Before any adoption of the normalized schema:** its undo loses later sales (F837) and the queue does not read it (F838). [What is missing](../activities/2026-12-24-queue-adoption-rehearsal.md#what-an-adoption-still-needs)
- Review the November 28 operator results for the remaining DB6 ordering and outcome checks. [November 28 operator results](../activities/2026-11-28-db2-db6-operator-comparison.md) · [DB6 open acceptance items](../activities/2026-11-27-db6-daily-input-rehearsal.md#open-acceptance-items)
