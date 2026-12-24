# Wait times that can be configured, 2026-12-24

[Issue #25](https://github.com/refido/TaskBot/issues/25) (W37). Branch `feature/configurable-wait-times` from
`forge` `2523d10`. Nothing ran against the real shop, the real database, real reports or a real dotenv file.

**Status:** the inventory and the shortlist are done. The settings are built only after the owner has answered.

## Proposed shortlist

Four settings in `.env`, for the CLI and the API worker. Without them nothing changes. The lowest allowed value is
today's value, so a wait can be made longer but never shorter.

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

A stop is forced after 170 s, and Rekap settlement accepts at most 300 s for one customer (DEC-088). The real puzzle
and picture loops ran on a fake clock, with everything arriving just inside its limit.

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
- **Against the limits.** Of the [46,042 customers measured](2026-12-21-lifecycle-gui-shutdown.md#stop-limit-from-the-live-logs),
  99% need up to 64.3 s and 99.9% up to 193.3 s. With 82.5 s added that is 146.8 s and 275.8 s. The second is over the stop
  limit. The chance of a forced stop is 0.74% today, and would lie between 1.6% and 7.8% if every sale used all of
  the extra time.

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
- **Remaining risk.** A longer wait makes the case rarer. It cannot prove that no sale happened, so the risk stays with
  every value. Treating a puzzle without any answer as an unconfirmed sale would close it. That changes the sale rules
  and is not part of this issue.
