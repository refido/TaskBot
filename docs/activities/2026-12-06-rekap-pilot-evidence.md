# Rekap shadow pilot stock and receipt evidence

Task W1 adds stock and receipt observations for the owner's Phase 1.5 pilot.
The implementation is on `refido/rekap-w1-stock`, based on `forge` at
`f21e6ce`. Verification ran against the loopback shop with synthetic data.

## F537 — VERIFIED — Stock follows the two synthetic unconfirmed-sale outcomes

The observer registers before login and records responses from the shop's API
origin for `GET /general/products/v1/products/user`. The browser sends its
usual requests. The callbacks capture the observation position and WIB time.
They retain only completed responses. Since R1, the main flow decodes them
at each attempt boundary, before and after each customer, and never inside a
Playwright callback. Decoding keeps only the integer fields and drops the
response reference. At the end of the run, including a Stop, it decodes at
most 16 remaining bodies. It retains up to 256 completed responses,
256 decoded snapshots and 32 pending responses. The cap preserves the earliest and latest
completed responses, favoring the latest at each observed position when it
discards extra responses. The artifact reports the number dropped.

Position 0 means before the first customer attempt. Position *k* covers the
*k*th customer attempt and the period after it until the next one begins.
Retries inside a customer's attempt share that position. Per-attempt stock
pairs use the last usable snapshot at each of the two adjacent positions and
include fields present at both. Run-wide comparisons need first- and
last-position observations for the same field. An unavailable comparison is
`null`. A terminal outcome after submission such as a failed puzzle is
counted in `post_submit_other`. Missing terminal rows are reported as unclassified and prevent count comparisons.

The synthetic sellable field moved by −1 after a confirmed sale, by −1 after
an unconfirmed sale that took effect, and by 0 after an unconfirmed sale with
no effect. A second, fixed integer field qualified for capture. Boolean, float,
string and nested data were excluded. The real shop's sellable-stock field and
its update timing remain open for the owner to establish.

## F538 — VERIFIED — Receipts are counted without retaining their IDs

The receipt observer accepts the shop's main frame, exact detail path,
`receipt=true`, and the presence of the `transactionId` query key. The
confirmed synthetic attempt counted one navigation. Each uncertain attempt
counted zero, including the case in which stock moved. The observer stops
before the Rekap reader opens its own pages. Whether the real sale workflow
opens that route remains open for the pilot.

## F539 — VERIFIED — Unavailable observations preserve the synthetic sale

HTTP errors, invalid JSON and responses without top-level integer fields all
left stock evidence unavailable while the sale and Rekap comparison succeeded.
An injected listener installation error preserved the same sale and comparison
and made `observation_complete` false. The switch-off case registered zero pilot
listeners and wrote no shadow artifact. Pilot logs contain only aggregate counts
and booleans. The operator's artifact stays private.

## F540 — VERIFIED — Default-suite and mutation verification

Test-first evidence on this branch:

- The normal pilot integration case failed on a missing `pilot_evidence` key
  at `f21e6ce`. It passed after the initial implementation in `4b39d51`.
- The three unavailable-response cases initially failed the stock-availability
  assertion. They passed after the dummy shop served the three response shapes.
- The out-of-order completion test initially retained the wrong observation at
  attempt 1. It passed after retention used the response event order.

Prerequisites and commands from the assigned worktree:

```powershell
uv sync --locked
$env:PYTHON_DOTENV_DISABLED = '1'
$env:LOCALAPPDATA = (New-Item -ItemType Directory -Force .venv/w1-evidence/local).FullName
$env:PLAYWRIGHT_BROWSERS_PATH = 'C:/Users/user/AppData/Local/ms-playwright'
$env:PILOT_DB_PASSWORD = $null
$env:TASKBOT_QUOTA_TEST_DB = $null
$env:TASKBOT_REKAP_SHADOW = $null
uv run --locked python -m pytest --basetemp .venv/w1-evidence/pilot-focused-tmp -q tests/integration/test_rekap_shadow.py -k 'pilot_' --tb=short
uv run --locked python -m pytest --basetemp .venv/w1-evidence/hook-tmp -q tests/unit/test_rekap_shadow_hook.py tests/unit/test_account_runner.py
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked mypy --strict --follow-imports=silent src/business_workflow/operator_run/rekap_run.py src/business_workflow/operator_run/rekap_reader.py
npm exec --offline -- markdownlint-cli2 docs/guides/how-to-use-taskbot.md docs/activities/2026-12-06-rekap-pilot-evidence.md docs/plans/2026-11-23-findings.md
```

The focused runs passed all 11 pilot cases and all 133 account-runner and
shadow-hook unit cases. Ruff format checked 372 files, Ruff lint passed, mypy
checked 366 source files, the two changed Rekap modules passed scoped strict
mypy, and Markdown lint reported zero issues across three files.
An exploratory strict mypy run that also checked imports flagged an existing
untyped logging helper in `src/shared/logging_utils.py:116`. The configured
repository check and the scoped strict check both passed.

Each single mutation ran `python -m pytest --basetemp <scratch> -q
tests/integration/test_rekap_shadow.py -k <test> --tb=short` from a scratch
copy. All 15 mutations triggered assertion failures. The changed source was
restored after each run.

- `pilot_filters_browser_events` caught removing each stock guard for HTTP
  success, API origin, exact path and GET, reading the body in the response
  callback, and removing each receipt guard for main frame, origin, path,
  `transactionId` and the `receipt` flag.
- `pilot_caps_stock_samples` caught ignoring the cap and appending samples
  in completion order.
- `pilot_reports_unavailable_products` caught accepting `bool` as `int`.
- `pilot_registers_no_observers` caught forcing the shadow on.
- `pilot_listener_error` caught removing the installation failure containment.

The default `forge` baseline used a tracked-file archive of `f21e6ce` and the
same virtual environment as the candidate. The two runs used separate base
directories and scratch `LOCALAPPDATA` folders. Both used the default, off
shadow setting except where tests explicitly set it.

```powershell
# From the assigned worktree with the environment above.
$verification = (New-Item -ItemType Directory -Force .venv/w1-evidence).FullName
New-Item -ItemType Directory -Force "$verification/forge"
git archive --format=tar --output="$verification/forge.tar" f21e6ce
tar -xf "$verification/forge.tar" -C "$verification/forge"
$runner = (Resolve-Path .venv/Scripts/python.exe).Path
$env:LOCALAPPDATA = (New-Item -ItemType Directory -Force "$verification/local-forge").FullName
Push-Location "$verification/forge"
& $runner -m pytest --basetemp ../forge-tmp --junitxml ../forge.xml -q
Pop-Location
$env:LOCALAPPDATA = (New-Item -ItemType Directory -Force "$verification/local-candidate").FullName
uv run --locked python -m pytest --basetemp .venv/w1-evidence/candidate-tmp --junitxml .venv/w1-evidence/candidate.xml -q
uv run --locked python -m scripts.compare_junit .venv/w1-evidence/forge.xml .venv/w1-evidence/candidate.xml
```

The Forge baseline passed 1,937, skipped 108 and failed two existing shadow
cases. `duplicate_mask-completed-match` reported two earlier sales where the
test expected one. Its same-run decoy is timestamped before the browser starts,
so a slow start can move it outside the comparison window.
`switch_off-completed-None` returned an unsuccessful account result and its
terminal item file was empty. Both cases passed on a focused rerun from the
same Forge archive, using `-m pytest --basetemp ../forge-rerun-tmp -q
tests/integration/test_rekap_shadow.py -k 'duplicate_mask or switch_off'
--tb=short`.

The first candidate run stopped when Codex reached its usage limit. Claude
Sonnet 5.5 reran it at `ef19177` with a fresh `LOCALAPPDATA` and base
directory (`local-candidate2`, `candidate2-tmp`) and `-p no:cacheprovider`.
The candidate passed 1,950, skipped 108 and failed none. `compare_junit`
reported zero new failures, zero new skips and zero vanished IDs. It listed
the 11 added pilot cases and the two Forge baseline failures above as now
passing. The skipped set is the same 108 PostgreSQL-dependent cases in both
runs.

## F541 — VERIFIED — External switch-off golden master

Review R1 (Agent C, 2026-12-05) ran `tests/harness/replay_external.ps1 -Mode
golden` on the PostgreSQL test cluster at `bb9d405`, with the coordinator's
grant. The harness clears the environment, so the shadow switch was off. It
reported `PASS 7 pairs, 56 business file comparisons, both operator tables
and diagnostic signatures` and `RAW PASS` for all seven cases. The R1 fixes
below change only `rekap_run.py` code that runs with the switch on, so this
result still applies.

## Review R1 fixes — early stock snapshots and guard tests

Review R1 found that Firefox evicted the 18 oldest of 30 products bodies
after about 240 MB of traffic. The first snapshot went first, which made
every run-wide comparison `null`, and decode failures were not counted. The
fix reads bodies at attempt boundaries on the main flow and counts failures
in `stock.undecodable_snapshots`. Other R1 fixes:

- `observer` records `disabled_debug` when a debug switch disabled the
  observer, `active` when installed and `failed` if setup failed.
- `post_submit_other` and `attempts_observed` make the counters sum to the
  observed attempts, with `unclassified_attempts`.
- `receipt_attempts` counts each attempt at most once. `receipts.by_attempt`
  keeps the raw navigation counts, and `receipts.matches_confirmed` uses
  `receipt_attempts`.
- Integers of 10,000,000 or more are left out. Only their field names
  appear, in `stock.omitted_large_fields`. At most 32 fields are kept for
  each snapshot.
- The owner guide lists the exact values to share and how to read them.

Test first: the new `tests/unit/test_rekap_pilot_observer.py` ran 10 cases
against `bb9d405`. 7 failed, covering the new behavior including the eviction
case, and 3 passed. The 3 that passed are the guard tests for R1's surviving
mutations, so mutations verified them. After the fix, all 10 passed. Each
mutation below ran the new unit file plus the two mock-based pilot tests in
`test_rekap_shadow.py`. All 10 mutations were killed, and the source was
restored.

| Mutation | Killed by |
| --- | --- |
| M1 `first_position == 0` → `True` | `test_run_wide_comparison_needs_a_snapshot_before_the_first_attempt` |
| M2 drop the row-count check in `_count_attempt` | `test_attempt_without_a_terminal_row_is_unclassified` |
| M3 `stop()` keeps the listeners | `test_finish_removes_every_listener_it_installed` |
| M4 no decode at the attempt start | `test_boundary_decode_keeps_first_snapshot_when_body_is_evicted_later` |
| M5 undecodable bodies not counted | `test_boundary_decode_keeps_first_snapshot_when_body_is_evicted_later` |
| M6 unbounded end-of-run decode | `test_finish_decodes_a_bounded_number_of_bodies` |
| M7 large integers kept | `test_large_integers_are_left_out_by_name` |
| M8 debug state not recorded | `test_debug_switch_is_recorded_instead_of_observing` |
| M9 post-submit outcome not counted | `test_post_submit_outcome_that_is_not_unconfirmed_has_its_own_counter` |
| M10 receipt navigations not de-duplicated | `test_repeated_receipt_navigation_counts_one_attempt` |

The existing pilot integration tests were not changed. The new keys sit
beside the keys they compare exactly. In two focused runs of
`test_rekap_shadow.py`, two cases failed once each and passed on rerun.
`duplicate_mask-completed-match` also failed on the Forge baseline (F540).
`test_pilot_reports_unavailable_products_without_changing_sale[no_integers]`
failed once with `run_crashed`, no customer attempt and an empty item file.
The Forge `switch_off` failure in F540 had the same shape. The observer had
done nothing beyond registering listeners, and the case passed alone and in
the second full-file run.

The full default suite at `9e67d3e` passed 1,960, skipped 108 and failed
none. Compared by test ID with the earlier candidate at `ef19177`,
`compare_junit` found 0 new failures, 0 new skips, 0 vanished IDs and 0
status changes, and listed the 10 new unit cases as added. Ruff format, Ruff
lint and `mypy .` (367 files) passed.

## Progress

- Implemented and committed the pilot and the owner guide. Implementation
  revision `ef19177`.
- Focused tests, Python checks and mutations passed.
- 2026-12-05: Claude Sonnet 5.5 took over from Codex after Codex reached its
  usage limit. It reran the candidate default suite and recorded the
  comparison in F540.
- R1 fixes committed (section "Review R1 fixes"). The golden master passed in R1 (F541).
- Real-shop field identity, update timing, and the receipt route are pilot
  questions.
