# Rekap shadow results in run summaries

Branch `refido/rekap-w3-surface`, based on local `forge` at `f21e6ce`.

## F547 — VERIFIED — Shadow summaries expose aggregate evidence

The operator's `summary.json` and `GET /v1/runs/{run_id}/summary` expose
`rekap_shadow` when `TASKBOT_REKAP_SHADOW=1` and the operator has a readable
`rekap-shadow.json`. The field is omitted when the switch is off or the
artifact is missing, unreadable, outside the operator folder, over the report
reader's 8 MiB limit or missing a counts object. The API reads the original
private artifact and projects it again so summaries written before this
change are also covered. For GUI runs, set the switch in both the API server
and the operator worker's environment.

- `counts` contains `match`, `no_match_yet`, `ambiguous` and `error`.
- `reason_counts` counts known attempt reasons. A known run reason with
  no corresponding attempt counts once. The artifact's `reasons` array
  combines both, so the projection does not double-count attempt reasons.
- `rereads` sums the reread counts across WIB report days.
- `max_visible_after_seconds` is the maximum measured time, or null if no
  attempt has a measurement. A recorded skip can have zero counts, zero
  rereads and a run reason.

The projection uses fixed verdict and reason vocabularies. It ignores
unknown sections, including `pilot_evidence`. The report and API contract
tests inject synthetic customer data and verify that it does not appear
in either output. The HTTP test checks exact legacy response and ETag bytes
with the switch off even when the private artifact still exists. The report
test checks exact file bytes with a frozen clock.

The new tests in `tests/contract/test_rekap_summary.py` failed on the
original code. The report had no block, and the API returned 304 because
adding a private artifact did not change the representation. Both tests
passed after the projection was wired in.

## F548 — VERIFIED — The GUI displays shadow evidence in the run view

The optional read-only **Rekap shadow check** section shows verdict counts,
reason counts, rereads and the longest measured delay when available. The
older API fixture still renders without the section. The new AccessKit test
failed on the missing section before the GUI change and passed afterward.
The OpenAPI snapshot, optional aggregate schema check and generated GUI
contract projection cover the field.

## F549 — VERIFIED — The harness callbacks return without closing the socket

The current and archived harness entry points leave newly routed WebSockets
unconnected, matching F529 and DEC-057. The offline test extracts both
registered callbacks and invokes them with a mock route. Both original
callbacks failed because they called `close()`. The replacements return
`None` with zero route calls. This check runs without PostgreSQL, an archived
matrix run or a browser.

## F550 — VERIFIED — Glossary follows the Rekap decisions

The glossary documents automatic GET-only shadow reads under DEC-056 and
defines Rekap reconciliation, shadow check and the planned Unverified
continuation status under DEC-060.

## Mutation results

Each mutation was applied in this worktree, tested with the matching focused
pytest file, and restored before the next run. Each exited 1 with a failing
test assertion.

| Mutation | Tests that killed it |
| --- | --- |
| Bypass the off switch | Report and API byte compatibility |
| Accept arbitrary reason strings | Report and API aggregate and privacy checks |
| Copy `pilot_evidence` to the summary | Report aggregate and privacy check |
| Use the last visibility delay | Report and API maximum-delay checks |
| Take the largest day's rereads | Report and API total-reread checks |
| Serialize an absent API block as null | API omission and byte compatibility |
| Close the current harness socket from the callback | Current harness callback |
| Close the archived harness socket from the callback | Archived harness callback |

## Verification

Python tests used `PYTHON_DOTENV_DISABLED=1`, an isolated `LOCALAPPDATA`,
a separate pytest base directory and
`PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`.
The database opt-in variable `TASKBOT_QUOTA_TEST_DB` was unset.

| Command | Result |
| --- | --- |
| `uv sync --locked` | Installed from the existing lockfile |
| `uv run --locked python -m pytest tests/contract/test_rekap_summary.py tests/contract/test_api_openapi.py tests/contract/test_api_run_summary.py tests/contract/test_reporter_aggregation.py --basetemp tmp-w3-focused-final -q --tb=line` | 55 passed |
| `uv run --locked python -m pytest tests/harness/test_websocket_isolation.py tests/harness/test_loopback.py --basetemp tmp-w3-harness-green -q` (before R3 moved the first file to `tests/unit/test_harness_websocket_isolation.py`) | 7 tests and 10 subtests passed |
| `uv run --locked python scripts/export_openapi.py` | Regenerated 30 paths |
| `cargo fmt --check` | Passed |
| `cargo clippy --all-targets --locked -- -D warnings` | Passed |
| `cargo clippy --all-targets --locked --features bench -- -D warnings` | Passed |
| `cargo clippy --all-targets --locked --features fixture -- -D warnings` | Passed |
| `cargo test --locked regenerate_api_contract_projection -- --ignored` | Regenerated the GUI projection |
| `cargo test --locked` | 118 passed, including both drift tests and the new AccessKit test, 5 ignored |
| `cargo build --release --locked` | Passed |
| `npm exec --offline -- markdownlint-cli2 docs/guides/glossary.md docs/activities/2026-12-06-rekap-shadow-surfaces.md docs/plans/2026-11-23-findings.md` | 0 issues |

## Full suite compared with forge

Claude Sonnet 5.5 took over from Codex after Codex reached its usage limit
and ran this comparison. The baseline ran in a separate detached worktree at
`forge` `f21e6ce`, and the candidate ran in this worktree at `22b64cf`. Both
used the isolation settings above, a scratch `--basetemp` and
`uv run --locked python -m pytest -q --junitxml <file>`.

| Run | Result |
| --- | --- |
| `forge` `f21e6ce` | 1939 passed, 108 skipped |
| This branch | 1941 passed, 108 skipped |
| `python -m scripts.compare_junit <forge.xml> <branch.xml>` | 0 new failures, 0 vanished, 0 new skips, 0 status or message changes; 2 added tests |

The comparison exits 1 by design because of the two added tests in
`tests/contract/test_rekap_summary.py`. The 108 skips are the PostgreSQL
tests, which are skipped on both sides because `TASKBOT_QUOTA_TEST_DB` is unset.
After the takeover, `ruff format --check`, `ruff check`, `mypy .`,
`cargo fmt --check` and `cargo test --locked` (118 passed, 5 ignored) were
run again and passed.

## Review R3 follow-up

Review R3 approved `7c8a50e` with one should-fix item and four nits. The
fixes are in `94257b1` (code and tests) and `835dea3` (glossary).

1. **Import boundary (should fix).** The reader moved to
   `src/shared/rekap_shadow_summary.py`, and the bounded snapshot read moved to
   `src/shared/report_snapshot.py`. The reporter imports the shared module, and
   `src/api/rekap_shadow_summary.py` re-exports it for the API. The API modules
   now take `read_report_snapshot` and `SnapshotTooLargeError` from `shared`.
   `tests/unit/test_import_boundaries.py` checks that no module under
   `business_workflow`, `reporting`, `database` or `shared` imports `src.api`.
   It also checks that loading the reporter and the account runner leaves
   `src.api` out of `sys.modules`. Before the move, the `reporting` case and
   the transitive check failed.
2. **Reason allowlist.** `tests/unit/test_rekap_reason_vocabulary.py`
   scans the runner modules (`rekap_*.py` and `account_runner.py`) with `ast`.
   It collects codes from `RekapError(...)`, `skip`/`_skip`, `reasons.add`,
   `reason=` keywords, `"reason"` dict values, `failure` assignments and
   `reason in (...)` tuples. The test asserts that the allowlist equals that
   set, so a new code in either place fails the test. The scan also checks
   that each emit form still finds a known code.
3. **Contained reader failure.** `_write_meta` catches any exception from
   the reader and logs only the exception type. A corrupt artifact, a
   directory in place of the artifact, and a reader that raises each still
   write `summary.json`, with the same bytes as the summary without the
   block. The raising case failed before the change.
4. **Harness test in the default suite.** The WebSocket check moved to
   `tests/unit/test_harness_websocket_isolation.py`. It adds `tests/harness`
   to `sys.path` with `monkeypatch.syspath_prepend`, as
   `tests/integration/test_rekap_shadow.py` does, so the default suite runs it.
5. **Glossary.** The Rekap Penjualan row links the Modernization Q10 owner
   answer again, next to the shadow check note.

### Mutations for the follow-up

Each mutation was applied to the committed tree, run against the matching
test file, and reverted with `git checkout`.

| Mutation | Result |
| --- | --- |
| Remove `shop_throttled` from the allowlist | Killed: vocabulary test |
| Add an allowlist code that the runner never emits | Killed: vocabulary test |
| The reporter imports the reader from `src.api` again | Killed: both import-boundary checks |
| Narrow the reader guard to `OSError` | Killed: reader-raises case |
| `entry.py` closes the socket again | Killed: harness test in `tests/unit` |

### Verification for the follow-up

| Command | Result |
| --- | --- |
| `uv run --locked ruff format --check .` | 379 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | Success, 373 source files |
| Markdown lint on the glossary and this note | 0 issues |
| Focused tests (new files, `test_rekap_summary`, API summary, totals, OpenAPI, reporter aggregation, harness loopback) | 87 passed, 10 subtests passed |
| Full default suite at `835dea3` | 1953 passed, 108 skipped |
| `python -m scripts.compare_junit` against the `22b64cf` run | 0 new failures, 0 vanished, 0 new skips, 0 status or message changes; 12 added |

No GUI files changed, so `cargo test` was not rerun.

## Progress

- Done: commits `d203170` (surfaces) and `22b64cf` (harness and glossary),
  `7c8a50e` (evidence), the R3 follow-up commits `94257b1` and `835dea3`,
  and this note's update.
- The shared PostgreSQL cluster, the database-backed golden master and
  real-shop behavior are outside this worker's verification.
