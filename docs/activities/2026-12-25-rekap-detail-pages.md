# A Rekap detail with more pages, and a stop during settlement, 2026-12-25

[Issue #26](https://github.com/refido/TaskBot/issues/26). Branch `feature/rekap-detail-pages` from `forge` `9c02a4b`.
Everything ran on loopback with synthetic records. Nothing touched the real shop, a real database, real reports or a
real dotenv file. There is no new switch, migration, dependency or owner decision.

**Status:** the part that needs no real example is built and tested. **TaskBot still reads only the first page**, so in a
real run such a sale stays held, as before. **Issue #26 stays open** for the supervised check (W09) and a real example
([Q11](../plans/2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q11--bukti-detail-rekap-lebih-dari-satu-halaman)).

## Result

| Request in #26 | State | Evidence |
| --- | --- | --- |
| Totals alone never confirm a held sale or a no-sale | Done before, checked again | [The exhaustive table test](../../tests/unit/test_rekap_settlement_table.py): a sale needs its own row, its own matching detail and a safe day. The approved policy never settles a no-sale |
| Detail pages beyond the first, with synthetic fixtures | **Rules done, not connected** | [What the pages must prove](#what-the-pages-must-prove) |
| Rehearse a stop and a restart during settlement | Done on the dummy shop | [Two new cases](#stop-and-kill-while-the-settlement-reads) |
| Release only after a supervised check | **Open** | W09: the first real held sale, compared with Rekap Penjualan by the owner |
| No unresolved case leaves the held state by itself | Holds in every test here | Both sections, and the [deliberate errors](#deliberate-errors) |

One defect was found and fixed: [F845](#f845--verified--one-customer-listed-twice-held-every-sale-of-the-check).

## What the pages must prove

[rekap_detail_pages.py](../../src/business_workflow/operator_run/rekap_detail_pages.py) takes decoded pages and returns
one transaction ID, or refuses. It sends nothing and knows no address, parameter or cursor.

| Rule | It refuses |
| --- | --- |
| The shop stated the end of the list | A list that stops early, or never ends. Reading stops as soon as the list is longer than the search result |
| No page is empty | An empty first, middle or last page |
| Every row that the exact search found for this customer on this day has exactly one listed sale, and no sale is left over | A missing page, a page that came twice, another customer, a cancelled sale, two units, a sale that appeared while reading |
| No two listed sales share a transaction ID, in any spelling | A repeated sale, or one ID for two sales |
| The rows are the same as in the day that was checked before | A sale that appeared after that check. The next session can settle |

The search result is read separately from the detail. That is what makes a gap visible.

A read that fails on a later page is an error of the whole session, like every other read: nothing is stored, not even a
hold, and the next session starts again with the first page. A run may still repeat its reading once (F807).

`gather_observation` accepts such a page reader and **no caller passes one**. The tests give both callers, the run
and the recovery command, the invented pages of the dummy shop. Then a held sale on a later page is settled once, also
in PostgreSQL, and every broken list keeps it held as `detail_pagination_unverified`.

### Before it can be connected

1. **A real example** (Q11): what a customer with more than one page looks like, and how the next page is asked for.
   The capture must first be able to open the searched customer (F829).
2. **Which row to open.** With two rows for one customer, nothing known tells them apart (F845).
3. **What the detail lists.** The rules expect the customer's sales of that one day. If the shop lists something else,
   for example older days, the rules refuse and must be reviewed.
4. **A page reader** behind the read-only guard, which lets exactly that one new parameter through. Today the guard
   refuses every other parameter. The test shows it: the dummy page asks for page 2 by itself, and the request never arrives.
5. **The shadow check first**, then the two callers, with the owner's approval.

## Stop and kill while the settlement reads

`api_hold_stop` of 24 December stops a run during a **sale**, so Rekap is not read. The tests with a killed process in
[the crash table](2026-12-23-recovery-lane.md#crash-and-restart-cases) use the recovery command. These two cases fill
the gap between them: the run's **own** settlement is reading Rekap at that moment. Both run the real API, supervisor,
worker, Firefox and PostgreSQL.

The batch is `seen`, `third`, `paged`. The page shows no result for the first and the last sale, and Rekap lists both.
The detail of `paged` says that it goes on. Each rehearsal acts when the shop gets the settlement's first detail request.

| Step | `api_settle_stop`: the owner's Stop | `api_settle_kill`: the process tree is ended |
| --- | --- | --- |
| Directly after | The settlement finishes: `seen` is sold with quota 1, `paged` stays held. The worker leaves with code 0. The other operator's queued run does not start | Nothing is decided. Both sales stay open, only `third` is counted |
| Restart | The other operator sells. The waiting run of this operator names 1 open sale | The dead run becomes `needs_review`. The other operator sells. The waiting run names 2 open sales |
| Requests to the shop for this operator after the restart | None, not even a login | None, not even a login |
| The owner answers in Recovery | `paged` gets quota 1, then the waiting run starts and sells once | Both get quota 1, then the waiting run starts and sells once |
| The rest of the batch | Finished | A new run for the killed batch finds `third` already counted, sells nothing and finishes it |

At the end the shop's own ledger has one sale per customer, and every quota is 1.

```powershell
$verification = Join-Path $env:LOCALAPPDATA "TaskBot\phase1-pg18\verification"
foreach ($case in 'api_settle_stop', 'api_settle_kill') {
    $artifact = Join-Path $verification "$case-$(Get-Date -Format yyyyMMdd-HHmmss)"
    .\tests\harness\run.ps1 -Case $case -Artifact $artifact
}
```

The stop file is the one that the launcher writes. The **Stop** button itself did not run here. The GUI ends the worker
by force when it takes too long, which is the second case.

## F845 · VERIFIED · One customer listed twice held every sale of the check

**What happened.** The reader opens a detail by the customer's masked number and name. When Rekap lists the customer
twice that day, for example after a counter sale, two rows match and the browser refuses the click with its own error.
That error ended the whole check. In a run, the comparison was recorded as `shadow_failed` and the settlement did not
start. In the recovery command, every sale of the session was held as `read_failed`.

**What it did not do.** Nothing was sold, counted or released wrongly. Every sale stayed held, so the owner had to decide
sales that Rekap could have proved. Whether it happened on the owner's PC is not known.

**Why no test saw it.** The tests with two rows for one customer used a reader without a browser, which can open any row.
The new rehearsal used a real browser.

**Fix.** The reader sees that the customer is listed twice and opens nothing. Only that sale stays held
(`search_attribution_ambiguous` in the check, `insufficient_evidence` in the settlement). The other sales are judged on
their own evidence, with unchanged rules. No reason, API field or GUI text is new.

**The browser test at midnight.** The review asked whether this test holds around 00:00 WIB. Its counter sale was first
added one minute before the test began. Just after midnight that is the day before, and then the two rows are not on one
day. Only the wait that these browser tests already have from 23:57 to 00:01:30 (F817) hid it. Now the dummy shop adds
the counter sale together with the browser sale: one hour earlier, or one hour later in the first hour of a day. An hour
is also more than the longest attempt that the settings accept (15 minutes), so the attempt never owns the second row.

| Check | Result |
| --- | --- |
| Six sale times, from 23:59:59.999999 to 01:00 over the end of a year, and noon | Both rows are always on the day of the sale, and the longest attempt owns only its own |
| The old rule at 00:00:00 and 00:00:30 | One row on each day |
| The browser test with the counter sale earlier, and later | Passes both ways, with every earlier assertion kept and the same day asserted |
| The browser test without the F845 fix | Fails, with `shadow_failed` as before |

## F836 does not change this work

[F836](2026-12-24-configurable-waits.md#f836--verified--a-late-puzzle-result-is-recorded-as-a-failed-puzzle): TaskBot
records a failed puzzle although the shop has the sale. Two characterization tests, eight cases through both callers, now
describe what the settlement does with such a sale today:

- it never settles another held sale, also not one of the **same** customer two minutes later;
- outside every attempt's time it goes unnoticed: no hold, no quota, and nothing in Recovery;
- inside another attempt's time it is unexplained, so that day's sales stay held.

So F836 cannot release a held sale. It remains a sale that TaskBot does not know, which needs its own decision.

## What this does not prove

- The dummy shop's pages are invented. They prove the rules, not that TaskBot can read the real shop.
- W09, F806 (whether the shop changes its row IDs) and the supervised pilot stay open. Nothing is released or enabled.
- The puzzle is replaced, as in the other cases. The cases were not run across midnight or the end of a month.

## Checks

All on `5f8c6b4`, the last commit with code. After it only this documentation changed.

| Check | Result |
| --- | --- |
| Whole suite (6,159 tests), in parallel parts that each have their own database | 6,155 passed, 4 skipped because this PC cannot make a symbolic link. One test needed a shorter folder, see below |
| Of these, the 3 tests of the GUI's own program against the real API: the owner's decisions and the manual correction in Recovery, and the privacy mode | Passed with a program built from this branch in its own target folder. The harness case `gui_recovery` passes too. The GUI code is unchanged |
| The dummy-shop cases `api_settle_stop`, `api_settle_kill`, `api_hold_limit`, `api_hold_stop`, `api_direct`, `api_db_settlement`, `api_input_settlement` | 7 of 7 pass |
| External golden master | 7 pairs and 56 file comparisons pass |
| ruff format, ruff check, `mypy .` (497 files), markdownlint | Clean |

**The test that needed a shorter folder.** `test_the_real_exporter_stores_one_session_in_the_private_folder` failed at
first, every time, and it fails on `forge` `9c02a4b` from the same folder too. The evidence folder of this work has a long
name, and the files of the exporter's browser profile had paths of up to 257 characters there, close to the Windows limit
of 260. From a folder with a shorter name (241 characters) the same commit passes, with the other three tests of that
file. So the cause is the folder, not this work.

### Deliberate errors

Each error was put into a private copy, one at a time, and the tests had to fail. The unchanged copy passes.

| Errors | Result |
| --- | --- |
| 11 in the rules for the pages, for example a missing end, an empty page or a left over sale accepted | 10 caught at once. The 11th got its own test and is caught now, see below |
| 5 in how the settlement uses the pages, for example a broken list that settles on its first sale | Caught |
| 2 for F845: the listed customer ends the session, or counts as proved | Caught |
| 2 for F836: such a sale gets lost, or no longer holds the day | Caught |
| 3 in the whole stack: the first page is enough, the worker claims a run beside an open sale, a customer who was sold is not skipped | Caught by the two new cases. The last one really sold twice on the dummy shop |

The error that survived first removed the check that the listed sales and the matched sales are the same. The other
rules covered it in every test but one case: a single listed sale that fits two rows which look alike.
`test_one_listed_sale_never_proves_two_rows` now has that case.
