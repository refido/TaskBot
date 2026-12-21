# Rekap capture DOM tag names

## F534 — VERIFIED — Standard tag names publish and unknown tags stay checked

An owner capture on `forge` (`0bb275e`) exited 3 with a single raw
`dom_tag` match reported at `<key>`. An unrecognized tag was shaped in
the DOM and remembered by the leak scan. A key elsewhere in the capture
matched the remembered name. The owner output withheld the name.

The tag allowlist now covers the conforming HTML and SVG 2 element indices,
including SVG filters and gradients. The raw-scan vocabulary for other
observations stays fixed. Unknown tags are still shaped and remembered,
including custom names and nonstandard names without a hyphen. A refusal
still exits 3 without creating a capture folder. Its count line now gives
the stage, stop reason and page and request counts.
[HTML element index](https://html.spec.whatwg.org/multipage/indices.html#elements-3) ·
[SVG 2 element index](https://www.w3.org/TR/SVG2/eltindex.html)

The owner guide now covers the default-off shadow switch, the supervised
pilot, and how to read and share the private comparison. [Owner guide](../guides/how-to-use-taskbot.md#run-the-rekap-shadow-check)

### Verification

Before the fix, the new tests reproduced raw collisions with synthetic SVG
tags and the missing CLI run state. The unknown-name cases refused
publication with the expected value-free diagnostics before the fix.

The 172 tag names match the two element indices after case-folding. The
raw-scan vocabulary equals the vocabulary at `0bb275e`. The focused
capture and route run passed 80 tests. Ruff format, Ruff lint and mypy passed.
Markdown lint and the changed links passed.

The full default suite used `PYTHON_DOTENV_DISABLED=1` and scratch
`LOCALAPPDATA` and pytest base directories. No PostgreSQL cluster was used.
Evidence is under `%TEMP%/taskbot-b9-ctx_52ea7b9e2410/`.

- Forge `0bb275e` passed 1,906 tests and skipped 108.
- Branch `76740de` passed 1,923 tests and skipped the same 108.
- `compare_junit.py` reported zero vanished IDs, failures, new skips,
  changed statuses or changed failure messages. It exited 1 because the
  branch adds 17 passing capture tests. A second check compared each
  original ID and its recorded outcome directly and confirmed all 17
  additions came from the two new capture test files.

```powershell
$check = Join-Path $env:TEMP 'taskbot-b9-ctx_52ea7b9e2410'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $env:LOCALAPPDATA 'ms-playwright'
$env:PYTHON_DOTENV_DISABLED = '1'

# Run from a clean checkout of 0bb275e.
$env:LOCALAPPDATA = Join-Path $check 'baseline-local'
uv run --locked python -m pytest --basetemp (Join-Path $check 'baseline-tmp') --junitxml (Join-Path $check 'baseline.xml') -q

# Run from a checkout of 76740de.
$env:LOCALAPPDATA = Join-Path $check 'candidate-local'
uv run --locked python -m pytest --basetemp (Join-Path $check 'candidate-tmp') --junitxml (Join-Path $check 'candidate.xml') -q
uv run --locked python scripts/compare_junit.py (Join-Path $check 'baseline.xml') (Join-Path $check 'candidate.xml')
```

The remaining real-shop check is owner-run. The exact triggering tag and
whether the real shop now passes the route in
[F524](2026-12-05-rekap-shadow.md#f524--verified--rekap-route-stop-came-from-a-literal-query-check)
remain unverified. All browser checks here used synthetic fixtures.

## Report tile click after a route change

The owner capture on `fe74430` stopped at `report_tile` even though the report
URL had appeared. The supplied record also shows a report-stage GET and the
dashboard DOM. In a synthetic Chromium page, the tile updated the URL while
its click handler was still running. Playwright raised an action timeout, and
the `fe74430` capture code stopped with `selector_not_found` at `report_tile`.
That reproduces the stop with a real browser error. The exact error in the
owner run remains unverified.

`eb7f753` continues after a click error only when the URL changed during the
action and satisfies the existing arrival rules. Capture waits up to 20
seconds each for the URL and destination marker. The 8-second click and
pre-click visibility limits still apply. A fixed `click_failure_detail` appears
in the JSON and console, including the leak refusal line when present.

The Chromium regression passed after the fix and reached `report_range` with
the report marker rendered 9.5 seconds after the URL change. The fixture uses
a 750 ms action deadline to provoke the browser error quickly. Unit tests
exercise all five diagnostic values and verify that a click error on an
unchanged dashboard still stops at `report_tile`. The refusal test verifies
that the diagnostic is printed and no capture folder is created.

Keeping the recovery and restoring the 8-second navigation wait reproduced
`expected_page_not_reached` at `recap_card` on the same fixture.

Run the synthetic browser regression with
`uv run --locked python -m pytest tests/integration/test_rekap_capture_slow_click.py -q`.
The full default runs used separate scratch `LOCALAPPDATA` and pytest base
directories, `PYTHON_DOTENV_DISABLED=1`, and no PostgreSQL cluster. JUnit
reports and the test-ID comparison are under
`%TEMP%/taskbot-b10-ctx_ec02032fcca8/`.

- The default suite on `fe74430` passed 1,923 tests and skipped 108.
- The default suite on `eb7f753` passed 1,933 tests and skipped the same 108.
  `python -m scripts.compare_junit baseline.xml candidate.xml` reported
  zero vanished IDs, failures, new skips or changed outcomes. Its exit code
  of 1 reflects the 10 added passing cases. A direct comparison also
  confirmed identical outcomes, including skip reasons, for all 2,031
  original IDs.
- The focused capture and route run passed 110 tests. The final Chromium
  regression also passed on its own. Ruff format, Ruff lint, mypy and
  Markdown lint passed.

[Capture owner guide](../guides/how-to-use-taskbot.md#capture-rekap-penjualan-for-review)
