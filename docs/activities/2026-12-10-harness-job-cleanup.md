# Harness process ownership (DEC-079)

## Progress

- Done: Traced and replaced all three PID-tree cleanup paths with an atomic Windows job launch.
- Done: Added the postmaster identity guard to both PowerShell entry points.
- Done: Process, Firefox, and guard tests passed. All five deliberate mutations failed their targeted checks.
- Done: All 38 authorized tracked cases passed after the coordinator's cluster recovery.
  The postmaster identity stayed the same in every case.
- Done: All eight external replay modes ran. One archived `routes/type_nib` invocation failed
  after its navigation was interrupted. Every replay preserved the postmaster identity.
- Done: Three clean Forge runs and three branch reruns passed `routes/type_nib`
  without an interrupted navigation. Recorded the original failure as F741.
- Done: Released the PostgreSQL slot after readiness returned exit 0 and retained the
  complete case table.

PID reuse remains a possible explanation for the earlier PostgreSQL exits.
This change establishes ownership at process creation, independent of the incident's cause.

## Local verification

- `uv sync --locked` succeeded. Python checks used an isolated `LOCALAPPDATA`,
  `PYTHON_DOTENV_DISABLED=1`, a fresh pytest base directory, and the installed Playwright browsers.
- `uv run --locked python -m pytest tests/harness/test_process_job.py --basetemp <scratch> -q`
  was red before the helper was added and then passed all nine cases.
- The Orca terminal ran the same pytest command with `-k firefox`.
  Both cases passed in 12.40 seconds. The real Playwright Firefox driver loaded the synthetic loopback
  page. Every captured job member's original process handle signaled exit under both normal
  browser shutdown and forced job cleanup. The independent sentinel survived.
  The final check also verified the Python, Node and Firefox executable names after confirming
  job membership on the opened handles. It passed both cases in 41.88 seconds during
  PostgreSQL crash recovery. The test allows startup time for a loaded host and tolerates
  processes exiting between enumeration and image lookup.
- The final process-only run used
  `uv run --locked python -m pytest tests/harness/test_loopback.py tests/harness/test_process_job.py -k 'not firefox' --basetemp <scratch> -q`.
  It passed 12 tests and 10 subtests, with two browser cases deselected.
- `powershell.exe -NoProfile -File tests/harness/test_postmaster.ps1` was red
  before the guard was added and then passed with a simulated postmaster and child exit 77.
- `uv run --locked ruff check tests/harness` and `uv run --locked mypy tests/harness` passed.

The mutations were applied to scratch copies and run individually. The post-create assignment
failed `test_job_at_process_creation` at the membership assertion. An inheritable job handle
failed the same test at launch. The injected external PID-tree fallback failed
`test_assignment_failure` at the subprocess mock before any kill command ran. Removing
kill-on-close failed `test_abrupt_owner_exit` because the child remained alive after owner exit.
Removing the creation-time comparison failed `test_postmaster.ps1` for the same-PID restart.

## Findings

### F717 — PARTIAL — PID reuse is consistent with the reported incidents

At `19c636a` all three cleanup paths asked Windows to walk a numeric PID tree.
Two cluster exits were reported near the last API case. The stale parent relationship gives a
plausible route for an unrelated process to appear beneath a reused PID, but there is no observation
that ties the original postmaster exits to a particular kill call.

### F718 — VERIFIED — The job owns the initial process at creation

`process_job.launch` uses `PROC_THREAD_ATTRIBUTE_JOB_LIST` on Windows 10 or later.
`test_job_at_process_creation` observes membership in that exact job before returning from the
creation call. An invalid job attribute fails the launch, and an interruption after creation
closes the private job. No PID-tree fallback remains in the three call sites.
[Windows process creation attributes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute)

### F719 — VERIFIED — The private handle closes the job on abrupt owner exit

The handle is unnamed and non-inheritable. The configured kill-on-close flag killed the
stand-in when its owning process was stopped without Python teardown. The test failed when that flag
was removed. An independent sentinel survived.

### F720 — VERIFIED — A finished parent does not release its descendants

Explicit termination empties the job even when the original child has returned. The process-only tests
hold a handle to the grandchild and observe its exit. A separate sibling job stays alive through
the first job's timeout and exits when its own context ends.

### F721 — VERIFIED — Firefox and its driver exit under the Orca launcher

Both the normal and forced Playwright runs loaded the same loopback fixture. Every handle taken
from the job's process list after page load signaled exit. The job was empty at cleanup and the
sentinel survived both calls.

### F722 — VERIFIED — The harness rejects a change in postmaster identity

The two PowerShell entry points create a `<artifact>.postmaster.json` sibling with the before and
after postmaster PID and UTC process creation time. It is separate from business-file comparisons.
The process-only PowerShell test verifies that an unchanged identity preserves exit 77 and that a
changed creation time with the same PID is recorded and fails the case.

### F723 — VERIFIED — All 60 case invocations preserved the postmaster

The first `pg_isready -h 127.0.0.1 -p 55432` exited 2 with no response.
The coordinator started the cluster and the next preflight reported that it was rejecting
connections. No database cases ran before readiness. Once ready, the postmaster was PID `7632`,
created at `2026-12-10T15:05:11.0620279Z`. Both identity fields matched the initial observation
before and after all 38 tracked cases and 22 replay invocations. The incident case
`api_run_all_input` ran first and exited 0. The external golden master passed seven
pairs and 56 business-file comparisons. The final independent identity check was at
`2026-12-10T15:56:22.9098451Z`, just after `replay-postgres`.

The retained [case table](2026-12-10-harness-job-cleanup-cases.md) records the result of
every invocation. The historical `review_audit` case was excluded because it rewrites
the shared `t5-run-manifest.json`. The later first readiness probe on December 11
local time returned exit 2 with no response. The time and cause of that outage remain
unknown. The coordinator owns cluster recovery.

On the authorized slot, after `pg_isready -h 127.0.0.1 -p 55432` returned 0, the rehearsal
ran `powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests/harness/run.ps1 -Case <case> -Artifact <fresh-path>`
and `powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests/harness/replay_external.ps1 -Mode <mode> -Output <fresh-path> [-Case <case>]`
serially. The child inherited a scratch `LOCALAPPDATA` exposing only the authorized
cluster via a junction, the installed Playwright browsers, and dotenv disabled.
Destination guards pinned the host and port and limited created databases to names
matching `taskbot_quota_test_[0-9a-f]{8,12}`. The archived route oracle saw no actions
in `routes/type_nib` after a Playwright navigation was interrupted by another navigation.

### F741 — PARTIAL — The type_nib route failure was intermittent and unreproduced

The original branch replay exited 1 on the archived action-ledger assertion. The inner child
exited 0, and its browser log recorded a `Page.goto` interrupted by another navigation before
the expected actions occurred. The replay dispatch calls the archived `matrix.one` launcher.
The job helper is used by native crash replay, which is a separate dispatch path.

After the coordinator's next cluster recovery, the same
`replay_external.ps1 -Mode routes -Case type_nib -Output <fresh-path>` command ran in
alternating clean Forge `f8daad7` and branch `eeea99f` snapshots. Each revision had
exit codes `0, 0, 0` and zero of three invocations with the interrupted-navigation line.
All 18 inner trials exited 0. This comparison reproduced neither the initial failure nor
a difference between revisions. The case table includes all six invocations and the
unchanged postmaster identity during the comparison.

A future replay change could restrict the harness-directory insertion in
`replay_external.main` to native crash recovery. That would reduce reliance on insertion
order when staged archives and the harness share module names.

## Test mapping

- `api_runner.process` keeps the original command, environment and log, and closes its job at
  teardown. A cleanup error still writes the adjacent `.cleanup` diagnostic.
- `isolation.run_child` keeps its 360-second wait timeout and propagates the root exit code or
  `TimeoutExpired`. `replay_external.launch_crash_child` does the same with its 180-second deadline.
- `JobProcess.close()` also ends descendants left after the child exits normally, as DEC-079 intends.
- Existing tracked scenario and archive expectations are unchanged. No existing test called the
  removed kill code directly. `test_process_job.py` and `test_postmaster.ps1` add independent checks.

## RHK fix-up verification

The reviewer's `taskkill_in_close` mutation had survived the existing tests.
Applied to a scratch copy, it failed the new source scan at `process_job.py:310`.
A separate run of `test_timeout_and_sibling` failed at the autouse guard on the same
mutation, before the external command could run. Each targeted mutant run exited 1.
The unmodified harness passed all 10 tests with
`uv run --locked python -m pytest tests/harness/test_process_job.py --basetemp <scratch> -q`.
Repository-wide Ruff format, Ruff lint and mypy checks passed, as did markdownlint
for this note. The database-backed harness and replay commands were outside this verification.

## Candidates kept

- Atomic Windows job assignment, explicit termination on teardown, and kill-on-close as the backstop.
- PID and creation-time evidence, without process command lines or environment data.
