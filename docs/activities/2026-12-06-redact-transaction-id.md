# Redact receipt transaction IDs in logs and reports (Operator API Q23)

Branch `refido/redact-transaction-id`, based on local `forge` at `4e87a42`.
The owner approved Q23 on 2026-12-06 (DEC-062). This branch is merged only
after the Monday 2026-12-08 pilot, so the pilot runs on unchanged code.

## Progress

- [x] Tests first: `tests/unit/test_receipt_id_redaction.py` (22 cases). Before
      the fix 14 failed, 8 passed (the 8 are the "unchanged" cases).
- [x] Fix in `src/shared/privacy.py` (`_RECEIPT_QUERY_PATTERN`, applied in
      `sanitize_text`). Committed as `c10b912`.
- [x] Mutations M1 to M8, all killed.
- [x] Ruff format, Ruff check and mypy clean.
- [x] Full suite against the `forge` baseline: see "Verification".
- [x] Golden master passed, see "Verification". The coordinator granted the already running cluster, so it was not started or stopped; it was released still running.

## F601 — VERIFIED — `sanitize_text` left the receipt `transactionId` value intact

Before the change `sanitize_text` redacted emails, labeled secrets
(`pin`, `token`, ...), registered private values and customer numbers, but not the
`transactionId=<uuid>` query of the receipt page URL. The 14 failing cases
showed the value surviving in `sanitize_text`, `sanitize_log_value`,
`sanitize_public_value`, the JSON application log record (`url` extra) and
the CSV, JSONL and workflow-event files written by `TransactionReporter`.

The fix adds `_RECEIPT_QUERY_PATTERN`. It keeps the parameter name and
replaces only the value with `<redacted>`, the marker the sanitizer already
uses. It matches the name case-insensitively after `?`, `&`, `;` or `#`, at
the start of a line, or after the same characters percent-encoded once or
twice (`%3F`, `%26`, `%23`, `%253F`, `%2526`) or JSON-escaped (`\u0026`,
`\u003f`, `\u0023`). The `=` may be `%3D`, `%253D` or `\u003d`. The value is
limited to unreserved URL characters (`A-Za-z0-9._~-`) and percent triplets,
and it stops at an encoded `&` or `#`. A following `;note=keep`, a `)` or `,`
and the closing quote of a JSON string (also JSON inside a JSON string) stay
intact. An empty value, a different parameter (`transactionIdUnique=`,
`mytransactionId=`) and URLs without the parameter stay byte-identical, and
a second pass changes nothing. A JSON body key (`"transactionId": "<id>"`)
is not a URL and is not covered.

## F602 — VERIFIED — Every sink written by default goes through the sanitizer

Audit of each place that writes a URL, by code reading plus the new tests.
Review RQ23 found three raw outputs the first audit missed; they are listed
at the end of the table:

| Sink | Path | Sanitizer |
| --- | --- | --- |
| Application JSON log, extra `url` | `logging_utils` patcher → `sanitize_log_value` | `sanitize_text` |
| Application JSON log, message and exception text | `_inject_default_event` | `sanitize_text` |
| CSV and JSONL report rows, `url` column | `file_writer.py` | `sanitize_text` |
| Retry events | `record_retry` | `sanitize_text` |
| Workflow events | `record_workflow_event` | `sanitize_text` |
| Database sync payload | `report_syncer.py` | `sanitize_text` (and `url` is excluded) |
| Session export `final_url`, XHR log lines | `sanitize_public_value`, logger | `sanitize_text` |
| Interaction diagnostics URLs | `sanitize_diagnostic_url` | drops the whole query already |
| Run summary and API responses | no URL field is read | not applicable |
| Opt-in Playwright trace `artifacts/traces/<op>/trace.zip` (`interaction_diagnostics.py`, `tracing.start` and the trace write) | raw by design | none; opt-in debug, local only, holds the receipt URL and page when the trace spans the receipt |
| Failure screenshot (`transaction_records.py`) and opt-in debug screenshots (`interaction_debug/`) | raw by design | none; images of the page, local only (file names carry no URL) |
| Session export `xhr`, `storage_state` and `web_storage` files (`export_service.py`) | raw by design | none; written at login capture, local only, not on the receipt page |

The three raw outputs were there before this branch, need an opt-in switch
or the session capture, and were not changed here; the owner may decide
whether the trace needs a warning. No default sink needed a separate fix,
so no other source file changed. The page URL
that the browser navigates to and that the receipt recorder reads in memory
is not touched: only text on its way to output is sanitized.

## F603 — VERIFIED — Switch-off output changes only for strings with `transactionId=`

Any string without that query key passes through the new pattern unchanged,
so report and log bytes change only on the paths named in F580: every
confirmed-sale outcome log record, and the CSV/JSONL `url` column when return
home and recovery fail or an unconfirmed result is read after the shop moved
to the receipt route. Existing log files and reports on disk were not
touched. The `refido/rekap-p2-receipt` strict xfail pin for F580 should lose
its marker and the `PREEXISTING_OUTCOME_LOG` exemption when that branch is
merged with this one.

## Mutations

First round (original pattern):

Each applied alone to `src/shared/privacy.py`, then restored.

| Mutation | Result |
| --- | --- |
| M1 drop case-insensitivity | killed, 2 tests |
| M2 drop the encoded prefixes | killed, 2 tests |
| M3 drop the encoded `=` | killed, 2 tests |
| M4 redact the parameter name too | killed, 14 tests |
| M5 value pattern eats the rest of the text | killed, 4 tests |
| M6 no `?`/`&` prefix required | killed, 1 test (`mytransactionId`) |
| M7 remove the substitution | killed, 14 tests |
| M8 also redact an empty value | killed, 2 tests |

Review RQ23 follow-up, against the revised pattern (24 more cases in the
test file, 41 focused cases in all):

| Mutation | Result |
| --- | --- |
| R2 drop `%23` from the prefix (survived the first round) | killed, 1 test |
| R9 drop the double-encoded `%25` from the prefix | killed, 2 tests |
| R10 drop the double-encoded `%25` from `=` | killed, 2 tests |
| R11 drop the JSON-escaped prefix | killed, 2 tests |
| R12 drop the JSON-escaped `=` | killed, 1 test |
| R13 drop the start-of-line prefix | killed, 2 tests |
| R14 drop the `%2526` stop in the value | killed, 1 test |
| R15 value takes `;` and `)` | killed, 2 tests |
| R16 value takes a backslash | killed, 2 tests |
| R17 drop `(?m)` | killed, 1 test |

## Verification

Run with `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`, a scratch
`--basetemp` and `PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`.

```powershell
uv sync --locked
uv run --locked python -m pytest tests/unit/test_receipt_id_redaction.py tests/unit/test_privacy.py tests/unit/test_logging_utils.py
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
```

Results: 31 focused cases passed; Ruff format, Ruff check and mypy were clean.

Full default suite, run on `forge` `4e87a42` (a detached worktree) and on this
branch, each with `python -m pytest --junitxml`, then compared by test ID:

```powershell
uv run --locked python -m scripts.compare_junit base.xml new.xml
```

Baseline 2149 passed, 109 skipped. This branch 2171 passed, 109 skipped.
`compare_junit`: 0 failing IDs before and after, 0 new failures, 0 vanished,
0 new skips, 0 changed status or message, and 22 added IDs (the new tests).

Golden master, with the PostgreSQL test cluster at `127.0.0.1:55432`
(running when granted; port 5432 never touched):

```powershell
tests/harness/replay_external.ps1 -Mode golden -Output <fresh dir under phase1-pg18/verification>
```

Exit 0: 7 case pairs, 56 business file comparisons, both operator tables,
diagnostic signatures and raw comparisons all passed; the second drain was
identical and 14 disposable databases were dropped. No difference to report.
The only differing files per pair were the application log files
(`application.jsonl`, `application.log`, `database/database_events.jsonl`),
which the harness always lists and does not treat as business files.
Markdownlint on this note and the findings index reported 0 issues.

### Review RQ23 follow-up

Revision `0d0747d`. Focused: 41 cases passed (`test_receipt_id_redaction.py`,
`test_privacy.py`, `test_logging_utils.py`). Ruff format, Ruff check, mypy and
Markdownlint are clean. Full default suite, compared by test ID with the
`forge` `4e87a42` baseline above: 2181 passed, 109 skipped; `compare_junit`
shows 0 failing IDs, 0 new failures, 0 vanished, 0 changed and 32 added IDs
(the test file). The golden master and the PostgreSQL cluster were not rerun
or used: the golden shop never shows a receipt URL, so it cannot exercise
this change.
