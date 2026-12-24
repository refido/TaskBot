# One privacy switch for customer numbers in the GUI, 2026-12-24

Branch `feature/gui-number-privacy-mode` from `forge` `7e94f7a`. The owner asked whether customer numbers could be shown
or hidden from one place in the GUI, "agar bisa set secara global tanpa perlu satu persatu setting tiap halaman", and
answered [GUI Q10 and Q11](../plans/2026-11-26-plan-owner-questions-and-answers.md#gui-q10--sampai-kapan-mode-privasi-mati)
(DEC-108).

**Status:** built, in the GUI only. No API, database, CLI or dependency change. Nothing ran against the real shop, the real
database, real reports or a real dotenv file. [How to use it](../guides/gui-user-guide.md#show-customer-numbers-on-every-page)

## What was built

| Part | Behavior |
| --- | --- |
| The switch | **Settings → Privacy mode → Hide customer numbers on every page**. On at every start, and in memory only |
| While it is off | Every page says **Privacy mode off** in the header, with **Hide numbers** beside it. The pages' own reveal switches are gone, and one line on each page says why its numbers are shown or hidden |
| It turns on again | Lock, a minimized or hidden window, closing TaskBot, a rejected token, a new API address, or **Hide numbers** |
| The API decides | Numbers appear only after `GET /v1/settings` has said that masking is off. The GUI asks every 10 seconds, and an answer counts for 20 seconds from the moment the question was sent |
| Anything else hides | A missing, failed or late answer, masking that was turned on, a page read under an older settings version, and a page that is no longer current |
| Memory | Turning the mode on, and masking in the API, also remove the numbers that only the mode had loaded. A late answer brings none back |
| Recovery | An opened event shows its number by itself, with one request per event. While the API masks numbers, **Show number** stays a reveal of ten seconds per event |

**The mode cannot show more than the API sends.** The API masks its answers itself, also for a client that asks for more.
The GUI rule comes on top of that.

### Which places follow the mode

| Follows it | Before, and still with the mode on |
| --- | --- |
| Queue preview, Daily list, Owner review and its dialog, DB2 preview | A switch on the page |
| Customer search, Deduplicate | A switch, for ten seconds |
| Customer lists of a run summary, report rows | A switch on the page |
| Batch items, paste preview | Always masked |
| An open Recovery event | **Show number**, for ten seconds |

| Stays masked, on purpose | Shows |
| --- | --- |
| Rekap holds, sales waiting for a correction, the event list in Recovery | The last four digits or a masked number |
| The number typed for a Rekap capture (DEC-065, DEC-104) | Dots, as in a password field |
| Numbers pasted for Customer search or DB2 preview | Only how many there are |
| Runs started outside the API, run evidence, the backend log | No number |

### Choices the owner did not make

- **Queue preview and Daily list read again every ten seconds** while the mode is off. They normally wait for **Refresh**, and
  full numbers must not stand beside old rows. A page without rows is still read only on request.
- **Batch items and the paste preview** never showed a full number before. "Every number in the application" includes them.
- **Report rows** that were loaded before the mode was turned off must be loaded again.

## F841 · VERIFIED · A hidden window came back with its numbers

Windows sends a hidden window no paint, so the GUI draws no frame while it is hidden. The first frame after it is shown
again looked like any other, and full numbers were still on screen. Minimizing was not affected. TaskBot never hides its
own window, so it takes another program to do it.

- **Seen** in the real window: hidden for 1.5 seconds and shown again, six full numbers were still there. The rule for
  hidden windows is older than this mode, so the pages' own reveals had the same gap.
- **First fix, replaced after review.** A thread looked at the window five times a second. A window that was hidden and shown
  again between two looks was missed, and without the thread nothing would have noticed.
- **Fix.** `gui/src/window.rs` hears the window's own messages. They arrive in order on the window's thread, so none is missed,
  however short. The window also draws once more at that moment, so its picture and its accessibility tree have no numbers
  left when it comes back.
- **If the window cannot be watched**, no page shows a full number until TaskBot restarts, also not with its own reveal.
  Settings and each page say why. TaskBot tests this at the start with a message that does nothing.

In the real window, with six full numbers on screen, away and back with no pause in between:

| How the window left | First fix: tree, own picture | Now: tree, own picture |
| --- | --- | --- |
| Hidden (`ShowWindow`) | 6 numbers, still in the picture | 0, gone from the first picture on |
| Minimized | 0, gone | 0, gone |
| Hidden (`SetWindowPos`) | 6 numbers, still in the picture | 0, gone from the first picture on |

While the window was still hidden, another program could read six numbers in the accessibility tree before, and none now.

## Checks

All data was synthetic. The database test ran on a disposable PostgreSQL 18 server on `127.0.0.1`, which checked the host and
the database name against its allow-list first.

| Check | Result |
| --- | --- |
| GUI tests, default and `fixture` build | 594 passed, 0 failed, 8 ignored in each. 45 are new; the base commit had 549 |
| Failing first | 2 of the first tests, then 15 of the page tests, failed before the code they test was there. After the review: a short hide and a short minimize, and 2 tests for a window that cannot be watched |
| The compiled client against the real API and PostgreSQL | 1 passed: masking on, off, a changed setting, and masking on again. The mode itself changed nothing in the API |
| The same for Recovery (`test_gui_recovery_postgres.py`) | 2 passed |
| The real window, API without masking | 0 full numbers after unlock, 6 after the mode was turned off, still 6 after 23 seconds, and 0 after minimizing, hiding, **Hide numbers** and Lock |
| The real window, API with masking | 0 full numbers. Settings says that the mode is off but the numbers stay hidden |
| `cargo fmt`, clippy in three builds, Ruff, mypy, markdownlint | Clean |
| Python suite, two parts, each with its own database | 5,958 passed, 7 skipped, 0 failed. Four need the Windows right to make symbolic links. Three need an archive that the scratch profile does not have, and passed when run beside it |
| Golden master | Not run again: no file outside the GUI, the documents and one new test changed since its last run |

**Not checked:** a real screen reader, the owner's PC, a window on another virtual desktop, and the small picture that Windows
keeps of a minimized window for the taskbar and Alt+Tab. That picture can be from before the window was minimized.

## Rollback

Build the GUI from the commit before this one. Nothing was stored, so nothing has to be undone.
