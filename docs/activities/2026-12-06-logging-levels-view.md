# Read-only logging levels in the API and GUI (package LG1)

Branch `refido/parity-lg1-logging`, based on local `forge` at `86eb545`.
Plan: section 7 of
[`2026-12-06-plan-manual-correction-and-logging.md`](../plans/2026-12-06-plan-manual-correction-and-logging.md).
Decisions: DEC-063 (Parity Q10a–f), DEC-064 (Logging Q1).

## Progress

- Done: resolver, route, Python tests, GUI wire type, read, view, fixture and
  GUI tests, mutations.
- Done: GUI checks (`cargo fmt`, both clippy runs, `--lib`, `cargo test`).
- Done: Ruff, mypy, focused tests.
- Done: full-suite comparison with a `forge` baseline (see Verification).
- Open for the integrator: everything under
  [Registration request](#registration-request).

## What was built

| File | Role |
| --- | --- |
| `src/shared/logging_levels.py` | `effective_run_levels(environ)`: console and file level plus origin. Reads only `LOG_LEVEL` and `LOG_FILE_LEVEL`. |
| `src/api/http/diagnostics_routes.py` | `GET /v1/diagnostics/logging`, `register_diagnostics(app, environ)`. |
| `tests/unit/test_logging_levels.py`, `tests/contract/test_api_diagnostics.py` | Python tests. |
| `gui/src/diagnostics.rs`, `diagnostics_view.rs`, `diagnostics_tests.rs`, `gui/src/fixture/diagnostics.rs` | GUI wire type, read, wording, card, fixture and tests. |

The route is **not registered** unless `TASKBOT_API_DIAGNOSTICS` is 1 or TRUE
in the mapping passed to `register_diagnostics`. With it off the answer is the
same 404 as for any unknown path, and the OpenAPI document is unchanged (a test
compares the two documents). The handler also checks the switch, so a router
mounted without registration still answers 404. The response carries
`Cache-Control: no-store`. It opens no database context (a test asserts the
context factory is never called).

## F637 — VERIFIED — A blank level is the run's default, not an invalid level

`api_worker.bootstrap_environment` passes a key to the run child only when its
value is not blank (`source.get(key, "").strip()`). So a blank `LOG_LEVEL` in
the configuration gives a run `INFO`, not the loguru error that
`os.getenv("LOG_LEVEL", "INFO")` alone would suggest. The resolver follows the
child's environment and reports blank as `default`. The test table runs the
real `bootstrap_environment` and then `configure_logging` for the same inputs.

## F638 — VERIFIED — A level with surrounding spaces is invalid

The child receives the value unstripped, and `configure_logging` only
upper-cases it. `" info"` therefore reaches loguru as `" INFO"` and is
refused. The resolver reports it as `unrecognized` and does not strip it
(mutation "strip value" is killed by the table row for `" info"`). Names that
are not levels (`VERBOSE`, `10`) fail the same way and are reported as
`unrecognized` with `level: null`; the raw value is never echoed.

## F639 — VERIFIED — The levels are applied by sink, so a test cannot read them back from the log

`configure_logging` writes its `logging.configured` record at INFO. With a
file level above INFO (for example `ERROR`) the record is not written to the
file sinks, so the plan's "read the `logging.configured` record" check fails
for those cases (first run: 6 of the table's cases failed with
"logging.configured was not written"). The test instead wraps `logger.add` and
records the `level` argument of each sink, which is exactly what loguru
validates. The first sink is the console, the other three share the file level.

## F640 — PARTIAL — The Settings card cannot be shown until the integrator wires it

The GUI modules compile and are tested, but the Settings page, the model and
the fixture router are integrator files. Until they are wired the card has no
caller, so `diagnostics.rs` and `diagnostics_view.rs` carry
`#![cfg_attr(not(test), allow(dead_code, reason = "..."))]`. Remove it when
wired. The fixture module is included by `#[path]` in the tests for the same
reason.

## F644 — VERIFIED — An earlier test leaves an event loop running in the main thread

The first test that leaves it is
`tests/unit/test_customer_data_close_wrapper.py::test_browser_customer_close_wrapper_keeps_nib_independent[chromium-absent]`
(test 130 of 2312). It requests `synthetic_page` (`tests/conftest.py`), which
uses pytest-playwright's `new_context`. That starts the plugin's session-scoped
`playwright` fixture (`sync_playwright().start()`, stopped only at teardown),
and sync Playwright keeps its asyncio loop marked as running in the main thread.
The loop is still set until the last test of the session. So every later test
that calls `asyncio.run` on the main thread fails with "cannot be called from a
running event loop", although it passes when run alone. The test itself is not
wrong: it is only the first user of the shared fixture. A test that needs its
own loop must run it on another thread, as `test_api_diagnostics.py` does.

Evidence: a temporary pytest plugin (not committed) compared
`asyncio._get_running_loop()` before and after each test in a full run. It
logged two changes: none to a running `ProactorEventLoop` in the test above,
and back to none in
`tests/integration/test_rekap_shadow.py::test_pilot_caps_stock_samples_while_preserving_boundaries`,
the last test collected.

## Verification

Environment: `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`, scratch
`--basetemp`, `PLAYWRIGHT_BROWSERS_PATH` set. `UV_CACHE_DIR` pointed at the
normal uv cache: with the scratch `LOCALAPPDATA` uv re-downloaded every
package and `uv sync --locked` did not finish in 25 minutes; with the normal
cache it took 4 seconds.

### Red then green

Implementation files moved aside, then:

```text
ModuleNotFoundError: No module named 'src.api.http.diagnostics_routes'
2 errors during collection
```

With the implementation: `51 passed` (then `52` after adding the handler-only
test below).

The project has no HTTP test client installed (`starlette.testclient` needs
`httpx2`, and dependency changes are out of scope), so the contract test calls
the ASGI app directly through a small helper in the test file.

GUI: the first `cargo test` compile failed on one test (`&str` vs `String`);
after that fix all 15 tests passed on the first run. There was no separate red
run of the Rust tests; the Rust mutations below show the tests detect their
guards.

### Mutations (Python, 9 run)

| Mutation | Result |
| --- | --- |
| Echo the raw value (`LevelSetting(raw, ...)`) | killed, 9 failed |
| Read `LOG_ROTATION` instead of `LOG_LEVEL` | killed, 18 failed |
| Skip the switch check in `register_diagnostics` | killed, 2 failed |
| Skip the switch check in the handler only | **survived** at first, because registration already gates. Added `test_handler_refuses_when_the_router_is_mounted_without_the_switch`; the mutation is now killed (1 failed) |
| Read `os.environ` instead of the passed mapping | killed, 4 failed |
| Treat a blank value as set | killed, 2 failed |
| Strip the value before upper-casing | killed, 1 failed |
| Drop `Cache-Control: no-store` | killed, 1 failed |
| Drop the bearer dependency | killed, 3 failed |

"Put the route on `/v1/health`" is covered by
`test_route_is_not_on_the_health_endpoint` (the health path in OpenAPI holds no
level data and no `/v1/health/logging` path exists). I did not run it as a code
mutation because the route has no health-router wiring to move.

### Mutations (GUI, 2 run)

| Mutation | Result |
| --- | --- |
| Show any level name (remove the allow-list filter) | killed: `a_name_outside_the_list_is_never_shown_even_if_the_api_sent_it` |
| Treat a 404 like any failure (remove the hidden branch) | killed: `a_404_hides_the_card` |

### Focused checks

```text
uv run --locked python -m pytest tests/unit/test_logging_levels.py tests/contract/test_api_diagnostics.py --basetemp <scratch> -q
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked mypy --strict src/shared/logging_levels.py src/api/http/diagnostics_routes.py
```

Observed: focused tests pass; Ruff format and check pass (ruff format
reformatted my three new Python files once, nothing else); `mypy .` reports
"no issues found in 386 source files". `mypy --strict` on the two new modules
reports no error in them (it does list 46 existing errors in imported
modules, which the strict list does not cover).

GUI, in `gui/`:

```text
cargo fmt --check                                              ok (after cargo fmt on my files)
cargo clippy --all-targets --locked -- -D warnings             ok
cargo clippy --all-targets --locked --features fixture -- -D warnings   ok
cargo clippy --lib --locked -- -D warnings                     ok
cargo test --locked                                            187 passed, 0 failed, 5 ignored
```

**F564 flake.** The first `cargo test --locked` ran while the Python suite was
running and failed once:
`backend::tests::monitor_requires_confirmation_for_running_and_queued_work`
(`backend_tests.rs:185`), 186 passed and 1 failed. Run alone straight
afterwards it **failed again** (0 passed, 1 failed, 11 s) with the machine
still loaded. A second full `cargo test --locked` then passed (187 passed).
Both results are recorded; I did not change the test.

### Full suite against a `forge` baseline

### Full-suite result

Baseline: `forge` at `86eb545` in a separate worktree. Candidate: this branch.

```text
uv run --locked python -m pytest --basetemp <scratch> --junitxml <file> -q
uv run --locked python -m scripts.compare_junit base.xml cand.xml
```

| Run | Result |
| --- | --- |
| Baseline (`forge`) | 2149 passed, 109 skipped, 0 failed (2258 total) |
| Candidate, first run | 2183 passed, 18 failed, 109 skipped. All 18 were my new `test_api_diagnostics.py` tests: `asyncio.run() cannot be called from a running event loop`. Another test in the full suite leaves a loop running in the main thread. The tests passed when run alone, so this only showed in the full suite. |
| Candidate, after the fix (the ASGI helper runs on its own thread) | 2201 passed, 109 skipped, 0 failed (2310 total) |

`compare_junit` on the final run: 0 new failures, 0 vanished, 0 changed
status, 52 added tests (all mine). The PostgreSQL contract tests are in the
109 skipped, as in the baseline: this worker did not use the PostgreSQL
cluster.

### After the review fixes (RLG1)

Python source at `72e7f23`; the later commit changes only documents and adds the
registration patch.

| Check | Result |
| --- | --- |
| Full suite (`pytest`, with the loop watcher of F644) | 2203 passed, 109 skipped, 0 failed (the 2 added tests are for review items 3 and 4) |
| Those 2 tests against `diagnostics_routes.py` from `6c4f71c` | 2 failed |
| Python registration applied temporarily, without the `Mapping` import | `ruff check .` 1 error, `mypy .` 1 error |
| The same with the import and both modules strict | Ruff format and check pass; `mypy .` no issues in 386 files; 110 passed, 15 skipped in the four logging and API test files |
| GUI wiring tests before the wiring | compile failure (missing methods, field and fixture module) |
| GUI with the registration patch applied | `cargo fmt --check` ok; the three clippy runs ok; `cargo test --locked` 192 passed, 0 failed, 5 ignored |
| Patch on the clean branch | `git apply --check --ignore-whitespace` ok; the patch is not left applied |

## Registration request

For the integrator, to apply mechanically at merge.

**`src/api/http/app.py`** and **`api_server.py`** (the start mapping):

```python
# app.py, imports: replace `from collections.abc import Callable` with
from collections.abc import Callable, Mapping

# and add
from src.api.http.diagnostics_routes import register_diagnostics

# create_app signature: add a keyword
    environ: Mapping[str, str] | None = None,

# create_app, after app.include_router(recovery_router)
    if environ is not None:
        register_diagnostics(app, environ)
```

```python
# api_server.py main(): `source` is the mapping loaded at start
    app = create_app(
        context,
        token=settings.token,
        docs_enabled=settings.docs_enabled,
        environ=source,
    )
```

`register_diagnostics` keeps only `TASKBOT_API_DIAGNOSTICS`, `LOG_LEVEL` and
`LOG_FILE_LEVEL` from the mapping in `app.state`, so passing `source` is safe.
Without the `Mapping` import, `ruff check .` and `mypy .` each report one error.

**`.env.example`**, next to `TASKBOT_API_DOCS`:

```text
# 1 shows the effective logging levels at GET /v1/diagnostics/logging (read-only).
TASKBOT_API_DIAGNOSTICS=0
```

**`pyproject.toml`** strict list: add `src.shared.logging_levels` and
`src.api.http.diagnostics_routes`.

**`docs/api/openapi.json`**: unchanged. The coordinator decided that it stays
the all-switches-off document. At integration a second generated document, with
every switch on, feeds the GUI contract projection.

**GUI** (all integrator files): apply
[`2026-12-06-logging-levels-registration.patch`](2026-12-06-logging-levels-registration.patch)
from the repository root:

```text
git apply --ignore-whitespace docs/activities/2026-12-06-logging-levels-registration.patch
```

It needs the `mod` lines of commit `408f6a7`, which stay on this branch. It
contains:

- `app.rs`: one probe thread, started the first time Settings is open after an
  unlock.
- `controller.rs`, new `controller/diagnostics.rs`, `model.rs`: when to ask,
  where the answer goes, and the reset on lock. The answer is matched to the
  session the probe started in, because every navigation raises the session.
- `read_view.rs`: the card below the Settings cards.
- `fixture.rs`: `Scenario::Diagnostics`, the scenario names and the route. Every
  other scenario answers 404, like a backend with the switch off.
- `diagnostics.rs`, `diagnostics_view.rs`: the `dead_code` allowances removed.
- `diagnostics_tests.rs`: the `#[path]` module replaced and three wiring tests
  added.

**P12 overlap.** After P12's registration patch, a plain `git apply` fails. Use
`git apply --3way --ignore-whitespace` (P12's changes must be committed first).
Observed: conflicts in `app.rs` and `controller.rs` only. Both sides add
independent code, so keep both. In `app.rs` the two probe functions share some
lines, so keep each function whole. The combined result was not compiled.

**Docs**: `docs/guides/operator-api-guide.md` (the route, the switch, the
response and "levels the API process read at start") and `gui/README.md`.

## Limitations and open questions

1. Decided by the coordinator: `docs/api/openapi.json` stays the
   all-switches-off document (see the Registration request).
2. The worker's own levels are not read: only the mapping the API loaded at
   start (Logging Q1). A worker started with another environment is not
   reflected. `source` says so.
3. The GUI card also shows a fourth line, "Launcher output: INFO, fixed",
   because the API returns it; the plan's GUI text lists three lines.
4. The Indonesian wording is not provided; labels are English like the rest of
   the GUI.
5. A failed read stays on the card until the next lock and unlock; the probe
   is not repeated.
6. No end-to-end run against a live API and the real GUI window; the checks are
   unit, ASGI-level and egui kittest tests only.
