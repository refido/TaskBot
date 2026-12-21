# Keep a covered browser window working

The owner approved API Q27 on 2026-12-14. **This branch waits for pilot 6.**

With **Headless** off,
[`PlaywrightSession`](../../src/web_automation/browser_session/playwright_session.py) now starts
Firefox with `widget.windows.window_occlusion_tracking.enabled=false`. Firefox then keeps
drawing a window that another window covers, so clicks no longer wait for it
([F769](2026-12-14-browser-window.md#f769--verified--a-covered-or-minimized-browser-window-makes-clicks-time-out)).

- **Minimized windows still fail.** Do not minimize the browser.
- **Headless runs are unchanged.** They start exactly as before.
- Every tool that uses `PlaywrightSession` with a visible browser gets the setting.

## Verification

Windows 11, a synthetic page in the product's own `PlaywrightSession`. The window was visible
and placed at the bottom, behind other windows. Four clicks, each after a 7-second wait:

| Code | Clicks that arrived |
| --- | --- |
| With the setting | 4 of 4, no timeout |
| Without it | 1 of 4, then three timeouts (two runs) |

- `tests/unit/test_playwright_session.py` and `test_import_initialization.py`: 68 passed. Two
  fake browsers accept the new argument. The headless-mode test now also checks the setting.
- Ruff and mypy clean on the changed files.
- **Not tested:** the real shop and a minimized window.
