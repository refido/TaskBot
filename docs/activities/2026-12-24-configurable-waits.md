# Wait times that can be configured, 2026-12-24

[Issue #25](https://github.com/refido/TaskBot/issues/25) (W37). The proposal came from branch
`feature/configurable-wait-times` (`forge` `2523d10`, PR #31), the change from `feature/configurable-wait-settings`
(`forge` `7664968`). Nothing ran against the real shop, the real database, real reports or a real dotenv file.

**Status:** built, after the owner answered
[Waits Q1 to Q3](../plans/2026-11-26-plan-owner-questions-and-answers.md#wait-time-questions) the same day (DEC-107). The defaults are
unchanged, so nothing waits longer until the owner chooses it. Migration 013 has only run on disposable databases.
[How to use it](../guides/operator-api-guide.md#wait-times)

## What was built

| Part | Behavior |
| --- | --- |
| One definition | `src/shared/wait_times.py` holds the name, default, suggestion and maximum of each wait. The CLI, API, terminal client and API documents read it, and the GUI gets it from the API |
| CLI | Reads the four `TASKBOT_WAIT_…_SECONDS` lines of `.env` |
| API and worker | Use the four columns of migration 013 and ignore those `.env` lines, so a run from the GUI never depends on them. Changes keep the login, `If-Match`, the history and "all or nothing" |
| GUI | **Settings** shows the four waits with their suggestion. The form shows default, suggestion and maximum, and warns before and after saving |
| `.env` import | `scripts/import_env_settings.py` also takes over the four lines, by the same rules |
| Invalid value | The default is used, with a warning that names the setting, the reason and the value used. What was typed is never repeated, because a wrong line can hold anything. A decimal comma, `1e1` and `true` count as invalid |
| Without migration 013 | Everything keeps working with the default waits. A change of a wait answers `409 wait_settings_not_installed`, and the GUI names the migration |

**Through the API, only a supplied invalid wait is replaced.** Fields that were not sent stay as they are, and any other
invalid setting still refuses the whole change. The coordinator set this rule for the owner's answer.

**What did not change.** Which result is recorded for a customer, the evidence for a sale and the quota steps. A longer wait
only gives the shop more time, so [F836](#f836--verified--a-late-puzzle-result-is-recorded-as-a-failed-puzzle) stays open.

## Why these suggested ranges

A throwaway probe set the waits through the real settings and ran the real account runner, page code and headless Firefox
against a loopback shop. The shop answered at the speed of a slow connection, after a fixed time per answer, or both. One
run per case; only the image matching was replaced.

"Slow 4G" and "Slow 3G" follow the presets of Chrome DevTools: about 1.4 Mbit/s with 0.56 s per request
([DebugBear](https://www.debugbear.com/blog/chrome-devtools-network-throttling)), and 0.4 Mbit/s with 2 s per request. **Assumed for the
synthetic shop:** one request for the puzzle result, one of 150 KB for both pictures, and two each for the sale result
and the stock.

| Condition | Puzzle result | Picture | Sale result | Stock | Outcome |
| --- | --- | --- | --- | --- | --- |
| Fast connection, fast shop | 0.1 s | 0.1 s | 0.1 s | 0.1 s | Default: completed |
| Slow 4G | 0.6 s | 1.5 s | 1.6 s | 1.6 s | Maximum: completed |
| Slow 3G | 2.1 s | 5.1 s | 5.3 s | 5.3 s | Default: **run failed at login**. Low suggestion: completed |
| Shop needs 3 s per answer | 3.0 s | 3.0 s | 6.0 s | 6.0 s | Default: **run failed at login**. Low suggestion: completed |
| Shop needs 5 s per answer | 5.0 s | 5.0 s | 10.0 s | 10.0 s | Low suggestion: **run failed at login**. Maximum: completed |
| Slow 4G, 3 s per answer | 3.6 s | 4.4 s | 7.5 s | 7.5 s | Maximum: completed |
| Slow 4G, 5 s per answer | 5.6 s | 6.4 s | 11.5 s | 11.5 s | High suggestion: completed |
| Slow 3G, 3 s per answer | 5.0 s | 8.0 s | 11.3 s | 11.2 s | Maximum: completed |
| Slow 3G, 5 s per answer | 7.0 s | 10.0 s | 15.2 s | 15.2 s | Low suggestion: **run failed at login**. High suggestion: completed |

- **Low suggestion** (6, 10, 15 and 10 s): enough for a slow connection, or for a shop that needs 3 s per answer.
- **High suggestion** (8, 15, 20 and 20 s): enough for both at once, up to Slow 3G with 5 s per answer.
- **Not shown.** How slow the real shop gets, how many requests it needs, or how often a longer wait would help there.

## Checks

All data was synthetic. Database tests ran on disposable PostgreSQL 18 servers on `127.0.0.1`, and each run checked the host
and the database name against its allow-list first.

| Check | Result |
| --- | --- |
| **Python suite**, 5,964 tests in two parts | 5,960 passed, 4 skipped, 0 failed. The four skipped need the Windows right to make symbolic links |
| New: `test_wait_times.py` (134) | Ranges and formats, each wait in the page code, the CLI, the worker's environment, warnings without the value, first two pictures only, a late sale still held as unconfirmed |
| New: `test_wait_times_postgres.py` (40) | Install, undo and install again, statements of older versions, the same ranges in Python and SQL, rights, import, mixed and malformed requests, login, stale and concurrent changes, missing migration |
| GUI tests | 549 passed in the default and the `fixture` build |
| GUI client, real API and PostgreSQL | Read, changed, replaced an invalid value and read again. The two recovery page tests pass as well |
| GUI pages as images | 1920×1080 and 1100×760 light, 720 px dark, and the form in both themes. Nothing cut off |
| Golden master | Passed: 7 pairs, 56 business file comparisons |
| Harness `api_direct`, `api_parity`, `api_db_settlement`, `api_input_settlement` | All pass |
| Ruff, mypy, `cargo fmt`, clippy in all three builds, markdownlint, links | Clean |

Seven of the 5,960 passed only in a second run. Two had failed because the PostgreSQL client was not on `PATH`, three need
the archived golden folders and two a compiled GUI program. Each passed once it had what it needs, without a code change.

**Not checked:** the real shop, the owner's database, and how often a longer wait helps there.

## Rollback

- **One wait:** set it back to its default in the GUI, or remove its line from `.env`. The next run uses it.
- **The columns:** stop the API and the worker, then run
  [013-wait-times.undo.sql](../../db_query/migrations/013-wait-times.undo.sql). The chosen waits are lost, other settings and the
  history stay.
- **The code:** older versions keep working with the four columns in place.

## Proposed shortlist

The proposal as the owner read it, for `.env` only. The defaults and maximums were built as proposed. Without the settings
nothing would change. The lowest allowed value would be today's value, so a wait could be made longer but never shorter.

| Setting | Default and range | What it waits for | When it is too short today |
| --- | --- | --- | --- |
| `TASKBOT_WAIT_PUZZLE_RESULT_SECONDS` | 3.5, up to 10 | The puzzle to disappear after the slider is released, on every attempt | The customer is recorded as a failed puzzle, although the shop may have the sale ([F836](#f836--verified--a-late-puzzle-result-is-recorded-as-a-failed-puzzle)) |
| `TASKBOT_WAIT_PUZZLE_IMAGE_SECONDS` | 5, up to 20 | Each of the first two pictures after **PROSES PENJUALAN**. Later attempts keep 5 s | The operator stops for review, without a sale |
| `TASKBOT_WAIT_SALE_RESULT_SECONDS` | 10, up to 30 | The return-home button after the puzzle | A real sale is held as unconfirmed, as in the pilot of 7 December ([F652](2026-12-07-rekap-shadow-pilot-1.md#f652--verified--a-sale-on-the-receipt-page-was-recorded-as-unconfirmed)) |
| `TASKBOT_WAIT_LOGIN_STOCK_SECONDS` | 5, up to 30 | The stock figure after the first login of a run | The run ends before it sells anything |

## What a slow shop does today

A throwaway probe ran the real account runner, page objects, slider code and headless Firefox against a loopback
shop that draws its pages in the browser. One step at a time answered late. Only the image matching was replaced,
and the pause before a new login was shortened. One run per case.

**This holds for the synthetic shop only.** It does not show how often the real shop is this slow, or that a longer wait
would save a sale there.

| Late step | Delay | Recorded today | With the highest values |
| --- | --- | --- | --- |
| None | 0 s | Completed, 18.1 s | Completed, 18.1 s |
| Stock after login | 4 s | Completed | |
| | 7 s | **Run failed, nothing sold** | Completed |
| Sale page opens | 7 s | Completed after one more try | |
| Customer check | 14 s | Completed without a retry | |
| Order check | 9 s | Completed | |
| | 14 s | Tried again from the start. Cut off by the probe after 50 s, no sale | |
| Puzzle pictures | 4 s | Completed | |
| | 7 s | **`sale_interrupted`, stops for review, no sale** | Completed |
| Puzzle result | 3 s | Completed | |
| | 7 s | **`failed_puzzle_solve`, and the shop has the sale** | Completed |
| Receipt | 8 s | Completed | |
| | 13 s | **`confirmation_timeout`, and the shop has the sale** | Completed |

The customer check passed at 14 s because its limit of 10 s counts 100 pauses of 0.1 s and leaves out the time that
the checks between them take.

## Why these maximums

A stop is forced after 170 s, and Rekap settlement accepts at most 300 s from the start to the end of one attempt
(DEC-088). TaskBot's own puzzle and picture loops ran on a fake clock, with everything arriving just inside its limit.

| Highest values | Added before the sale result |
| --- | --- |
| Puzzle result, five attempts | 32.5 s |
| Pictures, first pictures only | 30 s |
| Pictures, on every attempt | 270 s |
| Both, pictures on every attempt | 302.5 s |

- **The picture wait must cover the first pictures only.** The retry loop asks for both pictures twice per attempt,
  so a longer wait everywhere would break both limits.
- **At most 82.5 s per customer:** 30 s, 32.5 s and 20 s for the sale result. It counts once, because a customer is not
  tried again in the same run after the sale click. The login setting adds up to 25 s once per run, before any sale.
- **Against the settlement limit.** An attempt that takes up to 217.5 s today still fits in 300 s with all 82.5 s added. A
  longer one would not be settled automatically.
- **Against the stop limit.** A customer that takes up to 87.5 s today still fits in 170 s with all 82.5 s added, even when
  the stop comes at the very start. A longer one may be forced, depending on when the stop comes.
- **How often a stop would be forced is not measured for longer waits.** The only figure is today's 0.741% from
  [F798](2026-12-21-lifecycle-gui-shutdown.md#f798--verified--a-stop-finds-a-customer-needing-more-than-170-seconds-074-of-the-time).
  It is the chance that a stop at a random moment, while an operator sells, finds a customer who needs more than 170 *more*
  seconds. It counts per selling operator, and only for the console or after the GUI that started the backend has
  closed. Longer waits change both the time left and the total selling time, so no new figure can be derived from it.

## Inventory

A script read every fixed number with a time-like name or in a wait call, and the calls that rely on Playwright's own
default were searched separately. "Ends early" means that the wait stops as soon as the page is ready.

| Where | Fixed waits | Decision |
| --- | --- | --- |
| Page load at login and recovery, `goto` and load states | 30 s, Playwright's default | Not proposed, already long |
| Login (`login_page.py`, `dashboard_page.py`) | Fields and button 10 s, profile name 15 s and 5 s, stock 5 s | **Stock proposed.** A missing name does not stop a run |
| Dashboard recovery (`dashboard_page.py`) | 0.8 s per try, 8 s at the end | Not proposed. A hard reload follows |
| Opening the sale page (`dashboard_customer_entry.py`) | 0.8 s, 3 s, 5 s, reload 10 s and 8 s, empty stock 2.5 s between three checks | Not proposed. Tried again before any sale |
| Customer check (`transaction_prechecks.py`, `dashboard_precheck_dialogs.py`) | 10 s, single dialogs 0.5 s to 7 s | Not proposed. Tried again before any sale |
| Customer type and NIB (`customer_type_modal.py`, `dashboard_customer_data_prompts.py`) | 0.3 s to 15 s, results 20 s | Not proposed, already long |
| Customer update (`customer_update_page.py`, `update_*_modal.py`) | 7 s per field and dialog | Not proposed, before any sale |
| Stock and quota alerts (`transaction_processor.py`) | 0.3 s and 1.5 s, always used in full | Not proposed. Longer slows every customer, shorter can miss an alert |
| Order check and sale button (`base_page.py`, `sales_check_page.py`) | 5 s and 10 s | Not proposed. No click was sent |
| Puzzle pictures (`puzzle_image_capture.py`) | 5 s per picture, refresh 5 s | **Proposed**, first pictures only |
| Puzzle parts and slider (`slider_movement/`) | 8 s, 6 s, 2 s, and pauses below 0.3 s | Not proposed, the pictures are already there |
| Puzzle result (`transaction_processor.py`) | 3.5 s, then 2.5 s for the failure dialog | **Result proposed** |
| Sale result (`sales_check_page.py`) | 10 s | **Proposed** |
| Receipt route (`sales_check_page.py`) | 2 s | Fixed by DEC-073 and DEC-075 |
| Session checks (`transaction_processor.py`, `base_page.py`) | 0.5 s and 0.8 s, every 10 minutes | Not proposed |
| Pacing (`rate_limiter.py`, `main.py`) | Login 120 s. After 8 skips in 48 s, a pause of 48 s | Not proposed, protects the shop accounts. Customer updates are configurable already |
| Checks in a loop | 0.1 s to 0.25 s | Not proposed, no use for an owner |
| Session export and Rekap capture | 3 s to 20 s, the whole job 10 minutes | Not proposed. The owner starts them by hand |
| Rekap check | `TASKBOT_REKAP_*` | Configurable already |

## F836 · VERIFIED · A late puzzle result is recorded as a failed puzzle

- **What happens.** After the slider is released, TaskBot waits 3.5 s for the puzzle to disappear and 2.5 s for the
  failure dialog. When neither comes, the customer is recorded as `failed_puzzle_solve`. In the probe the shop already
  had the sale.
- **Why it matters.** The customer goes back to `pending` in the batch until the allowed attempts are used
  (`batch_store.py`), so a later run can sell again. No hold and no Rekap check covers the row, because both
  look at confirmed and unconfirmed sales only.
- **Scope.** Verified for TaskBot's own answer, on the synthetic shop. Not known: whether the real shop accepts a sale before
  the puzzle disappears, and whether it ever happened. That a failed puzzle also closes the quota event is taken from the
  [note of 3 December](2026-12-03-unconfirmed-sale-keeps-event.md), which left this case open. The probe had no
  quota journal.
- **Remaining risk.** On the synthetic shop, a longer wait avoided the case at a delay of 7 s. No wait can prove that no
  sale happened, so the risk stays with every value. Treating a puzzle without any answer as an unconfirmed sale would close it. That changes the sale rules
  and is not part of this issue.
