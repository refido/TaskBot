# Rekap Phase 2 and Phase 3 planning

## Progress

- Reviewed Forge `f21e6ce` in `refido/rekap-w4-plan`. The graph identified
  the journal, recovery, runner and confirmation seams. Its metadata was
  stale for the cited paths, so the plan uses direct source checks and the
  recorded capture and shadow findings.
- Codex committed the [implementation plan](../plans/2026-12-06-plan-rekap-settlement-continuation.md)
  at `3bbcbea`. It contains the settlement decision table, file ownership
  and parallel order, test and mutation cases, replay boundaries and owner
  gates.
- Claude Opus 5.5 took over from Codex at `6be996d` after Codex reached
  its usage limit. It reviewed the plan against the five required
  sections and committed `9581708`:
  - a section on what W1 (`ef19177`), W2 (`89ac3fe`) and W3 (`22b64cf`)
    actually deliver, read from their branch tips without editing them;
  - two source facts: shadow results cannot establish no sale, and today's
    recovery (`dismiss_no_sale`, W2's resolver, `_deliver_row`) deletes the
    journal row without correcting reports or batches. The plan now orders
    settlement effects so the journal fence lasts until those corrections
    are durable;
  - a numbered decision table with a "Waits for pilot" column (rows 4, 9,
    12, 13 and 14 wait) and a mapping from W1's `pilot_evidence` to the
    table inputs;
  - a package table with owned files, switches, W1–W3 dependencies and
    start points, and the shared-file edit order;
  - new mutations and crash rows for the resolver ordering and the
    month boundary, pilot reporting fields, and new risks.
- The scope was Markdown. No implementation mutations, database cluster,
  external golden master or real-shop checks were run for this planning
  task. The external golden master remains a release gate for implementation.

## Verification

The baseline ran from this same worktree while HEAD and local Forge pointed
to `f21e6ce`. The candidate builds on that revision and changes Markdown
only. Each invocation used `PYTHON_DOTENV_DISABLED=1`, isolated
`LOCALAPPDATA` and pytest base temp paths under the ignored `.pytest_w4`
directory. The browser path was
`C:\Users\user\AppData\Local\ms-playwright`. PostgreSQL opt-in and inherited
shop/DB overrides were cleared. Baseline and candidate browser runs were
serial.

```powershell
uv sync --locked
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked python -m pytest -q --basetemp .pytest_w4/base-tmp --junitxml .pytest_w4/base.xml
uv run --locked python -m pytest -q -p no:cacheprovider --basetemp .pytest_w4/candidate-tmp --junitxml .pytest_w4/candidate.xml
uv run --locked python -m scripts.compare_junit .pytest_w4/base.xml .pytest_w4/candidate.xml
uv run --locked python -m pytest -q --basetemp .pytest_w4/focused-tmp --junitxml .pytest_w4/focused.xml tests/unit/test_rekap_shadow_matching.py tests/unit/test_rekap_shadow_hook.py tests/unit/test_account_runner.py tests/contract/test_quota_crash_recovery.py tests/contract/test_api_run_summary.py
npm exec --offline -- markdownlint-cli2 docs/plans/2026-12-06-plan-rekap-settlement-continuation.md docs/activities/2026-12-06-rekap-settlement-continuation-planning.md
git diff --cached --check
```

- Locked sync succeeded. Ruff format reported 372 files already formatted
  and Ruff lint passed. Mypy passed on 366 source files. These were rerun
  on `9581708` with the same results.
- The focused shadow, account runner, journal crash recovery and API
  summary selection passed 199 tests in 12.49 seconds on Forge.
- The Forge default suite exited 1 with 1,937 passed, 108 skipped and
  two failures in 1,006.43 seconds. Both were in
  `tests/integration/test_rekap_shadow.py` under
  `test_shadow_uses_same_session_without_changing_outcome`.
  `duplicate_mask-completed-match` failed with `assert 2 == 1` and
  `pagination-needs_review-ambiguous` returned `failed` where it expected
  `needs_review`.
- The first candidate run by Codex left no JUnit file. Claude reran the
  candidate on the Markdown-only working tree that became `9581708`. Its
  Python code is identical to Forge `f21e6ce`. It passed with 1,939
  passed and 108 skipped in 739.91 seconds.
- `scripts.compare_junit` found 2,047 IDs on both sides: 0 new
  failures, 0 vanished, 0 added and 0 new skips. The two shadow cases that
  failed on Forge now pass. The code is the same, so both are flaky. The
  plan records this as a risk for P4.
- A focused rerun on `9581708` of the five files above plus
  `tests/integration/test_rekap_shadow.py` passed 209 tests in 162.26
  seconds.
- Markdown lint reported 0 issues in both files, and all local links
  resolve.
