# E2 · Re-record the Phase 1 golden-master archives on the new import paths

Branch `refido/golden-rerecord`, based on local `forge` at `c8a2b21`. Agent
D (Opus, high effort), under DEC-070. Nothing here contacted the real shop:
every run used the loopback dummy shop, synthetic records and the test cluster
on `127.0.0.1:55432`.

- **What is true now.** `tests/harness/replay_external.py` replays
  `acceptedgold-c3305501`, `acceptedcrash-c3305501` and `workers-f54735a0`.
  These are copies of the 2026-11-23 archives in which only the import lines
  changed ([F689](#f689--verified--the-new-archives-differ-from-the-old-ones-only-in-their-import-lines)).
  `tests/harness/old_path_aliases.py`, its staging and its five unit tests are
  gone.
- **Equivalence.** With the helper still in place, all 22 replay runs (every
  mode and case) gave the same business outputs on the old and the new archives,
  on the reference side and on the current side
  ([F690](#f690--verified--every-replay-mode-gives-the-same-business-outputs-on-the-old-and-new-archives)).
  Without the helper, the same 22 runs gave the same results, and mutation M5
  still fails the golden master
  ([F691](#f691--verified--without-the-alias-helper-the-replay-modes-still-pass-and-a-business-mutation-still-fails)).
- **One design change from the plain path swap.** The golden master runs the
  same `entry.py` and `faults.py` against the archived reference tree, which has
  only the old paths. Those imports now choose by revision: the reference tree
  imports its own old modules, and every other revision imports the new ones
  ([F688](#f688--verified--the-archived-reference-tree-has-only-the-old-import-paths)).
  The coordinator chose this (option A).
- **Rollback.** The old archives are unchanged, byte for byte. See
  [Rollback](#rollback).
- **Pre-existing failure, not caused by E2.** The archived `routes -Case
  unclear` replay has failed since DEC-053, the same way on the old and the new
  archives ([F692](#f692--verified--the-archived-unclear-route-replay-has-failed-since-dec-053)).

## Archives

All live in `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification`.

| Old (rollback, unchanged) | New | Changed files | Files in tree |
| --- | --- | --- | --- |
| `acceptedgold-37984ff0` | `acceptedgold-c3305501` | `entry.py`, `faults.py` | 715 |
| `acceptedcrash-45a12f05` | `acceptedcrash-c3305501` | `entry.py`, `faults.py` | 260 |
| `workers-53009644` | `workers-f54735a0` | `observe.py` | 3165 |

**Naming.** The old suffixes are not content hashes. SHA-256, SHA-1, MD5 and
BLAKE2b over each archive file and over the concatenated scripts matched none
of them; they look like random 8-hex tokens. Each new suffix is the first 8 hex
digits of the SHA-256 of the archive's changed scripts, concatenated in name
order. The gold and crash copies get the same suffix because their changed
files are byte-identical, as they were in the old archives.

## Inventory

The harness stages these archive files: from the gold archive `entry.py`,
`faults.py`, `matrix.py`, `series.py`, `shop.py`, `routes.py`, `goldens.py`,
`verify-raw.py`, `sample_memory.py` and the `reference` tree; from the crash
archive only `crashes.py`; from the workers archive `shop.py`, `observe.py` and
`verify-workers.py`.

| File | Staged | Old imports | Action |
| --- | --- | --- | --- |
| gold `entry.py` | Yes | 10 lines, 10 modules | Re-recorded |
| gold `faults.py` | Yes | 2 lines | Re-recorded |
| crash `entry.py`, `faults.py` | No (same bytes as gold) | Same as gold | Re-recorded for consistency |
| crash `crashes.py` | Yes | None | Unchanged |
| workers `observe.py` | Yes | 1 line | Re-recorded |
| workers `entry.py`, `final-entry.py` | No | 6 lines each | Unchanged: historical copies |
| workers `current-main.py`, `reference-main.py` | No | 11 lines each | Unchanged: copies of the old `main.py` |
| workers `last_faults.py` | No | 2 lines | Unchanged: historical copy |

Each old name maps to the module the R10 alias table named:

| Old module | New module |
| --- | --- |
| `src.orchestration.transaction_processor` | `src.business_workflow.customer_transaction.transaction_processor` |
| `src.application.services.puzzle_service` | `src.puzzle_solving.puzzle_solving_service` |
| `src.application.dto.run_context` | `src.shared.run_context` |
| `src.web.reporter` | `src.reporting.transaction_report_coordinator` |
| `src.infrastructure.reporting.analytics` | `src.reporting.run_summaries.analytics` |
| `src.infrastructure.reporting.file_writer` | `src.reporting.report_files.file_writer` |
| `src.infrastructure.database.operator_store` | `src.database.operator_quota_store.operator_store` |
| `src.infrastructure.database.report_syncer` | `src.database.quota_delivery.report_syncer` |
| `src.infrastructure.database.quota_journal` | `src.database.quota_delivery.quota_journal` |
| `src.infrastructure.database.recover_quota` | `src.database.quota_delivery.recover_quota` |

Every new module imports on `c8a2b21` and has the attributes the scripts patch:
`now_iso`, `recovery_directory`, `datetime` in `analytics`,
`_get_puzzle_service`, `_append_to_jsonl`, `append_row` and
`upsert_report_payload`.

## F688 · VERIFIED · The archived reference tree has only the old import paths

The golden master (`goldens.py`) runs each of its seven cases twice through the
same staged `entry.py`: once with `Q_REVISION=reference` against
`acceptedgold-*/reference`, the 2026-11-23 source, and once against the current
tree. That reference tree has `src/orchestration` and `src/web`, and none of the
ten new modules. With a plain path swap, every reference run would fail with
`ModuleNotFoundError`. Every other mode runs only `Q_REVISION=current`.

Under R10's helper, the reference side already imported its own old files: the
helper aliased a name only when the staged tree lacked it. The re-record keeps
that. In `entry.py` the six top-level imports, and in `faults.py` the two
imports inside `install`, become one block: `if
os.environ.get("Q_REVISION")=="reference":` keeps the old lines, and the `else:`
branch holds the new ones. The four imports already inside entry.py's
`Q_REVISION=="current"` block, and the one in the current-only workers
`observe.py`, are replaced by their new paths. No alias is involved anywhere.

## F689 · VERIFIED · The new archives differ from the old ones only in their import lines

The new folders were made with `shutil.copytree` from the old ones, and then
the edited bytes were written: CRLF line ends and the UTF-8 byte-order marks
were kept. The script stopped on any changed line that was not a `from src.`
import, the `if` line or `else:`. A SHA-256 of every file, taken before and
after, shows:

- Old archives: identical before the copy and after every run of this task
  (715, 260 and 3165 files).
- New archives against old: only `entry.py` and `faults.py` (gold, crash) and
  `observe.py` (workers) differ.

Per-file diff (the gold and crash files are identical):

```diff
--- acceptedgold-37984ff0/entry.py
+++ acceptedgold-c3305501/entry.py
@@ -47,6 +47,14 @@
-from src.orchestration.transaction_processor import TransactionProcessor
-from src.application.services.puzzle_service import PuzzleSolveOutcome
-from src.application.dto.run_context import RunContext
-from src.web import reporter
-from src.infrastructure.reporting import analytics
-from src.infrastructure.database import operator_store
+if os.environ.get("Q_REVISION")=="reference":
+    from src.orchestration.transaction_processor import TransactionProcessor
+    from src.application.services.puzzle_service import PuzzleSolveOutcome
+    from src.application.dto.run_context import RunContext
+    from src.web import reporter
+    from src.infrastructure.reporting import analytics
+    from src.infrastructure.database import operator_store
+else:
+    from src.business_workflow.customer_transaction.transaction_processor import TransactionProcessor
+    from src.puzzle_solving.puzzle_solving_service import PuzzleSolveOutcome
+    from src.shared.run_context import RunContext
+    from src.reporting import transaction_report_coordinator as reporter
+    from src.reporting.run_summaries import analytics
+    from src.database.operator_quota_store import operator_store
@@ -79 +87 @@
-    from src.infrastructure.database import report_syncer as delivery
+    from src.database.quota_delivery import report_syncer as delivery
@@ -82,2 +90,2 @@
-    from src.infrastructure.database.quota_journal import QuotaJournal
-    from src.infrastructure.database.operator_store import OperatorDatabaseManager as DB
+    from src.database.quota_delivery.quota_journal import QuotaJournal
+    from src.database.operator_quota_store.operator_store import OperatorDatabaseManager as DB
@@ -97 +105 @@
-        from src.infrastructure.database.recover_quota import main as recover
+        from src.database.quota_delivery.recover_quota import main as recover
--- acceptedgold-37984ff0/faults.py
+++ acceptedgold-c3305501/faults.py
@@ -7,2 +7,6 @@
-    from src.infrastructure.reporting.file_writer import FileWriter
-    from src.infrastructure.database.operator_store import OperatorDatabaseManager as DB
+    if os.environ.get("Q_REVISION")=="reference":
+        from src.infrastructure.reporting.file_writer import FileWriter
+        from src.infrastructure.database.operator_store import OperatorDatabaseManager as DB
+    else:
+        from src.reporting.report_files.file_writer import FileWriter
+        from src.database.operator_quota_store.operator_store import OperatorDatabaseManager as DB
--- workers-53009644/observe.py
+++ workers-f54735a0/observe.py
@@ -34 +34 @@
-    from src.infrastructure.reporting.file_writer import FileWriter
+    from src.reporting.report_files.file_writer import FileWriter
```

None of the harness's staging anchors (`replace` in `replay_external.py`) falls
on a changed line, so every staging patch still applies exactly once.

## F690 · VERIFIED · Every replay mode gives the same business outputs on the old and new archives

All 22 runs ran twice on the same tree with the helper in place: on `c8a2b21`
with the old archives (`old-aliases`), then on `2f662c8`, which changes only the
archive names and the output guard (`new-aliases`).

**How the outputs were compared.** A script outside the repository paired the
runs of each mode by their order in `goldens.json` or `paired.json`. It
replaced run IDs, the shop port, database-name suffixes, the output root and the
64-hex journal key, then compared every file of every pass. SQLite files were
compared by their rows. The staged scripts and the archived trees were left
out. Files were sorted into classes:

- **Business:** reports, database snapshots, ledgers, journals, exit codes and
  results. They must be equal.
- **Log:** `application.log`, `application.jsonl`, `database_events.jsonl`,
  `process.log` and the console. These are equal once wall-clock values are
  removed: timestamps, durations, process and thread IDs, and loguru's
  per-record `time`, `elapsed`, `process` and `thread` fields. The two JSONL
  logs were also checked by the harness's own diagnostic signature.

The console output of each mode was compared after run-ID normalization.

| Mode and case | Exit old / new | Business files | Differences found and class |
| --- | --- | --- | --- |
| `golden` (7 reference + 7 current runs) | 0 / 0 | Equal | Logs only. Console lines equal (PASS, 7 RAW PASS, the DB recovery `[2, 0, 1] -> [3, 1, 0]`, 14 dropped) |
| `paired` | 0 / 0 | Equal | Event IDs in the receipts table (a) |
| `month` | 0 / 0 | Equal | (a) |
| `postgres` | 0 / 0 | Does not stage an archive | Console differs only in pytest timings |
| `routes` `type_nib`, `consent_nib`, `both_nib`, `both_update` | 0 / 0 | Equal | (a) |
| `routes` `close`, `stock` | 0 / 0 | Equal | None beyond logs |
| `routes` `unclear` | 1 / 1 | Equal | (a) in the journal; same assertion on both sides ([F692](#f692--verified--the-archived-unclear-route-replay-has-failed-since-dec-053)) |
| `persistence` `jsonl`, `permanent`, `db_once`, `db_always` | 0 / 0 | Equal | (a) |
| `recovery` `after_confirm`, `after_commit`, `remote_only`, `after_begin` | 0 / 0 | Equal | (a) in database snapshots and journals |
| `recovery` `journal_order` | 0 / 0 | Equal | (a) and (b) in `commit-order.json` |
| `workers` `operator_01_first`, `operator_02_first` | 0 / 0 | Equal per operator | (c) in `ledger.json`, `scheduler.jsonl` and `archived-worker-verification.json` |

Classes of difference, none of them business:

- **(a) Random event IDs.** `quota_journal.py` makes each event ID with
  `uuid.uuid4()`; `tests/harness/evidence.py` checks only that it is a
  version-4 UUID. Once each such ID is replaced, and receipt rows ordered by
  `event_id` are re-sorted, every file is equal.
- **(b) PostgreSQL transaction IDs.** `commit-order.json` holds
  `(event_id, xmin)`. `xmin` is the cluster's global counter. On both sides,
  every trial commits journal events 1 then 2 in consecutive transactions.
- **(c) Worker thread interleaving.** Which worker reaches the sale-append gate
  first varies from trial to trial on each side. On the old side,
  `operator_01_first` arrived 01-02, then 02-01, then 02-01. The controlled
  order, release and append, is the same on every trial. The shop ledgers hold
  the same events and receipts, and each operator's own sequence is equal; only
  the interleaving of the two operators differs. The verification file records
  the byte offset at which two passes' logs first differ, which falls inside a
  timestamp.
- **Staged scripts and traceback lines.** The staged `entry.py`, `faults.py` and
  `observe.py` differ by design. Tracebacks from the deliberate faults name
  `entry.py` and `faults.py` lines that moved by 8 and 4 lines.

**Noise floor.** Two old-archive `paired` runs of the same code (`paired-2`
and `paired-3`) show exactly classes (a) and logs. The difference classes
between old and new are therefore run-to-run variation plus the intended
script change.

**The comparison is sensitive.** Applied to the clean current pass of the old
golden run and of the mutation run in
[F691](#f691--verified--without-the-alias-helper-the-replay-modes-still-pass-and-a-business-mutation-still-fails),
it reports `items.csv`, `items.jsonl` and `items_snapshot.json` as business
differences.

## F691 · VERIFIED · Without the alias helper the replay modes still pass and a business mutation still fails

Commit `643cb93` deletes `tests/harness/old_path_aliases.py` and
`tests/unit/test_old_path_aliases.py`. It also removes the helper's staging and
its `install` patch from `replay_external.py`, and its mypy strict-list entry.
Against the version before R10 added the helper (`b9d7804^`),
`replay_external.py` now differs only in the archive names and the output
guard.

- **All 22 runs again (`new-noaliases`).** The task required golden, crash,
  recovery and workers; all modes ran. 21 exit 0, and `routes unclear` exits 1
  as before (F692). Compared with `old-aliases`, every mode shows the same
  classes as in F690 and no business difference. The staged folder no longer
  holds `old_path_aliases.py`.
- **Mutation M5** (`FileWriter.public_row_payload` writes `jenis_pengguna` as
  `mutated`), golden mode on the new archives without the helper: exit 1 at the
  first pair, `AssertionError: ('clean', ['operators/operator_01/items.csv',
  'operators/operator_01/items.jsonl',
  'operators/operator_01/items_snapshot.json'])`. That is the same failure R10
  recorded in F682. The file was restored and `git status` showed no change
  under `src/`.
- **Output guard, test-first.** `PROTECTED` now also lists the old archive IDs
  as `OLD_ARCHIVES`, so replay output can never land inside the rollback copies.
  The new `tests/unit/test_replay_external_archives.py` failed first with
  `AssertionError: WindowsPath('C:/phase1/verification/acceptedgold-37984ff0')`
  and passed after the change. Mutation G1, dropping `workers-53009644` from
  `OLD_ARCHIVES`, fails it with that archive's path (killed).
- **Full suite.** Compared by test ID with `forge` `c8a2b21`, the suite
  changes only by the 5 removed alias cases and the 2 new guard cases; nothing
  else changed status ([Verification](#verification)).

## F692 · VERIFIED · The archived unclear-route replay has failed since DEC-053

**Status, 2026-12-09: fixed in `73c6e2d` under
[DEC-072](../plans/2026-11-23-decisions.md).** The replay now expects the
DEC-053 outcome, and `routes unclear` passes. The text below, and the other
`unclear` results in this note, describe the state before that commit.

`replay_external.ps1 -Mode routes -Case unclear` fails on `c8a2b21` with the
old archives and the helper. It fails the same way on the new archives, with and
without the helper, and the run's business files are equal across all three.
The assertion is in tracked code: `patch_route_cases` in `replay_external.py`
adds `assert code == 0 and detail["run"] == "completed_with_errors"` for
`unclear`. Since the DEC-053 safety fixes, that case ends the operator as
`needs_review`: an error row marked `sale_unconfirmed`, one open journal event,
and aggregate run `failed`.

F492 updated only the tracked harness (`tests/harness/evidence.py`, run through
`run.ps1 -Case unclear`), and its gates did not include this archive replay. The
expectation in `patch_route_cases` is stale; E2 did not cause it and does not
change it. Updating it to the DEC-053 outcome is a separate test change for the
owner to approve.

## Rollback

The old archives import only old paths, so they need the helper back. Revert
both commits, newest first:

```powershell
git revert 643cb93 2f662c8
```

This restores the helper, its staging, its five tests, its mypy entry and the
old names in `tests/harness/replay_external.py`:

```python
ARCHIVE = "acceptedgold-37984ff0"
CRASH_ARCHIVE = "acceptedcrash-45a12f05"
WORKER_ARCHIVE = "workers-53009644"
```

The new archive folders can then stay or be deleted; nothing else refers to
them.

## Test mapping

| File | Case | Before → after | Reason |
| --- | --- | --- | --- |
| `tests/unit/test_old_path_aliases.py` | 5 cases | Removed | They guarded the helper only; DEC-070 retires the helper |
| `tests/unit/test_replay_external_archives.py` | 2 new cases | New | Replay output is refused inside every archive, old and new (F691) |

## Candidates kept

| Candidate | Why kept |
| --- | --- |
| Old archives `acceptedgold-37984ff0`, `acceptedcrash-45a12f05`, `workers-53009644` | Rollback and comparison reference; protected by `OLD_ARCHIVES` |
| The unstaged old-path imports in the workers archive (`entry.py`, `final-entry.py`, `current-main.py`, `reference-main.py`, `last_faults.py`) | Historical copies the harness never stages; the coordinator asked to keep them byte-identical |
| The `nik_parser.py` copy for the staged reference tree in `stage_archive` | The archived reference source still imports the root module |
| The stale `unclear` expectation in `patch_route_cases` | Pre-existing; changing a test expectation needs owner review (F692) |
| Old paths and archive IDs in older activity notes and handoffs | Historical notes stay as written. No guide or plan body names the old archive IDs or the helper; only the decisions log does, which the coordinator owns |

## Verification

Commands from the project root in Windows PowerShell 5.1, with
`PYTHON_DOTENV_DISABLED=1` and
`PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`. The
evidence folder is `golden-rerecord-e2-20261209` under
`%LOCALAPPDATA%\TaskBot\phase1-pg18\verification`:

- `rerecord\`: per-file diffs, `manifest.json`, and file hashes before and
  after;
- `old-aliases\`, `new-aliases\`, `new-noaliases\`: one folder per run, with
  console logs and `summary.tsv`;
- `compare-old-vs-new.txt` and `compare-old-vs-noaliases.txt`;
- `suite\`: both JUnit files and suite logs;
- `tools\`: the scripts that made the new archives (`rerecord.py`), ran the
  modes (`run-modes.ps1`) and compared them (`compare-all.sh`,
  `compare_runs.py`, `commit_order.py`, `ledger_order.py`).

Each run:

```powershell
& ./tests/harness/replay_external.ps1 -Mode <mode> [-Case <case>] -Output "$env:LOCALAPPDATA\TaskBot\phase1-pg18\verification\golden-rerecord-e2-20261209\<label>\<mode>[-<case>]"
```

for `golden`, `paired`, `month`, `postgres`; `routes` with `type_nib`,
`consent_nib`, `both_nib`, `close`, `both_update`, `unclear`, `stock`;
`persistence` with `jsonl`, `permanent`, `db_once`, `db_always`; `recovery`
with `after_confirm`, `after_commit`, `journal_order`, `remote_only`,
`after_begin`; `workers` with `operator_01_first`, `operator_02_first`.

| Check | Result |
| --- | --- |
| Old archives, all runs (`c8a2b21`) | 21 exit 0; `routes unclear` exit 1 (F692). The first `paired` exit code was lost to a locked summary file; its rerun `paired-3` exits 0 |
| New archives with the helper (`2f662c8`) | 21 exit 0; `routes unclear` exit 1 |
| New archives without the helper (`643cb93`) | 21 exit 0; `routes unclear` exit 1 |
| Old against new, both with the helper | No business difference (F690) |
| Old with the helper against new without it | No business difference (F691) |
| Golden with M5, no helper | Exit 1 at pair `clean` (killed) |
| `test_replay_external_archives.py` before the guard | 1 failed, 1 passed (red) |
| Same file, plus `test_harness_websocket_isolation.py` and `test_old_path_aliases.py`, after the guard | 9 passed |
| Same file with G1 | 1 failed (killed) |
| `uv run --locked ruff format --check .` | 328 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | no issues found in 320 source files |
| Full suite, `forge` `c8a2b21` (scratch worktree) | 2954 collected: 2838 passed, 116 skipped, 0 failed, in 15:36 |
| Full suite, branch `643cb93` | 2951 collected: 2835 passed, 116 skipped, 0 failed, in 15:15 |
| `python -m scripts.compare_junit` forge → branch | 5 vanished (the `test_old_path_aliases.py` cases), 2 added (`test_replay_external_archives.py`); 0 new failures, 0 new skips, 0 changed status. 2954 − 5 + 2 = 2951 |
| `npm run --silent lint:md` | 0 issues in 149 files |

The PostgreSQL test cluster was found stopped and was started detached once.
It went through crash recovery, which the runs waited out without a restart,
and it was left running.

## Limitations

- Equivalence is shown for the dummy-shop scenarios the replay modes cover. It
  rests on the comparison classes above; log text was compared without
  wall-clock values, not byte for byte.
- `routes unclear` compares a failing run on both sides (F692), so for that
  case only the files written before the assertion are compared.
- The `postgres` mode never stages an archive; it ran on both sides as a
  control only.

## Progress

- 2026-12-09: inventory, new archives, old-against-new equivalence, helper
  removal, mutation, guard test and docs. Waits for the coordinator's merge.
