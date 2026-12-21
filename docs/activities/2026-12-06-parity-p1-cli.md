# Parity P1 phase A · Terminal API client (G01)

Branch `refido/parity-p1-cli`, based on local `forge` at `df3ebcb`. Plan: [P1](../plans/2026-12-06-plan-cli-api-gui-parity.md#p1--terminal-api-client-g01-g02). Guide: [Terminal API client](../guides/taskbot-api-cli.md). Phase B (G02, standalone run history) waits for Parity Q5 and was not built.

**Gate.** Parity Q4 has no owner answer in the Q&A file. The coordinator authorized wave 1 on 2026-12-05 from the owner's instruction that every CLI feature be usable from the API and every API feature from the GUI. The work is additive: three new modules, two new test files and a new guide. No route, contract, shared file, dependency or lockfile changed.

## Progress

- [x] Unit tests with a fake transport, red run recorded, then `src/api/terminal_client.py` and `src/api/terminal_commands.py`.
- [x] `scripts/taskbot_api.py` entry point (`uv run --locked python -m scripts.taskbot_api`).
- [x] HTTP tests against `create_app` with mocked controllers on an ephemeral loopback port.
- [x] Eight mutations, each killed and restored.
- [x] Guide `docs/guides/taskbot-api-cli.md` with the command-to-operation table.
- [x] Ruff, mypy (also with the modules added to the strict list locally, then reverted), Markdown lint, full suite against a forge baseline, GUI checks.
- [ ] Integrator: apply the [registration request](#registration-request).

## What was built

| File | Role |
| --- | --- |
| `src/api/terminal_client.py` | Literal-loopback origin check, `urllib` transport with no proxy and no redirects, bearer header (except health), request digest, replay store |
| `src/api/terminal_commands.py` | argparse command table (37 commands for the 36 schema operations; `settings set` adds the PATCH), reviews, confirmation, masking, exit codes |
| `scripts/taskbot_api.py` | Entry point; reads only `TASKBOT_API_TOKEN` and `TASKBOT_API_PORT` from the environment or the dotenv file, exports nothing |
| `tests/unit/test_terminal_client.py` | 137 tests with a fake transport (120 before review RP1) |
| `tests/contract/test_terminal_client_http.py` | 18 tests over real loopback HTTP |
| `docs/guides/taskbot-api-cli.md` | Usage, safety rules, exit codes, command mapping |

Exit codes: 0 success, 2 usage or local refusal (nothing sent), 3 refused (4xx or a redirect), 4 unavailable (5xx, no connection, no reply to a read), 5 ambiguous write (prints the replay key).

`test_command_table_covers_every_schema_operation` builds the app's OpenAPI and requires the command table to cover exactly its 36 operations. It caught the missing `PATCH /v1/settings` row during development.

## Evidence

All commands ran in PowerShell-compatible Git Bash with `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`, `PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright` and a scratch `--basetemp`. No database, worker, port 8765 or shop was used.

**Red run.** `uv run --locked python -m pytest tests/unit/test_terminal_client.py` before the modules existed: `ImportError: cannot import name 'terminal_client' from 'src.api'`, 1 error during collection. The HTTP tests were written after the modules and passed on their first run except two test-setup errors (help output had no console on subparsers; health needed a stubbed transaction), fixed in `39d8b2c`.

**Focused tests.** `uv run --locked python -m pytest tests/unit/test_terminal_client.py tests/contract/test_terminal_client_http.py` → 138 passed.

**Mutations** (`mutate.py` in the scratch folder applied each one, ran both test files, restored the file):

| Mutation | Result | Killed by (examples) |
| --- | --- | --- |
| M1 accept a non-loopback origin | 7 failed | `test_non_loopback_origin_is_refused[...]`, `test_cli_refuses_remote_origin_before_any_request` |
| M2 follow redirects | 1 failed | `test_redirect_is_refused_and_not_followed` |
| M3 skip the body-hash check on replay | 3 failed | `test_replay_with_a_different_body_is_refused_locally`, HTTP replay test |
| M4 print the token (headers) in the debug line | 3 failed | `test_bearer_token_is_sent_and_never_printed`, `test_token_stays_out_of_output_and_server_logs` |
| M5 honor proxy variables | 1 failed | `test_proxy_variables_are_ignored` |
| M6 output unmasked by default | 3 failed | `test_output_is_masked_by_default`, `test_output_is_masked_unless_asked[False]` |
| M7 send no bearer header | 53 failed | `test_every_command_maps_to_its_operation[...]` |
| M8 echo rejected argparse values | 1 failed | `test_token_is_not_accepted_as_an_argument` |

**Static checks** at `f90d65b`: `uv run --locked ruff format --check .` → 384 files already formatted; `uv run --locked ruff check .` → All checks passed; `uv run --locked mypy .` → no issues in 378 source files. With the five new modules added to the strict list locally (not committed): no issues.

**Full suite.** Forge baseline at `df3ebcb` in a detached scratch worktree: 1 failed, 1952 passed, 108 skipped. Candidate at `f90d65b`: 1 failed, 2090 passed, 108 skipped. `python -m scripts.compare_junit baseline.xml candidate.xml`: Vanished 0, Added 138 (all in the two new files), New skips 0, Changed status 2:

- `tests/integration/test_rekap_capture.py::test_capture_stops_before_search_on_blocked_list_or_unknown_route[unknown-detail]` failed on forge (`'login' == 'transaction_detail'`) and passed on the candidate.
- `tests/integration/test_rekap_shadow.py::test_shadow_uses_same_session_without_changing_outcome[duplicate_mask-completed-match]` failed on the candidate (`earlier_explained` 2, expected 1) and passed on forge.

Both are timing-dependent Rekap integration tests in files this package does not touch or import. Three reruns of both test functions (12 cases each) on the candidate: 12 passed, 12 passed, 1 failed and 11 passed. The same three reruns on forge `df3ebcb`: `duplicate_mask-completed-match` failed, then all 12 passed, then `duplicate_mask-completed-match` and `stopped_by_owner-completed_with_errors-None` failed. The shadow test is flaky on forge too, so these flips are not caused by this branch.

**Markdown lint.** `npm exec --offline -- markdownlint-cli2 docs/guides/taskbot-api-cli.md docs/activities/2026-12-06-parity-p1-cli.md docs/plans/2026-11-23-findings.md` → 0 issues.

**GUI.** No GUI file changed. Results of `cargo fmt --check` and `cargo test --locked` in `gui/` are in [GUI checks](#gui-checks).

## F551 — VERIFIED — argparse echoes rejected values in usage errors

Python's argparse prints rejected argument values in its usage errors, such as `unrecognized arguments: --token <value>` or `invalid choice: '<value>'`. A token or customer number typed as an argument by mistake would be printed. The terminal client replaces these values with `<not shown>` or drops the list (`_safe_usage`), and also masks 16-digit numbers. `test_token_is_not_accepted_as_an_argument` kills the mutation that restores the default (M8). Review RP1 found one more echo: an ambiguous abbreviation (`customers search --max=<value>`) printed the option and its value. Since `26b0774` every parser sets `allow_abbrev=False`, so a mistyped option becomes an unrecognized argument, whose values are dropped. `test_abbreviated_options_never_echo_values` and `test_parsers_refuse_abbreviations` kill the mutation that turns abbreviations back on (R4). The other repository CLIs (`import_env_settings.py`, `db_management.py`, `recover_quota`, the DB2 preview) keep the default behavior. They were not audited here.

## F552 — VERIFIED — The replay digest of a small batch can be guessed offline

The replay record holds only a SHA-256 of method, path and body, as the plan requires. A batch with one or a few 16-digit numbers has a small, structured input space, so someone who can read the per-user state folder could recover the numbers by brute force. The file is in the user's private `%LOCALAPPDATA%\TaskBot\api-client` and holds at most 500 keys. A keyed digest (HMAC with a secret kept outside that folder, or Windows DPAPI) would close this. It was not built because the plan specifies a plain SHA-256, and a key in the same folder would not help.

Review RP1 assessed the risk as low. The digest is never printed or sent: only the key goes out as `Idempotency-Key`, and `--verbose` prints no headers. A one-number body needs about 10^11 to 10^12 SHA-256 operations (minutes on a GPU), while two or more numbers are out of reach. Anyone who can read the folder is already that Windows user or an administrator, and can usually read the dotenv file and the database too. The server already keeps an unsalted SHA-256 of the same list (`src/controllers/batches.py`), so the client adds a second copy rather than a new kind of exposure. The coordinator kept the full digest for now. The owner's options:

- **Keep the full SHA-256** (current). The local check refuses any changed body exactly.
- **Truncate the stored digest to 4 hex characters (16 bits).** The server already refuses a reused key with a different body (`idempotency_key_reused`), so the local check only guards against typos. It would still catch a changed body with probability 1 − 2⁻¹⁶, and a brute force would leave about 10^7 candidates per record. This needs a one-line plan change, because the plan names a plain SHA-256.
- **Use an HMAC whose key is protected by Windows DPAPI** (through `ctypes`, no new dependency). The record is then unusable without the user's DPAPI secret. This adds Windows-specific code and also needs a plan change.

The decision is the owner's.

## F553 — VERIFIED — The terminal client accepts fewer origins than the GUI

The GUI (`gui/src/client.rs`, `Origin::parse`) accepts `127.0.0.1`, `[::1]` and `localhost` (pinned to loopback addresses without DNS), `http` and `https`, and an optional port. The terminal client accepts only `http://127.0.0.1:<port>` and `http://[::1]:<port>`, as the P1 brief says ("refuse anything except literal loopback"). Both refuse proxies and redirects. An owner who uses `http://localhost:8765` in the GUI must type `http://127.0.0.1:8765` in the terminal. Aligning the two, in either direction, is a coordinator or owner choice.

F554 and F555 were not used.

## Registration request

For the integrator, to apply mechanically at merge:

1. `pyproject.toml`, mypy strict override list (verified locally to pass):

   ```toml
       "scripts.compare_junit",
       "scripts.taskbot_api",
   ...
       "src.api.run_totals",
       "src.api.terminal_client",
       "src.api.terminal_commands",
   ...
       "test_compare_junit",
       "test_terminal_client",
       "test_terminal_client_http",
   ```

2. `docs/guides/operator-api-guide.md`: after the "Start" section, add one line:

   ```markdown
   From a terminal, every operation is also available through `uv run --locked python -m scripts.taskbot_api`; see the [terminal API client guide](taskbot-api-cli.md).
   ```

3. No change to `app.py`, `routes.py`, `models.py`, `api_worker.py`, migrations, `docs/api/openapi.json`, `gui/contract-projection.txt`, `gui/src/drift.rs`, GUI shell files, `.env.example` or `gui/README.md`. The OpenAPI and the golden master are unaffected because no server code changed.

## Limitations and open items

- No PostgreSQL-backed test: the brief does not require one, and the HTTP tests use mocked controllers. A data-route smoke run against the test database (the existing `client` fixture of `test_api_http.py`) is left to the integrator if wanted.
- The client was not run against a live API with the worker or the dummy shop.
- Interactive confirmation and hidden prompts were tested through injected callables. The real `getpass` and terminal confirmation paths in `scripts/taskbot_api.py` were not exercised in a terminal.
- `settings set` falls back to `"<version>"` when the `ETag` header is missing. OpenAPI does not declare the header, but the route always sends it.

## Review RP1 fixes

Review RP1 (Agent C, approve with nits) reviewed `4bdd658`. The fixes are in `26b0774`, written test-first. The 15 new unit test cases (12 functions) all failed before the change (`rp1-red.txt` in the scratch folder: 15 failed, 122 passed).

| Review item | Fix | Tests |
| --- | --- | --- |
| 1 Token with a control character printed in a traceback | `token()` refuses a token that is not visible ASCII (exit 2, value not printed). `UrllibTransport.send` turns `ValueError` into `InvalidRequestError` with no message or cause; the commands map it to exit 2 | `test_token_with_a_control_character_is_refused_unprinted[environment, prompt]`, `test_transport_turns_an_invalid_header_into_a_silent_error`, `test_invalid_request_from_the_transport_is_usage` |
| 2 `settings set` sent unchanged fields | The review and the PATCH body use the same changed-only dict | `test_settings_set_sends_exactly_the_reviewed_changes` |
| 3 Ambiguous-option echo | `allow_abbrev=False` on every parser (`_Parser.__init__`) | `test_abbreviated_options_never_echo_values` (4 cases), `test_parsers_refuse_abbreviations` |
| 5 Malformed replies raised `KeyError`/`JSONDecodeError` | `run()` maps them, and a non-object settings reply, to exit 4 with a fixed message | `test_malformed_replies_exit_cleanly` (3 cases) |
| 6 Port 0 and control characters in the origin | Refused | `test_port_zero_is_refused`, `test_control_characters_in_the_origin_are_refused` (2 cases) |
| 7 Dedupe review showed only a count | The review lists every pair ID | `test_dedupe_prepare_review_lists_the_pair_ids` |
| 4 F552 | Full digest kept; the assessment and options are recorded in F552 for the owner | — |

Mutations (`mutate_rp1.py`, unit file only), each killed and restored: R1 accept any token (2 failed), R2 let `ValueError` escape the transport (1 failed), R3 send every given setting (1 failed), R4 allow abbreviations (3 failed), R5 accept port 0 (1 failed).

Checks at `26b0774`: focused tests (`tests/unit/test_terminal_client.py`, `tests/contract/test_terminal_client_http.py`) gave 155 passed. `ruff format --check .` reported 384 files already formatted, `ruff check .` reported all checks passed, and `mypy .` found no issues in 378 source files, both with and without the five modules added to the strict list locally. The full suite was not rerun because only the client modules and their tests changed.

## GUI checks

No file under `gui/` changed. In `gui/` at `f90d65b`: `cargo fmt --check` exit 0; `cargo test --locked` → library tests 118 passed, 0 failed, 5 ignored; two other test targets ran 0 tests. Clippy was not run because no Rust code changed.
