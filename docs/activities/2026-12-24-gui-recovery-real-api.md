# The Recovery page against the real API and worker handler, 2026-12-24

The GUI's Recovery page had only been tested against a synthetic API. These two tests join the parts that
[issue 24](https://github.com/refido/TaskBot/issues/24) asks for: the drawn page, the GUI's HTTP client, the
API, PostgreSQL, the recovery journals and the worker's recovery handler.

They found one display fault, F832, which is fixed here in the GUI. The API, the worker and the stored data did
not change. Nothing ran against the real shop, the real database, real reports or a real dotenv file.

## What runs

[The GUI tests](../../gui/src/features/recovery/real_api_tests.rs) draw the page in egui's headless test window,
press its buttons and send its requests over loopback HTTP.
[The Python side](../../tests/contract/test_gui_recovery_postgres.py) serves the API, runs the handler when the
page waits for it, and checks the database, the journal and the report afterwards.

From the repository root:

```powershell
$artifact = Join-Path $env:LOCALAPPDATA "TaskBot\phase1-pg18\verification\gui-recovery-$(Get-Date -Format yyyyMMdd-HHmmss)"
.\tests\harness\run.ps1 -Case gui_recovery -Artifact $artifact
```

- **It needs** Rust, `.venv` from `uv sync --locked`, the isolated test cluster running on `127.0.0.1:55432`,
  and a checkout without a dotenv file in it or in a folder above it. It refuses to start otherwise.
- **It builds** the GUI's test program into this checkout's own `gui/target`, whatever `CARGO_TARGET_DIR` says,
  so it never runs another checkout's program.
- **It creates** a disposable database and an empty Windows profile, and removes the database afterwards.
- **It fails** unless both tests ran and passed. It takes about 30 seconds.

In the normal suites both tests are skipped or ignored, so no other test depends on this case.

| Flow | On the page | Stored |
| --- | --- | --- |
| Sold | The receipt time is typed and confirmed. The reply is lost, and the page follows the job without a second decision | One quota, hold `sold`. The same request sent again gets the same job |
| Conflicting window | A second window records no sale while the sale is queued | Refused, no second job |
| Stale window | A third window records no sale after the sale is stored. The page says that the event is no longer listed and reads the events again | No second job |
| Not sold | Confirmed on the page | No quota, hold `not_sold` |
| Drain | The delivery fails after the sale is recorded. The page shows **Pending delivery**, and **Deliver recorded outcomes** finishes it | One quota, after the drain only |
| Manual correction | **Continue** stays off for 60 minutes. Changed evidence asks for a new review. A lost reply is checked with the same key | One correction with source `gui`. The report is corrected and the batch item is `pending` again |
| Second correction | Another window confirms during the queued correction and after it. The second time the page says that the event is no longer listed. **Refresh recovery** reads the events again, and **Close** ends the message | Refused, no second job |
| Correction switched off | The routes are taken away before the confirmation arrives. The page names the switch. After it is on again, the owner's next click sends the same request | Nothing while it is off |

## Checks

| Check | Result |
| --- | --- |
| This case, with the command above | 2 of 2 passed |
| GUI tests | 521 passed, 7 opt-in tests ignored, two of them these |
| Tests that existed before | The same 5,766 Python tests in the same order, and 2 new ones. No GUI test was removed or switched off |
| Ten deliberate errors against this case: four in the GUI, four in the API and worker, a wrong test name and a missing GUI program | All ten failed it |
| Ten deliberate errors in the F832 fix, against the normal GUI tests | Nine failed them. The tenth took out the check that the answer belongs to the event under review. The page already drops such a late answer earlier, and a test shows that |
| The new messages, drawn in the dark and the light theme | Read on the images. Nothing is cut off, and the message does not rely on its colour |

## What this does not prove

- No Windows window opened and nobody clicked by hand. The owner's rehearsal of the manual correction
  ([F787](2026-12-21-manual-correction.md)) stays separate.
- The handler runs inside the test. The worker process with its shop is covered by
  [the hold rehearsal](2026-12-24-hold-rehearsal.md), which answers through the API.
- The clock is fixed, and **an hour later** moves that clock.

## F832 · VERIFIED · A second window cannot leave a correction that is already settled

**Closed on 2026-12-24.** Two windows reviewed the same event. The first one recorded no sale, and the worker
finished it. When the second one confirmed, the API answered 404, because the event was gone. The page read that
as a lost reply: it said **Not sure the request arrived.** and offered only **Check what happened**, which got the
same answer again. Nothing was recorded twice, so this was a display fault.

The page now keeps these answers apart:

| The API answers | The page |
| --- | --- |
| 404 `recovery_event_not_found` | Ends the review and drops its preview, ticks and key. It says that TaskBot no longer lists the event, which may have a decision or an unreadable journal, reads the events again and offers **Close** |
| Any other 404, such as an API without the correction routes | Stays unsure, keeps the same request and says that `TASKBOT_REKAP_MANUAL_CORRECTION` may be off |
| No reply | Stays unsure, keeps the same request and names the cause |
| 412, changed evidence | Asks for a new review with the new evidence. When the event is gone by then, the first row applies |

- **It never says which decision was recorded.** The API gives the same 404 for a settled event and for one whose
  journal is busy or unreadable.
- **It never sends a decision again by itself.** Checking an unsure request stays safe: the API looks up the
  request's own key before the event, so a request that it stored is answered with its job, not with this 404.
- **The plain decisions got the same answer.** Before, the page followed a job that did not exist and then said so.
  A plain decision refused with 409 still does that. It ends by itself and was not changed.
