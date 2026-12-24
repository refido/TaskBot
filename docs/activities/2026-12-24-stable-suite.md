# The whole suite in one session, 2026-12-24

Branch `test/suite-one-session` from `forge` `8706b08`. This follows
[W17](2026-12-22-stable-tests.md) after nine larger changes. They added 1,054 tests, and every one of
those changes ran the suite in parts, each part with its own database. Nobody had run it in one session
since W17.

Nothing ran against the real shop, the real database, real reports or a real dotenv file.

## Result

| Question | Answer |
| --- | --- |
| Does the whole suite pass in one session? | Not on `8706b08`: 3 of 5,765 failed. Yes on `b4cb08c` |
| Does the order matter? | It did for one browser file (F830), which is fixed. Every test now also passes backwards, in three parts |
| Did the program change? | No. One test file changed, without a changed assertion, wait, limit or test ID |
| What stays open? | The single hang of F755 and the single failure of F819. Neither came back |

## F830 · VERIFIED · The private-input browser test failed in a whole session

The three cases of `test_what_the_browser_writes_down` passed only when their file ran alone. A test with
Chromium leaves pytest's own Playwright running on the main thread until the session ends. The file
started a second one on that thread, and Playwright refuses that:
`It looks like you are using Playwright Sync API inside the asyncio loop`.

The parts of the P11 run hid it, because this file always had a part of its own. TaskBot is not affected:
it starts one Playwright per thread.

- **Smallest case.** One Chromium test and then this file: 3 failed, every time, in five seconds.
- **Fix.** The browser of the test has its own thread, as in the other browser files.
- **It cannot hide again.** The file now also asks for pytest's Playwright, so it has the state of a whole
  session when it runs alone. With only that line, before the fix, it failed alone in two seconds.
- **Nothing goes on after a failure.** An error on the way out of the browser left the thread that watches
  Firefox's last file running, without a pause, in every later test. An ordinary Playwright error cannot do
  that, because the browser session holds it back. A cancellation can, and so can a broken cleanup. The
  thread now always ends. Two deliberate errors showed the leak before and its absence after, and a third,
  before the thread starts, keeps its own message.
- **The assertions still work.** With Firefox's protection of typed text switched off on purpose, the two
  cases that rely on it failed.

## Order and leftovers

A private observer looked at the state after each test file: tables, rows, functions, schemas, roles,
databases and open connections, and in the process the environment, folder, import path, threads,
registered private values, log outputs and replaced modules.

| Session | Code | Result |
| --- | --- | --- |
| 1,968 contract tests, every test backwards, one database | `8706b08` | Passed |
| 3,577 unit tests, every test backwards | `8706b08` | 3,573 passed, 4 skipped |
| 220 browser and harness tests, every test backwards | `6f94763` | Passed |
| Unit tests, with every log output removed and an old run ID set before each test | `8706b08` | 3,573 passed, 4 skipped |

The two commits and `b4cb08c` differ only in the test file of F830.

No test file left anything in PostgreSQL. Six files leave log outputs open or removed, and the last row
shows that no unit test depends on that. This was not changed.

## The short time limits of P4 and P6

`test_fraud.py`, `test_synthetic_page.py` and `test_process_job.py` failed while 33 to 55 parts shared the
PC. They passed in every session here, with at most two sessions at the same time. Nothing was changed for
them, because no limit is wrong at a normal load:

| Test | Limit | Used at a normal load | When it fails |
| --- | --- | --- | --- |
| First wait for the dialog in `test_fraud.py` | 100 ms | 33 ms | From a page that is 8 times slower, measured with Chromium's own CPU throttle |
| Child process in `test_synthetic_page.py` | 20 s | 1.3 to 3.8 s | It took 12.9 s once: the first start in a new worktree. That and a busy PC together can pass 20 s |
| End of Firefox in `test_process_job.py` | 5 s each | The two whole cases took 6.6 and 8.1 s | Not reproduced |

- A warm-up before the first wait would move the first row from 8 times to about 12 times. That hides the
  load and removes no cause, so it was not done.
- **Run at most two parts at the same time,** and browser files, the golden master and the harness alone.
- `test_browser_private_input.py` has to see a file that Firefox keeps for a moment. It is there for 124 to
  137 ms, and the test looks at least every 7 ms.

## Running it again

**Name the folder: `pytest tests`.** Without a path, `pytest.ini` leaves out the 29 tests of `tests/harness`
without a word. The complete suite has 5,765 tests and 22 subtests. A junit report adds them up to 5,787, and the
notes of P11 first gave that number.

The suite needs a disposable `taskbot_quota_test_` database on the test cluster. Three settings decide
whether tests are skipped:

| Setting | Without it |
| --- | --- |
| `TASKBOT_QUOTA_TEST_DB`, with `PGUSER` and `PGPASSWORD` | The files that share one database skip |
| `PILOT_DB_PASSWORD`, and `TaskBot\phase1-pg18` below `LOCALAPPDATA` | The files that create their own databases skip |
| `USERPROFILE` as the parent of that `AppData\Local` | The three tests of the archived golden folders skip. A scratch profile hid them from the earlier runs |

Four tests of `test_standalone_runs.py` skip without the Windows right to make symbolic links. Their
versions with junctions ran.

## Checks

With synthetic records and no dotenv file in the worktree or above it. The database name was checked against
the allow-list before each session. The archives are the approved synthetic golden folders. They were read
only, and their file list, sizes and times were the same afterwards. `b4cb08c` changes only the end of the F830
test after `6f94763`, and the commit after it changes documents only.

| Check | Code | Result |
| --- | --- | --- |
| **Whole suite in one session**, 5,765 tests on one database, with PostgreSQL and the archives | `b4cb08c` | 5,761 passed, 4 skipped, 0 failed, 22 subtests passed |
| The same, before the fix | `8706b08` | 5,758 passed, 4 skipped, 3 failed (F830) |
| The same without the 29 harness tests, which were left out by mistake | `6f94763` | 5,732 passed, 4 skipped |
| Test IDs against W17 (`a0f4699`) | `b4cb08c` | All 4,711 are still there, and 1,054 are new. None is double |
| The F830 file after a Chromium test, and three deliberate errors | `b4cb08c` | Passed. Each error kept its own message, and no thread stayed |
| Golden master | `6f94763` | Passed: 7 pairs, 56 business file comparisons |
| Harness `api_direct`, `api_parity`, `api_db_settlement`, `api_input_settlement` | `6f94763` | Passed |
| Ruff format and check, mypy | `b4cb08c` | Clean |
