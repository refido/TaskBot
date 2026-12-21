# Covered and minimized browser windows

API Q20 asked whether the wait for the loaded profile name
([F515](2026-12-04-profile-name-race.md#f515--verified--login-and-export-wait-for-loaded-profile-text))
works in a minimized window. It does, but slowly: a name that arrived after 1.5 seconds was
read after 3.9 seconds. The check found something more important. No product code changed.

## F769 — VERIFIED — A covered or minimized browser window makes clicks time out

With a synthetic page in the visible Firefox that TaskBot uses (Playwright `firefox-1497`),
four clicks were tried, each after a 7-second wait:

| Browser window | Clicks that arrived | Drawn frames per second at the end |
| --- | --- | --- |
| Headless | 4 of 4 | 165 |
| On top of other windows | 4 of 4 | 165 |
| Fully covered by another window | 1 of 4 | 0 |
| Minimized | 1 of 4, and that click also reported a timeout | 0 |
| Fully covered, with Firefox's occlusion tracking off | 4 of 4 | 165 |

Firefox stops drawing a window that nobody can see. Playwright waits for two drawn frames
before it clicks, so clicks stall and time out, here after 10 seconds. **A timeout does not
prove that nothing was clicked:** the one click that arrived while minimized also reported a
timeout. So a timeout on the sale click stays a possible sale, goes to review and must be
checked in Rekap before any retry. How often this happened in real runs is unknown.

- **Until this is decided:** run headless (**Settings** → **Headless**), or keep the
  browser window visible and not minimized.
- **Possible change, not made:** start Firefox with
  `widget.windows.window_occlusion_tracking.enabled=false`. In this test it helped the covered
  window (4 of 4) and not the minimized one. Three other settings did not help when minimized.
  It changes how the browser runs in the real shop, so the owner decides
  ([API Q27](../plans/2026-11-26-plan-owner-questions-and-answers.md#operator-api-q27--browser-window-that-is-covered-or-minimized)).
