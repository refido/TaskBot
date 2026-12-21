# Lifecycle stages 4 and 5: GUI shutdown and socket retention (W15), 2026-12-21

Task `task_977b0996109b` on branch `fix/lifecycle-stages-4-5` from local `forge`
`8d1c801`. Plan: [lifecycle stages 4 and 5](../plans/2026-12-12-plan-lifecycle.md#tahap-4--f746--pastikan-shutdown-gui-tetap-selesai-saat-terjadi-error),
audit [F746](2026-12-12-audit-lifecycle.md#f746--verified--cleanup-gui-bergantung-pada-stop-file)
and [F747](2026-12-12-audit-lifecycle.md#f747--partial--referensi-socket-bertahan-selama-sesi-shadow).
Open-work register: [W15](2026-12-21-plan-handoff-recap.md#agent-implementation), issue #27.

## Scope

- **F746.** The GUI no longer writes `finished`. Only the launcher writes it, after it
  has checked that every process it started has ended, and it says whether the stop
  was forced. Every cleanup step of the launcher runs even when one before it fails.
  A stop request that cannot be written is shown with its cause, and the backend stays
  under the GUI's control.
- **Stop timeout.** The plan's decision table keeps the GUI's outer limit of 180
  seconds and asks that the force and its check fit inside it. The launcher now gives
  the customer being sold to 170 seconds and the force with its check the last 10.
  Each limit is a moment on the monotonic clock: the time Windows takes to end the job
  counts against it, and a force that cannot be proven fails at the limit itself
  ([revision](#revision-after-review)).
  With a GUI, only the owner's force stop cuts the wait short, as before, until the GUI
  that started the launcher is gone. From then on the same limit applies, because
  nobody is left to confirm a force stop (plan stage 4, step 2).
- **F747.** Measured first, on loopback, then fixed, because the measurement proved
  the retention.
- **Not changed.** The owner's installation, `.env` files, activation and the real
  shop. No dependency, lockfile or quality-policy change. No push or GitHub write. The
  GUI's `force_tree` for launchers without a private job is unchanged.

## What was built

| Part | Entry point | Change |
| --- | --- | --- |
| Launcher | `taskbot_serve.py`, `main` and `gui_main` | `finished` holds `stopped` or `forced`; the stop file's folder is made again if removed; every limit is a deadline, the force starts `KILL_LIMIT_SECONDS` before it and must be proven by it, and the console limit counts from the Ctrl+C; the GUI's departure starts the limit; a failing log line or log close cannot block or hide the result; the named output readers share one 2-second join |
| GUI monitor | `gui/src/backend/mod.rs`, `session.rs`, `view.rs` | New state **Exited · shutdown not verified** when the launcher ended without `finished`; the stop request names its cause and keeps the backend; a stop already begun is not a failure; the launcher's stdin is a pipe the GUI holds open |
| Socket pairs | `src/web_automation/browser_session/playwright_session.py` | A pair is forgotten when either endpoint reports its close; teardown forgets all pairs without closing them; the read mode works on a snapshot |
| Harness | `tests/harness/socket_retention.py`, `tests/harness/launcher_force_timing.py`, `tests/harness/lifecycle_joint.py`, `tests/harness/joint_startup.py` | The F747 measurement, the force and deadline timing, and the plan's joint scenario below with its fail-closed startup. `process_job.launch` can give a child a pipe as stdin. All are on the strict mypy list |
| GUI rehearsal | `gui/rehearsal/fixture_startup/sitecustomize.py` | The fixture puzzle accepts the receipt route, as the main harness has since DEC-073 (F800). Its own commit |

- **How the launcher sees the GUI leave.** The GUI starts the launcher with a piped
  stdin and never writes to it. Windows closes the GUI's end when the GUI ends, however
  it ends, and the launcher's reader gets end-of-file. `uv run` passes the pipe through
  (checked: the Python child sees a FIFO and end-of-file after the parent closes it).
  Without a pipe, from an older GUI or a manual start, nothing is watched and the
  launcher waits for the owner as before. The reader uses the raw descriptor, because a
  daemon thread blocked in a buffered `sys.stdin` read can abort the interpreter's exit.
- **Mixed versions.** An older GUI with this launcher: stdin is not a pipe, so the
  launcher behaves as before, and the older GUI still writes an empty `finished` itself.
  This GUI with an older launcher: the older launcher writes an empty `finished`, which
  this GUI reads as a verified, unforced end; the force file still marks a forced stop.
- **Closing the GUI on purpose.** **Close GUI, keep backend running** still leaves the
  backend running with no limit. The limit applies only once a stop is requested, by
  another window or because a program ended.

## Stop limit from the live logs

The decision table asks to set the CLI budget from measurements. Aggregates only, from
229 run logs in the owner's `reports` folder (46,042 customers); no customer value was
printed.

- **Time per customer**, from the stage start to the recorded row: median 7.6 s, p95
  33.8 s, p99 64.3 s, p99.9 193.3 s, longest 351.1 s. 128 customers took more than
  170 s and 82 more than 180 s.
- **A stop at a random moment while an operator sells.** The chance that the current
  customer needs more than T more seconds is 7.84% for 60 s, 1.60% for 150 s,
  **0.741% for 170 s**, 0.546% for 180 s, 0.187% for 240 s and 0.045% for 300 s. Giving
  10 of the 180 seconds to the force and its check raises the chance of a forced stop
  from 0.55% to 0.74% per selling operator. That applies only to a console stop and to
  a stop after the GUI has gone. With the GUI there, the owner still decides.
- **End of a run.** From an operator's last row to its account finishing: median
  0.6 s, p95 36.3 s, longest 223.9 s. The long ones read Rekap Penjualan after a normal
  end; a graceful stop skips that comparison (`ShadowRun.after_return` on
  `STOPPED_BY_OWNER`), so it does not lengthen a stop.
- **Force and check.** About 50 ms for a worker with its browser, nine processes
  ([F799](#f799--verified--the-force-and-its-check-end-a-browser-tree-in-about-50-ms)).
  The 10 seconds kept for them are a margin.

## Socket retention measurement (F747)

`tests/harness/socket_retention.py`, five runs per scenario, five groups of 40
reconnects, loopback HTTP and WebSocket server, headless Firefox through the real
`PlaywrightSession`. Before: `8d1c801`. After: the same revision with this change in the
working tree. Median of five runs, range in brackets where it varied.

| Scenario, checkpoint | Session pairs before | Session pairs after | Routes alive in Python, before and after | Open at the server |
| --- | --- | --- | --- | --- |
| Shadow off, every checkpoint | 0 | 0 | 0 and 0 | 1, then 0 after teardown |
| Shadow on, one socket, groups 1–5 | 1 | 1 | 1 and 1 | 1 |
| Shadow on, reconnect, after 40 | 41 | 1 | 41 and 41 | 1 |
| Shadow on, reconnect, after 200 | 201 | 1 | 201 and 201 | 1 |
| Shadow on, reconnect, read mode | 0 | 0 | 202 and 202 | 0 |
| Shadow on, reconnect, teardown | 0 | 0 | 0 and 0 | 0 |
| Shadow on, reconnect without read mode, teardown | **201** | **0** | **201 and 0** | 0 |

| Read mode preparation | Before | After |
| --- | --- | --- |
| One socket | 4.04 ms (3.98–5.05) | 4.14 ms (3.81–4.39) |
| After 200 reconnects | **298.2 ms (289.4–347.4)**, 201 pairs | **2.79 ms (2.62–3.22)**, 1 pair |

- **Before.** The session's pairs grew by one per reconnect, 1 to 201, while the
  server held one connection. The read mode closed all 201 pairs, which took 298 ms
  (289–347) against 4 ms for one pair. After a session that ended without the read
  mode, the session object still held 201 routes. No network connection stayed open:
  the server counted 0 after the read mode and after teardown, and no handshake
  happened during the read mode.
- **After.** The session keeps one pair, the open one, through all 200 reconnects. The read
  mode takes 2.8 ms instead of 298 ms, still closes the open connection (0 at the
  server, no handshake during the read mode) and leaves nothing in the session. After a
  session without the read mode, nothing is left in Python. Shadow off is unchanged.
  The evidence files are `before.json` and `after.json` from the commands below; they
  hold counts and timings only and were not committed.
- **Memory and handles** of Python, the Playwright driver and Firefox stayed within the
  run-to-run spread in both versions; 200 stale routes are too small to show.
- **Playwright's own registry.** Playwright 1.57 keeps every routed socket until its
  context closes, on the driver and in its Python object registry (F796). The session
  cannot release those earlier. A context lives for one account session, and teardown
  releases them.

## Revision after review

The coordinator's review of `a7f56f5` asked for two things: deadlines that hold
exactly, and the plan's joint scenario. The review of `b0cdbf2` then found that the joint
scenario's startup could not fail closed (F803).

### Every limit is a deadline (F801)

A probe of `a7f56f5` on a fake clock, with a limit of 180 seconds, started the force at
170.2 s and reported its failure at 180.2 s. The cooperative wait slept a fixed 0.2 s
past the force moment, and `_kill_verified` gave the check a fresh 10 seconds after the
kill had returned, so the time Windows spent ending the job came on top. Now:

- `_shut_down` works with moments. The end is the earliest of the console limit, 180
  s after the GUI left and 180 s after both programs ended. The force starts
  `KILL_LIMIT_SECONDS` before the end, and every cooperative sleep is cut to the time
  left until then.
- `_kill_verified(group, until)` must prove the empty job by `until`, which is the
  end itself for a force by the limit. The time in `TerminateJobObject` counts. Each
  check sleeps at most until `until`; a last look comes at `until`, then the force has
  failed: `force-failed`, a `RuntimeError` and no `finished`.
- An owner's force keeps its own bound: 10 seconds from the force, never past the end.
- In a console, the limit counts from the Ctrl+C itself. The handler records the
  moment, because Python resumes an interrupted sleep before the loop sees the request.

The fake clock (`_Clock` in `tests/unit/test_launcher_shutdown.py`) sleeps exactly what
is asked, so the probes measure the launcher's own arithmetic. Force and failure
moments, in seconds after the stop; all nine probes fail on `a7f56f5` and pass now:

| Fake-clock case | `a7f56f5` | Now |
| --- | --- | --- |
| Console, 180 s limit, the kill returns at once | 170.2 and 180.2 | 170.0 and 180.0 |
| Console, ending the job takes 4.03 s | 170.2 and 184.23 | 170.0 and 180.0 |
| Console, ending the job takes 12 s, more than is left | 170.2 and 192.2 | 170.0 and 182.0: the call itself overran, nothing was added |
| Owner's force at 5 s, ending the job takes 4 s, with and without the console limit | 5.0 and 19.0 | 5.0 and 15.0 |
| GUI gone at 100 s, ending the job takes 4 s | 270.2 and 284.2 | 270.0 and 280.0 |
| Both programs ended at the stop, ending the job takes 4 s | 170.2 and 184.2 | 170.0 and 180.0 |
| Ctrl+C at 50.1 s, inside a poll; the force fails | failure at 234.4 | failure at 230.1 |
| Same, the job empties 1 s after a 4 s kill | `finished` = `forced` at 225.4 | at 225.1 |

In every failure case the launcher wrote `force-failed`, raised and wrote no `finished`.

What the operating system adds cannot be removed: a sleep returns a little late, and a
call into Windows that ends the job returns when it returns. `launcher_force_timing.py
--mode deadline`, 20 runs with a 3-second limit and a group that never empties, measured
it on this PC: the force started 1.2 ms after its moment (median, 0.5 to 11.8 ms) and the
failed stop ended 3.9 ms after the limit (median, 0.8 to 22.2 ms). The tests on a real
clock therefore allow 0.25 s (`_OS_SLACK`), plus one 0.2 s poll where a stop file must
first be seen. Before, they allowed 0.45 s. The browser force timing is unchanged:
51.5 ms median (51.4 to 52.5) for nine processes, the job empty every time.

### Joint scenario: the backend dies after the click (F802)

The plan's integration check asks for one combined scenario: the server dies after the
click, a new supervisor starts, the old child finishes late, and the GUI asks to stop.
One sale, no early reclaim, no overwritten status, no process left. The existing
evidence covered its parts separately:

| Evidence | Covers | Missing |
| --- | --- | --- |
| `test_new_supervisor_cannot_take_a_run_from_a_living_worker` (PostgreSQL) | Supervisor's database session killed while its child holds the receipt; a new supervisor waits; a late result is rejected | No launcher, shop, click or GUI; in one process |
| Harness `api_crash` | Worker dies after the confirmed sale; the restarted supervisor recovers once, with one sale | Supervisor and child die together; no late child, no GUI |
| GUI runs rehearsal | Real GUI code and launcher, normal stop with `finished` | No crash, no second supervisor |

`tests/harness/lifecycle_joint.py` runs them together on the isolated stack: a clean
checkout of `HEAD`, a loopback dummy shop, a new database whose name matches the test
allow-list, and two GUI sessions played with the GUI's own contract. Each starts
`uv run --locked python taskbot_serve.py --gui-control <folder>`, as
`gui/src/backend/mod.rs` does, holds the launcher's stdin pipe, writes `stop` and reads
`finished`. Each launcher runs in its own harness job, so an empty job proves that no
process is left. Every backend process starts through `tests/harness/joint_startup.py`,
copied as `sitecustomize.py`. It blocks dotenv files and loads the GUI rehearsal's
guard, which keeps the browser on loopback and solves the fixture puzzle. The child that
sells must show that the guard replaced the database connection, the browser launch,
the browser context and the puzzle. Any failure ends the process with exit 65 before
its body runs ([F803](#the-joint-scenarios-startup-fails-closed-f803)).

1. GUI A starts launcher A and queues one batch run for one synthetic customer.
2. As soon as the shop has the sale's click, supervisor A exits with code 70. Launcher
   A stops its API server and waits for the executing child, which goes on with the
   sale and is then held just before it records the run's result.
3. GUI A asks to stop. GUI B starts launcher B on the same database. Supervisor B
   takes the database lock and waits for the child's receipt.
4. After three seconds the child is released and records its result. Launcher A ends.
   GUI B asks to stop and launcher B ends.

Three of three runs passed all 19 checks on `fe584c1`, each on its own new database.
The 19th check, added with F803, counts the children that proved their guard: one in
every run. The three runs on `61ab65a` had passed the other 18 checks.

| Check | Result in every run |
| --- | --- |
| The sale | One click and one receipt at the shop. One row in the quota receipts |
| The run | Queued, running, completed. Never `needs_review`. Counts: one completed. The batch `finished` with nothing pending |
| Supervisor A's death | Seen by launcher A 0.21 s after the click (the driver looks every 0.1 s), exit code 70 |
| While B waited | B logged that the run is still held and waited. The run stayed `running` and its item `in_run`, compared before B started and twice while it waited, 3.2 s apart |
| Launcher A | Still waiting, without `finished`, while the child was held. After the child's release it ended in 0.37 to 0.61 s with `finished` = `stopped` and exit code 70. Its job was empty |
| Launcher B | Recovered nothing and claimed nothing. After the GUI's stop it ended in 0.47 to 1.00 s with `finished` = `stopped` and exit code 0. Its job was empty |
| The guard | The child that sold proved its guard before its body ran |

The checks fail on both mutants, each in a throwaway worktree:

- **Recovery ignores a held receipt**, the F743 behaviour: supervisor B did not wait.
  It sent the run to review as `worker_stopped_during_run` while the child was still
  selling, and put the customer, already sold, back to `pending` in a batch still open:
  a later run would sell again. Six checks failed.
- **`finished` written before the end is proven**, the F746 behaviour: launcher A
  claimed the end while its child still ran. Two checks failed.

The first four runs found faults in the driver, not in TaskBot: a seeded customer
emptied the batch, the receipt table does not exist before the first delivery, a
finished batch keeps no items, and `runpy` showed the guard its own path as
`sys.argv[0]`. In runs 2 and 3 the executing child therefore ran without the guard. It
opened only the loopback shop it was given, and the real puzzle code failed on the
fixture page, so that sale was recorded as unconfirmed. The browser's own background
connections were not blocked in those two runs. The guard was then loaded with
`importlib`, and a check refused a child whose puzzle the guard had not replaced. That
check was never reached when the guard failed to load (F803). In the runs on `61ab65a`
the guard did load in every child: the fixture puzzle solved each sale.

### The joint scenario's startup fails closed (F803)

The review of `b0cdbf2` ran the startup with a harmless stand-in `api_worker.py
--execute`. With `JOINT_GUARD` pointing to a missing file, or to a guard that raises, the
stand-in printed `Error in sitecustomize`, ran its body and exited 0. Python only prints
an exception raised by `sitecustomize` and runs the program anyway, so the check after
the guard's loading never ran.

The startup is now a file of its own, `tests/harness/joint_startup.py`, which the driver
copies as `sitecustomize.py`. Everything it does runs inside one `try`; any exception
ends the process with exit 65 and a message, before the program's body. In every
process it blocks opening a dotenv file and loads the guard. In the child that sells,
the database connection, the browser launch, the browser context and the puzzle must
each be a function the guard's `install` made; any other value ends the child and names
what is missing. The child then marks its proof for the driver's 19th check.

`tests/harness/test_joint_startup.py` starts a stand-in worker through the copied
startup, in a Windows job, with no browser and no database. The stand-in prints that
its body ran, and what `psycopg2.connect` is, and then tries to open `.env` in its empty
folder. Ten tests, red on the old inline startup and green now:

| Case | Old startup (`61ab65a`) | `joint_startup.py` |
| --- | --- | --- |
| `JOINT_GUARD` absent, child and supervisor | Exit 0, body ran | Exit 65, body not run |
| Guard file missing, child and supervisor | Exit 0, body ran | Exit 65, body not run |
| Guard raises, child and supervisor | Exit 0, body ran | Exit 65, body not run |
| Guard replaces nothing | Exit 65, its own message | Exit 65, all four named |
| Guard replaces only the puzzle | Exit 0, body ran with the real database connection | Exit 65, the other three named |
| Real guard, child | Body ran guarded; dotenv not blocked | Body ran guarded; dotenv blocked |
| Real guard, supervisor | Body ran; dotenv not blocked | Body ran with the guard loaded, not installed; dotenv blocked |

Seven mutations of the new startup were each caught: no fail-closed `try`, the child
not checked, only the puzzle checked, any function accepted, dotenv not blocked, the
guard not loaded, and a failure reported while the process goes on.

### Stage 4 criteria and their evidence

| Plan, stage 4 | Evidence |
| --- | --- |
| Missing folder, refused write | `test_removed_control_folder_still_gets_the_stop`, `test_unwritable_stop_file_cannot_skip_the_cleanup`; GUI: `stop_request_remakes_a_removed_folder_and_accepts_a_stop_already_begun`, `failed_stop_request_names_the_cause_and_keeps_the_backend` |
| Full pipe, failing handler | `test_failing_log_handler_never_blocks_the_backend` (300 lines of 4 KB per program, more than a pipe holds), `test_failing_log_close_still_ends_with_the_result` |
| Launcher ends early, stuck child, repeated stop | GUI: `only_the_launcher_proves_the_end_and_the_gui_never_writes_finished`, `stop_already_begun_is_awaited_and_a_forced_end_is_named`; launcher: `test_limit_ends_the_whole_tree_and_nothing_else`, `test_repeated_ctrl_c_lets_the_worker_finish`, the fake-clock probes |
| Normal and forced stop, GUI closed without a stop | `test_finished_says_whether_the_stop_was_forced`, `test_gui_launcher_applies_the_limit_once_its_gui_is_gone`, `test_gui_launcher_process_applies_the_limit_once_its_gui_closes` |
| Duration | The timing tests on a real clock and the fake-clock probes above |
| GUI status | The three endings in `gui/src/backend` tests and `unverified_stop_keeps_the_window_open_and_says_so` |
| Log rotation | `test_gui_launcher_rotates_output_and_stops_both_children`: the real launcher process, 280 lines of 4 KB from each program, `backend.log.1` exists, each program's stdout, stderr and last line are kept, the secret is not |
| Readers finished, handler closed | The same test: the last line of each program is in the log, so each reader read to the end. `test_output_readers_end_or_are_reported_within_their_bound` (new): after a normal stop no reader thread is left and nothing is reported; readers that never end are reported after the 2-second bound and the result still returns. Each handler test removes `backend.log` afterwards, which Windows refuses while it is open |
| No false success marker | `test_failed_kill_is_reported_and_never_called_finished`, the probes' failure cases, and the GUI's `only_the_launcher_proves_the_end_and_the_gui_never_writes_finished` |
| Backend left running on purpose can still be stopped | `test_gui_launcher_applies_the_limit_once_its_gui_is_gone[before_the_stop]` |

## Verification

All runs used synthetic processes and records, `PYTHON_DOTENV_DISABLED=1`, a
private `--basetemp` and loopback only. No `.env` file exists in the worktree or its
parents.

```powershell
uv run --locked python tests/harness/socket_retention.py --runs 5 --groups 5 --reconnects 40 --out <file>
uv run --locked python tests/harness/launcher_force_timing.py --runs 5 --out <file>
```

- **Launcher, in process** (`tests/unit/test_launcher_shutdown.py`, 11 tests before,
  25 now, with the revision's fake-clock probes and reader test). New: `finished` says `stopped` or `forced`; a console stop with the slowest
  allowed force ends within the outer limit; with the GUI there, the launcher waits for
  the owner past the budget, with and without a pipe; once the GUI is gone, during or
  before the stop, the limit applies and a bystander process survives; a failing log
  handler with more output than a pipe holds does not block the programs, and the log
  file is closed; a removed control folder still gets the stop; without a job,
  `finished` says nothing was left; a failing log close does not hide the result. The
  owner's side runs in a helper that forces the launcher and fails the test if the
  launcher never ends, so a broken launcher cannot hang the suite.
- **Launcher, real process** (`tests/unit/test_backend_launcher.py`). A copy of
  `taskbot_serve.py` with a 2.5-second limit, started with a piped stdin like the GUI
  does: past the budget it still waits; once the pipe closes it ends in 1.3 to 3.5
  seconds with `finished` = `forced`.
- **Socket pairs** (`tests/unit/test_playwright_socket_pairs.py`, 4 tests). A closed
  pair is forgotten and Playwright's own close forwarding is not replaced; without a
  known channel the pair stays until the read mode, as before; the read mode closes
  each open endpoint once, despite a failing close and a close reported meanwhile;
  teardown forgets open pairs without closing them and can run twice.
- **GUI** (`gui/src/backend`). New: the three endings of the fixture launcher
  (`stopped`, `forced`, none) give **Exited**, **Exited** with **Forced stop**, and
  **Exited · shutdown not verified**, and the GUI never writes `finished`; a refused
  stop request names its cause, keeps the backend, and works once the cause is gone; a
  removed control folder is made again and a stop already begun is accepted; the
  launcher's stdin stays open until the GUI lets go; an unverified stop keeps the
  window open; in a second window, a stop already begun is awaited and a forced end is
  named.
- **Changed assertion.** `health_timeout_and_forced_shutdown` expected
  `Exited(_, true)` after the GUI forced a launcher without a private job. That
  assertion encoded F746: nothing proves that the tree ended, and the GUI wrote
  `finished` itself. It now expects `Unverified(_, true)` and no `finished`. The
  rehearsal test still requires `Exited(Some(0), false)`.
- **Changed setup.** `test_limit_ends_the_whole_tree_and_nothing_else` set the limit
  to 1.5 s; it now sets 2.5 s with a 1-second force, so the programs still get 1.5 s.
  Its assertions are unchanged. `test_unwritable_stop_file_cannot_skip_the_cleanup`
  keeps its 1-second limit, which now leaves no wait before the force; its assertions
  still hold.
- **Mutations.** Twenty-two mutations were applied one at a time, and each failed
  at least one test; every file was restored afterwards. Launcher: a log line failure
  ends the reader, no new control folder, the GUI's departure ignored, the limit
  applied while the GUI is there, the force outside the limit, `finished` never
  `forced`, no `finished` without a job, a log close failure escaping, the pipe not
  recognised, and the old empty `finished`. Socket pairs: no close listener, the read
  mode on the live list, teardown keeping pairs, and `on_close` replacing Playwright's
  forwarding. GUI: the GUI writing `finished`, a null stdin, no new control folder, a
  stop already begun reported as a failure, a refused request not shown, an
  unverified stop closing the window, a begun stop in a second window reported as a
  failure, and a forced end not named. The first run showed that the console timing
  test did not catch the force outside the limit: the test's wait hook shortens
  `time.sleep` for the whole module, so the padded force slept only 50 ms. The padding
  now uses the real sleep, and the mutation fails all three timing tests.
- **Mutations, revision.** Seventeen launcher mutations on the revised code, one at a
  time, each failed at least one test: the nine earlier ones that still apply, and a
  poll that overshoots the force, a fresh check budget after the kill, an uncapped check
  sleep, the Ctrl+C moment ignored, an unbounded owner's force, the force at the limit
  instead of before it, stuck readers not reported and an unbounded reader join. The
  earlier "force outside the limit" no longer applies: `_wait_budget` now only words the
  console message. The two joint-scenario mutants are described above. The GUI and
  socket mutations were not rerun; that code did not change.
- **Mutations, startup.** The seven mutations of `joint_startup.py` in the F803 section,
  each caught by `test_joint_startup.py`.

## Gates

### Revision gates

On the code of `61ab65a`, and of `fe584c1` where named. `fe584c1` changes only the joint
scenario's startup, its test and the strict mypy list; the commit after it changes only
documents. Test cluster `taskbot_phase1`, PostgreSQL 18, `127.0.0.1:55432`, identity
checked before the first run of each session, stopped at the start and again at the end.
Every database the runs made was dropped and no test role was left.

- **Full suite.** On `fe584c1`, `uv run --locked python -m pytest tests` without a test
  database: 4,194 passed, 262 skipped, 0 failed, in 28 minutes 57 seconds; the ten
  startup tests make the difference. The run before it reached the Rekap files across
  midnight and failed six tests in two files this branch does not touch: five in
  `test_rekap_settlement_run.py` (note 7 below) and one browser test in
  `test_rekap_shadow.py` that counted no dashboard navigation. Both files then passed
  alone, 94 of 94, before the clean run. On `61ab65a`: 4,184 passed, 262 skipped, 0
  failed, in 34 minutes 3 seconds; the eleven new launcher test cases make the
  difference from the first candidate (4,173).
- **Focused files.** The launcher, backend launcher, job helper, loopback and socket-pair
  tests: 60 passed.
- **Joint scenario.** On `fe584c1`, three of three passed with 19 of 19 checks
  (above), in about 35 seconds each. On `61ab65a` three of three had passed the first
  18. Both mutants failed it.
- **Joint startup.** On `fe584c1`, `test_joint_startup.py`: 10 passed. On the old
  startup all 10 fail: the six load failures and the partial guard because the body
  ran, the guard that replaces nothing only on its message, and the two real-guard cases
  because dotenv was not blocked (F803). With `test_process_job.py`: 20 passed.
- **Harness.** `api_direct`, `api_crash` and `api_sequence` passed again, because
  `process_job.py` changed (`w15r-21-<case>-222500` to `-222556`).
- **GUI runs rehearsal.** Two of two passed every check on `61ab65a`. Each launcher wrote
  `finished` = `stopped`, the graceful stop took 556 and 669 ms, and the cluster was
  stopped and unreachable afterwards. The rehearsal reported an unclean tree: the
  document edits of this section were not yet committed.
- **Golden master.** Passed seven pairs and 56 business file comparisons, with the raw
  checks and the database recovery drain, in `golden-w15r-21-222659`.
- **Timing.** Browser force 51.5 ms median, job empty every time; deadline lateness as
  measured above.
- **Not rerun.** The PostgreSQL contract files and the settlement harness cases, because
  no database, settlement or run-ownership code changed. The GUI checks, because no GUI
  code changed.
- **Static and documents.** On `fe584c1`, `ruff format --check` (422 files), `ruff
  check` and `mypy .` (412 files) are clean, and `git diff --check` finds nothing.
  Markdown lint over all 211 files is clean. 1,283 relative links and anchors in the
  changed documents resolve.
- **Publication limits.** The added lines hold no target application name, no host
  other than loopback and this repository's issue link, no credential, no customer
  number and no e-mail address other than the synthetic `example.invalid` operator of
  the dummy shop.

### First candidate

On the code of `119e831` and the rehearsal fix `825c9e7`. The commit after them adds
only this section, F800 and the handoff's evidence. Test cluster `taskbot_phase1`,
PostgreSQL 18, `127.0.0.1:55432`, stopped at the start and again at the end.

- **Full suite.** `uv run --locked python -m pytest tests` without a test database:
  4,173 passed, 262 skipped, 0 failed, in 34 minutes 32 seconds (W16: 4,157 and 262).
- **PostgreSQL files.** Each of the 20 files gated on the test database ran in its own
  session on a freshly recreated `taskbot_quota_test_15c0a015`, after a cluster
  identity check before each file: 340 passed, 0 failed. A sweep of every other skip
  reason in the suite found no further database-gated file.
  `test_recovery_activation.py` first failed twice because `psql` was not on PATH, an
  environment setting the test names; it passed with the PostgreSQL client folder on
  PATH, on a fresh database.
- **GUI runs rehearsal.** `gui/rehearsal/run-api-rehearsal.ps1 -ClusterSlotConfirmed
  -RunQueue`, the real GUI code starting the real launcher through `uv run` against the
  dummy shop: on `8d1c801` and on `119e831` it failed the same way (F800). On
  `825c9e7` five of five runs passed every check. Each launcher wrote `finished` =
  `stopped`, the GUI showed a verified **Exited** with exit code 0, and the graceful
  stop took 822 ms median (691–913). The cluster was stopped and unreachable after
  every run.
- **Golden master.** `tests/harness/replay_external.ps1 -Mode golden` passed seven
  pairs and 56 business file comparisons, with the raw checks and the database
  recovery drain, in `golden-w15-21-212832`.
- **Harness.** `tests/harness/run.ps1` cases `api_direct`, `api_crash` and `api_sequence`
  (the lifecycle cases of stages 1–3) and `api_db_settlement` and
  `api_input_settlement` (the Rekap shadow and settlement path) passed, each with the
  same postmaster before and after (`w15-21-<case>-213753` to `-214048`).
- **GUI.** `cargo fmt --check`, clippy with `-D warnings` for the default, `bench` and
  `fixture` features, and `cargo test --locked`: 363 passed, 5 ignored (W16: 357).
- **Static and documents.** `ruff format --check`, `ruff check` and `mypy .` (409
  files) are clean. Markdown lint over all 211 files is clean. 1,273 relative links
  and anchors in the changed documents resolve; the checker caught 3 of 3 planted
  errors.
- **Publication limits.** The added lines hold no target application name, no host
  other than loopback and this repository's issue link, no credential, no e-mail
  address and no customer number. The live-log figures are aggregates only.

## Effectiveness and efficiency

Review of the whole lifecycle plan, as the dispatch asked.

- **Effective.** Stage 2 gave the launcher a private job, so stage 4 only had to stop
  the GUI from claiming an end it could not see: the launcher already checks that the
  job is empty. Measuring F747 before changing code kept the fix small. It showed that
  no network connection was retained and that Playwright holds the routes anyway
  (F796), so the change is one listener and one list, not a socket rework.
- **Less effective.** Stage 2 wrote the console limit as a full 180-second wait
  followed by a force of up to 10 seconds (F797), against the decision table, and its
  tests used limits too short to tell. The timing tests now give the force its whole
  allowance, so they check the worst case. The first W15 candidate repeated this on a
  smaller scale: its real-clock tests allowed 0.45 s and could not see a 0.2 s overrun
  and a restarted check budget (F801). A fake clock now checks the arithmetic exactly,
  and a separate measurement shows what Windows adds.
- **Effective, the joint scenario.** Stages 1 to 4 each had their own tests, but none
  crashed a supervisor under the real launcher while a GUI waited. The combined run
  confirmed the parts work together (F802), and its mutant showed what the receipt of
  F743 prevents: a second sale of a customer already sold.
- **Less effective, the joint scenario's guard.** Its fail-closed check was proven only
  by runs that passed, never by a guard that failed, so nothing showed that Python skips
  a failing `sitecustomize` (F803). A guard that must stop a process now gets a test that
  makes it fail in each way, with a stand-in that only reports whether its body ran.
- **Efficient.** The force and its check take about 50 ms (F799), so the 10 seconds
  kept for them are a margin, not a cost: the customer keeps 170 of the 180 seconds.
  The measurement harness runs in about 20 minutes per version and can be rerun after
  any Playwright upgrade.
- **Notes for the next work.**
  1. A Playwright upgrade reruns `socket_retention.py`. The listener uses Playwright
     1.57 internals; without them the session keeps pairs until the read mode or the
     teardown, as before, and a test pins that.
  2. The packaged backend (W34) must keep the launcher's stdin a pipe held by the
     GUI, or the GUI's departure goes unseen and the launcher waits for the owner.
  3. The GUI's `force_tree` for launchers without a private job still ends a tree by
     process ID. Retire it once no such launcher is left.
  4. Lifecycle Q2 asks the owner to confirm the 170-second budget.
  5. Rerun `tests/harness/lifecycle_joint.py`, about 35 seconds a run, after any change
     to run ownership, the launcher or the stop path. Its GUI side follows the GUI's
     contract but is not the Rust GUI; the GUI's reading of `finished` is covered by
     its own tests and the GUI runs rehearsal.
  6. The GUI rehearsal loads its guard as `sitecustomize` too. A failing `install()`
     ends the worker, but nothing checks that the guard was loaded and replaced all
     four functions; only a sale the fixture puzzle solves shows it, after the browser
     has opened. A check like `joint_startup.py`'s would close that gap.
  7. `tests/unit/test_rekap_settlement_run.py` failed five tests in a suite run that
     reached it at 23:59 local time: the run started at 23:59:36 and the settlement
     held its sale for `count_evidence_missing`. The same file passed after midnight on
     the same commit. The tests use the real clock; check them with a fixed one near
     midnight.

## Findings

### F795 · VERIFIED · Each reconnect left a closed socket pair in the session

Measured on `8d1c801` (table above). The session added a pair for every proxied
socket and dropped them only in the read mode: 201 pairs after 200 reconnects, with one
connection open. A session that ended without the read mode kept all 201 after its
teardown, and the read mode spent 298 ms closing them. Network connections were not
retained. Fixed: a pair is forgotten when either endpoint reports its close, and the
teardown forgets the rest.

### F796 · VERIFIED · Playwright keeps every routed socket until its context closes

With or without the fix, the routes alive in Python follow the number of sockets
ever routed (201 after 200 reconnects), all held by Playwright's object registry, and
reach 0 only when the context closes. The driver keeps its side for the same time. The
session cannot release them earlier; the cost is bounded by one account session and did
not show in memory or handles.

### F797 · VERIFIED · A console stop could run 10 seconds past the outer limit

On `8d1c801`, `_shut_down` forced when 180 seconds had passed, and `_kill_verified` may
then wait up to `KILL_LIMIT_SECONDS` (10) for the job to empty: up to 190 seconds, past
the GUI's 180 and the decision table, which asks that escalation and its check fit
inside. The same held for processes left behind by both programs. The force now starts
10 seconds before the limit and must be proven by the limit itself (F801).

### F798 · VERIFIED · A stop finds a customer needing more than 170 seconds 0.74% of the time

From 229 live run logs, aggregates only (section above). The chance assumes a stop at
a random moment while an operator sells and is per selling operator. It is 0.55% for
180 seconds and 0.19% for 240. It applies only where nobody can confirm a force stop:
the console, or after the GUI that started the backend has closed.

### F799 · VERIFIED · The force and its check end a browser tree in about 50 ms

`tests/harness/launcher_force_timing.py`, five runs: a synthetic worker with headless
Firefox, nine processes in the launcher's private job, ignoring every stop request.
From the force until the job reported no process: median 52 ms (51–55). The job was
empty after every run. The check polls every 50 ms, so the end came sooner.

### F800 · VERIFIED · The GUI runs rehearsal failed on `forge` since DEC-073

`gui/rehearsal/run-api-rehearsal.ps1 -RunQueue` failed on `8d1c801` as on this branch:
both fixture runs ended as **Needs review**, because the rehearsal's fixture puzzle
required the submission page while the dummy shop has landed sales on the receipt
route since DEC-073 (`1aac527`). That commit updated the main harness's copy in
`tests/harness/entry.py` only. The rehearsal's copy now makes the same check, origin,
path and marker, in its own commit, and the rehearsal passes. No record since 12-05
shows a run of this rehearsal, so the gap went unseen.

### F801 · VERIFIED · The first W15 candidate still let a failed stop end after the limit

On `a7f56f5`, a fake clock with a 180-second limit showed the force at 170.2 s and its
failure at 180.2 s, and 4 s later still when Windows took 4 s to end the job. The
cooperative wait slept a fixed 0.2 s past the force moment, and the check got a fresh 10
seconds after the kill had returned. The tests on a real clock allowed 0.45 s and could
not tell. Fixed with deadlines ([section](#every-limit-is-a-deadline-f801)): nine
fake-clock probes fail on `a7f56f5` and pass now.

### F802 · VERIFIED · A supervisor dying after the click leaves one sale and one owner

The plan's joint scenario ([section](#joint-scenario-the-backend-dies-after-the-click-f802)):
one click and one receipt at the shop, one quota receipt row, the run went from queued
to running to completed and never to review, nothing changed while the replacement
supervisor waited, both launchers proved their end, and no process was left. Without the
receipt check of F743, the replacement supervisor sent the run to review while the child
still sold and released the sold customer for a second sale.

### F803 · VERIFIED · The joint scenario's guard check never ran when the guard failed

On `b0cdbf2`, the startup that every backend process of the joint scenario ran as
`sitecustomize` loaded the GUI rehearsal's guard and then checked it. When the guard was
missing or raised, Python printed `Error in sitecustomize`, skipped the rest and ran the
worker anyway: a stand-in `api_worker.py --execute` reached its body and exited 0. A
guard that replaced only the puzzle also passed the check. The passing runs were not
affected: in each, the guard loaded and the fixture puzzle solved the sale. Fixed in
`fe584c1` ([section](#the-joint-scenarios-startup-fails-closed-f803)): any startup failure
ends the process with exit 65 before its body, the child must show all four
replacements, and ten subprocess tests fail on the old startup and pass now.
