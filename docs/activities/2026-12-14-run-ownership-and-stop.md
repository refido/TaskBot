# Run ownership, stopping and the sale click

On December 14, 2026 the owner approved API Q20 and Lifecycle Q1
([DEC-085](../plans/2026-11-23-decisions.md)). These changes alter the backend, so they are
**merged into `forge` only after pilot 6 is read**. They are on two branches, the second on
top of the first: `fix/stop-and-sale-click` and `fix/run-ownership`.

## Stopping and the sale click (API Q20)

| Item | Before | Now |
| --- | --- | --- |
| Login after Stop ([F745](2026-12-12-audit-lifecycle.md#f745--verified--stop-diperiksa-setelah-login)) | An account waiting for a free thread logged in after Stop and only then saw it | Stop is checked before the account is prepared, before its browser opens and before it logs in. The run ends as `stopped_by_owner` and its customers stay in the queue |
| N2, error before the sale click | A button that was missing or disabled counted as a possible sale and stopped the operator | No click was sent, so the normal retries and error row apply. Any error from the click itself or later is still a possible sale and is never retried |
| N3, run summary | Unconfirmed sales were counted as `other` in `error_labels` | They have their own name, `sale_unconfirmed` |
| GUI stop wait | 180 seconds, without a test | Pinned by a test |

**How N2 stays safe.** `CekPenjualan.proses_penjualan` first waits for the button and only
then clicks. Only the first part can raise `ClickNotSentError`. Everything else, such as a
click that timed out, keeps the old rule.

**Known limit.** The Rekap check counts an attempt without a click in `post_submit_other`
instead of `pre_submit_failures`. It affects no settlement: only confirmed and unconfirmed
rows are compared.

**Changed test.** `test_review_flag_mode_1_crash_after_a_hold_still_needs_review` let the
second stop check fail. The runner now checks twice more before the first customer, so the
test fails the first check after a hold. Its assertions are unchanged.

## Profile wait in a minimized window

API Q20 also asked for this check (F515). The wait works but is slow, and the check found a
larger problem with covered and minimized windows:
[F769](2026-12-14-browser-window.md#f769--verified--a-covered-or-minimized-browser-window-makes-clicks-time-out).

## One owner per run (F743)

[The audit](2026-12-12-audit-lifecycle.md#f743--verified--pemulihan-memilih-semua-run-aktif)
showed that a second worker could take a run away from a worker that was still selling.
[`worker_ownership.py`](../../src/controllers/worker_ownership.py) adds two proofs:

1. **One supervisor per database.** It holds a PostgreSQL session lock before it recovers,
   cleans up or claims anything. Each of its transactions confirms that lock, and a new
   supervisor first waits for transactions that were already admitted. A long sale can
   outlive an idle connection, so it may take the lock again between runs.
2. **One receipt per run on this PC**, in `%LOCALAPPDATA%\TaskBot\quota-recovery\runs`. The
   worker process keeps it locked until its last write. Windows frees the lock when that
   process ends, even if the supervisor died first. The file name is the run ID and the
   content is only `claimed` or `started`.

| Situation | Result |
| --- | --- |
| A second worker starts | It stops with a message and changes nothing |
| The supervisor died, its worker process still sells | A new supervisor waits. Nothing is released |
| The worker process died | The run goes to `needs_review` once, and unfinished customers return to the queue |
| The result of an old worker arrives late | Rejected completely: report link, customers, holds and status |
| The run has no receipt on this PC | Nothing changes until the owner runs `--release-unowned` |
| The PC stopped between writing the receipt and committing the claim | The run is still queued and is claimed normally |
| Windows refuses access to a receipt, for example a read-only file | Nothing is claimed or recovered. The worker names the run, the file and the repair |
| `--execute` is repeated for the same run | Refused before it reads the database |

No migration, database role or `.env` setting is needed. This assumes one PC and one Windows
account, as the quota journal already does (F278).

## The launcher ends what it started (F744)

`taskbot_serve.py` used to end the worker at once on Ctrl+C, or when the API server failed,
even during a sale. Now every way out uses one procedure:

1. Write the stop file, and keep trying if that fails.
2. Wait until the API, the worker, its execution process and the browsers are gone. In a
   console this takes at most 180 seconds. Under the GUI only **Force stop** shortens it.
3. After the limit or a confirmed force stop, end the private Windows job with everything in
   it, then check that it is empty.

The launcher itself sits in an outer job, so everything it started also ends when it is
killed, even a process that was just being created. A stop during startup keeps the worker
from starting. Nothing is looked up by name or process ID. If the job cannot be
created, nothing starts. `finished` is written only after the check.

**Not included (F746).** The GUI still writes `finished` itself when `uv` exits.

## Verification

Windows 11, PostgreSQL 18 test cluster, dummy shop, synthetic customers. Code `4cda381`, which
also contains the stop fixes of API Q20.

| Check | Result |
| --- | --- |
| Full suite, run alone on December 15 | 3758 passed, 197 skipped, 0 failed |
| Golden master | Exit 0, 7 pairs, all raw comparisons passed |
| Run ownership on PostgreSQL | 10 passed |
| App store, batch fence, quota receipts and settlement run on PostgreSQL | 29, 31, 6 and 3 passed |
| Harness `api_sequence`, `api_crash`, `api_direct` | Exit 0 |
| Ruff and mypy | Clean |

**Changed existing tests.** No assertion changed. `test_dedupe_supervisor.py` got a fixture that
holds the gate, `test_worker_uses_short_connection_timeout_for_live_report` now creates the
receipt first, and `test_review_flag_mode_1_crash_after_a_hold_still_needs_review` got a
different failure to trigger.

**Not tested:** the real shop, the launcher outside Windows, and
`test_deduplication_postgres.py`, which needs a separate password setup.
