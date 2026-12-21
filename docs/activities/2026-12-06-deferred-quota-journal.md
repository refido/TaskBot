# Deferred quota journal groundwork

## Progress

- Forge baseline is `f21e6ce`. The storage milestone is `8003532` and the
  run and recovery milestone is `2e2029d` on `refido/rekap-w2-journal`.
- The default-off switch is `TASKBOT_QUOTA_DEFERRED_EVENTS=0`. The account
  workflow still stops at an unconfirmed sale. Subsequent phases own the
  evidence decision, report and batch corrections, and continuation.
- Focused verification, comparisons and the switch-off golden replay are
  recorded below.
- Codex reached its usage limit at 17:10 WIB on 2026-12-05 while the
  candidate default suite was running. Claude Sonnet 5.5 took over in the
  same worktree, reran that suite at `89ac3fe` and completed the comparison.
  No implementation change was needed. The PostgreSQL cluster was off
  when Codex started and was already stopped at handover.
- Review R2 approved `5c2239f` with three should-fix items and nits.
  Claude Sonnet 5.5 addressed them in `316b1bb` (code and tests) and the
  following documentation commit. See "Review R2 follow-up" below. The
  PostgreSQL cluster was not used for this follow-up.

## F542 — VERIFIED — The deferred checkpoint survives interruption

`QuotaJournal` migrates the SQLite schema in one transaction under the existing
per-destination writer lease. A partial unique index permits one open
checkpoint and excludes explicitly deferred events. Deferral commits the
event flag before releasing the in-memory active checkpoint. The journal
keeps the existing reader states of open, ready and confirmed. A process
that reopens the journal starts with an empty set of run-owned deferrals.

`test_crash_between_durable_deferral_and_active_pointer_clear` interrupts the
pointer assignment and reopens the journal. It observes the deferred ID and
the open reader state, then verifies that another attempt cannot start.
`test_sqlite_enforces_one_nondeferred_open_checkpoint` verifies the
uniqueness invariant in both SQLite schemas.

## F543 — VERIFIED — The syncer checks the run's documented holds

`DatabaseReportSyncer.defer` accepts the current attempt after the reporter
has persisted its unconfirmed row. The report's finalization callback
compares the exact expected unresolved IDs and the exact durable deferral
IDs. The next-customer callback repeats that check before opening a new
checkpoint. A customer with a deferred attempt cannot start another
attempt under the same journal.

`test_deferred_report_syncer.py` verifies two expected holds, an extra hold,
a missing hold, same-customer fencing and the API claim probe. With either
switch setting, a later run cannot bypass the existing holds. The claim
probe leaves that operator's run queued. Other operators have separate
destinations and writer leases.

## F544 — VERIFIED — Legacy replay and lease contention

`tests/fixtures/quota/legacy.sqlite3` was written by `QuotaJournal.begin`
at `f21e6ce` using synthetic data. The replay test opens a fresh copy for
each switch setting, observes the original open state, records a confirmed
outcome, and drains the same event. Simply opening and closing the file
with the switch off preserves its bytes. The lease contention test verifies
that another writer cannot open the same destination to migrate it.

## F545 — VERIFIED — Explicit resolution replays the original delivery

`resolve_deferred` takes the journal event ID and an explicit verified sale
timestamp or `None` for no sale. The recovery helper shares the manual
receipt time validation. For a confirmed sale, it persists the outcome
locally before sending that event through the existing receipt writer. A
delivery retry with the same outcome keeps the event ID and timestamp. A
conflicting outcome is rejected. A no-sale outcome removes the selected
open event without touching PostgreSQL. The list of deferred IDs includes
recorded outcomes that still need delivery. The operator remains fenced
until the writer acknowledges delivery or the open deferrals are cleared.

The PostgreSQL contract interrupts the acknowledgement after the writer
commits. A fresh syncer retries the same event and observes exactly one
receipt and one increment. It verifies that a different held event
remained open and that resolving it as no sale leaves its database state
untouched. The recovery CLI's prompts, action dispatch and exit codes keep
their existing paths.

## F546 — VERIFIED — Switch-off golden master matches

The switch-off golden master passed all seven scenario pairs, 56 raw
business-file comparisons, both operator tables, and diagnostic signature
checks. The legacy journal fixture also preserved its bytes when opened
with the switch off.

The PostgreSQL comparison was 166 passing IDs on Forge and 167 on the
candidate. The six modules were quota receipts (5 to 6), API app store
(25), operator customer views (10), API HTTP (66), DB1 customer queues (2),
and deduplication (58). JUnit comparisons found one new passing receipt
test. Existing IDs and statuses matched across all six modules.

The default Forge run finished with 1,938 passed, 108 skipped, and one
failure in the shadow duplicate-mask case. The `earlier_explained` count
was 2 where the test expected 1. A focused replay of the same test passed
on both Forge and the candidate. The candidate run at `89ac3fe` finished
with 1,949 passed, 109 skipped and no failures. `compare_junit` found no
new failures and no vanished IDs. It found 11 added IDs, which are the new
tests. The new opt-in PostgreSQL receipt test is the one new skip in the
default suite; it passed in the PostgreSQL run above. The Forge
duplicate-mask failure passed on the candidate, which matches its passing
focused replay on both revisions. That makes it an intermittent baseline
failure, not a change caused by this branch.

## Verification commands

All test invocations used `PYTHON_DOTENV_DISABLED=1`, scratch profile and
pytest directories, and the installed Playwright browsers. I unpacked
`git archive f21e6ce` under this worktree's ignored `.venv` directory for
the Forge baseline. Both revisions used the same Python and lockfile.

```powershell
uv sync --locked
uv run --locked python -m pytest --basetemp "$scratch/default" --junitxml "$scratch/default.xml"
uv run --locked python -m scripts.compare_junit "$scratch/base-default.xml" "$scratch/tip-default.xml"
uv run --locked python -m pytest -q tests/unit/test_deferred_quota_journal.py tests/unit/test_deferred_report_syncer.py tests/unit/test_database_report_syncer.py tests/contract/test_quota_crash_recovery.py tests/contract/test_recovery_review.py tests/contract/test_deduplication_journals.py --basetemp "$scratch/focused-verified"
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm exec --offline -- markdownlint-cli2 docs/guides/how-to-use-taskbot.md docs/activities/2026-12-06-deferred-quota-journal.md docs/plans/2026-11-23-findings.md
```

The direct `uv run --locked pytest` baseline attempt failed at collection
because the console entry point did not put the repository on `sys.path`.
`python -m pytest` uses the repository as the import root. The focused
command passed 105 tests. Both Ruff commands, mypy and Markdown lint passed.

For PostgreSQL, the guarded local launcher invoked the existing
`tests/harness/postgres_contracts.py` harness and the opt-in deduplication
module for each revision.

```powershell
& .venv/w2_pg.ps1 base contracts base-pg
& .venv/w2_pg.ps1 tip contracts tip-pg
& .venv/w2_pg.ps1 base dedup base-dedup2
& .venv/w2_pg.ps1 tip dedup tip-dedup
& .venv/w2_pg.ps1 tip golden golden-w2-final
& .venv/w2_pg.ps1 tip http tip-http-retry
```

The launcher is local evidence under `.venv`. It verified PostgreSQL 18
cluster `taskbot_phase1`, the resolved data directory, and
`127.0.0.1:55432`. For each database connection it checked and printed
the destination. The existing harness allow-list admits the `postgres`
maintenance database and disposable names matching
`taskbot_quota_test_[0-9a-f]{8,12}`. The worker started the originally
stopped cluster detached. The first candidate HTTP contract run had one
loopback PostgreSQL connection timeout. The verification above includes a
passing HTTP retry on a new disposable database. The first golden launcher
attempt imported the working-tree shop fixture ahead of the archived
fixture. Clearing the launcher's cached imports allowed the harness to
use its own staged fixture. After verification, `pg_ctl -m fast -w stop`
exited 0, `pg_ctl status` returned 3 and `pg_isready` returned 2.

## Test-first and mutation evidence

The journal tests initially failed on the missing constructor option
(five failures). The syncer tests failed on the missing defer operation
(three failures). The opt-in receipt suite initially passed its five
existing cases and failed the new case on the missing resolution operation.
The focused receipt suite passed all six cases after implementation.

The recovery contract also caught two PostgreSQL mutations independently.
Replacing the durable delivery ID with a fresh UUID incremented the quota
twice on retry. Disabling the recorded-outcome guard let the caller submit
a conflicting no-sale outcome.

Each mutation ran separately against a scratch copy of the source. The
test suite rejected clearing the active pointer before SQLite commit,
bypassing the lease, bypassing the switch, accepting an inherited hold,
replacing the active confirmed checkpoint, allowing the same customer to
start again, dropping either storage invariant, and retaining the old
index after migration. The syncer tests rejected accepting extra or
missing holds, skipping the next-customer check, deferring an unreported
attempt and claiming a fenced operator. The index mutations initially
survived without a direct database assertion. The new SQLite constraint
test killed all three index mutations.

## Review R2 follow-up

Review R2 found that a failed delivery inside `resolve_deferred` left the
journal and the syncer with different hold sets. The run still failed
closed, but the error named a valid hold as having no recorded outcome.
Four guards also survived the reviewer's mutations.

`QuotaJournal.require_exact_holds` is now the only hold-set check. The
journal's between-customer path passes the journal's own deferrals, and
the syncer's finalization passes the deferrals the report documented and
the awaiting hold. The two sets stay separate on purpose. The journal's
set also includes deferrals made outside the syncer, and the syncer must
reject those. Both sets now drop an event only once its row is gone. A
recorded sale stays a hold until its delivery commits.

The check first rejects any deferred row whose outcome is pending
delivery. The error names that event and asks for a retry with the same
outcome. It then compares the exact open set and the exact deferred set.
On a mismatch it names the first open event that is not a documented
hold. `deliver_deferred` now refuses to run with the switch off, like
`deferred_item`.

New tests:

- `test_stray_undeferred_checkpoint_cannot_pass_finalization`
- `test_hold_deferred_without_the_report_callback_cannot_pass_finalization`
- `test_failed_deferred_delivery_names_the_pending_event`
- `test_resolve_retry_with_a_different_time_conflicts`
- `test_between_customers_rejects_a_run_hold_that_lost_its_deferral`
- `test_deferred_delivery_requires_the_switch`

Before the fix, the stray-checkpoint, pending-delivery and switch tests
failed. The stray-checkpoint test failed because the error named the
valid hold. The other three new tests passed on `5c2239f`; they pin
guards that already existed but no test covered. Each mutation below ran
in place against the six focused modules. `git checkout` restored the
source after each run.

| Mutation | Result | Killing tests |
| --- | --- | --- |
| Drop the open-set comparison (R2 M2) | killed | stray checkpoint; legacy replay with the switch on |
| Drop the deferred-set comparison (R2 M1 and M4) | killed | hold deferred without the report callback; run hold that lost its deferral |
| Drop the pending-delivery check | killed | failed deferred delivery |
| Name the first open event instead of the stray one | killed | stray checkpoint |
| Skip the replay-time comparison (R2 M5) | killed | resolve retry with a different time |
| Let `deliver_deferred` skip the switch check | killed | deferred delivery requires the switch |
| Drop a recorded sale from the journal's set before delivery | survived, equivalent | none |

The last mutation is equivalent. Whenever such a row exists, the
pending-delivery check raises before either set comparison runs.

### Rolling back after enabling the switch

Once the switch has been 1, the journal file is migrated. Code from
before W2 cannot rebuild its single-open-event index over two deferred
open rows. It fails with an SQLite integrity error that its lease probe
does not catch, so the operator stays blocked. Before rolling back to that
code, set the switch to 0 and settle every deferred event with the quota
recovery command until `list` shows no events for each operator. The
owner guide says the same.

### R2 verification

```powershell
uv run --locked python -m pytest -q tests/unit/test_deferred_quota_journal.py tests/unit/test_deferred_report_syncer.py tests/unit/test_database_report_syncer.py tests/contract/test_quota_crash_recovery.py tests/contract/test_recovery_review.py tests/contract/test_deduplication_journals.py --basetemp "$scratch/r2-green"
uv run --locked python "$scratch/r2_mutate.py" "$scratch/r2-mut"
uv run --locked python -m pytest --basetemp "$scratch/r2-default-tmp" --junitxml "$scratch/r2-default.xml"
uv run --locked python -m scripts.compare_junit "$scratch/tip-default.xml" "$scratch/r2-default.xml"
```

The focused modules passed 111 tests. The red run before the fix had 3
failures and 13 passes in the two deferred modules.

The full default suite at `316b1bb` had 1,954 passed, 109 skipped and
1 failed. Compared with the earlier candidate run at `89ac3fe`, it added
the six new IDs, removed none and skipped none newly. The one failure is
the Rekap shadow case `duplicate_mask-completed-match`
(`earlier_explained` was 2 where the test expected 1). The same failure
appears in the Forge baseline run. Run alone five times, it failed four
times on this branch and five times on the archived Forge `f21e6ce`
tree. This branch does not change the shadow code or its tests. The
failure is a pre-existing intermittent Forge failure, which seems to
depend on timing.

Ruff format check, Ruff lint, mypy (368 files) and Markdown lint on the
changed documents passed.
