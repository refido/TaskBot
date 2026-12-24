# Terminal API client · Use the operator API from a terminal

`scripts/taskbot_api.py` gives every operator API operation a terminal command, so the CLI covers what the API and the desktop GUI do (parity plan [P1, G01](../plans/2026-12-06-plan-cli-api-gui-parity.md#p1--terminal-api-client-g01-g02)). It uses only the existing routes and changes nothing on the server. Start the API first ([operator API guide](operator-api-guide.md)). Commands are for Windows PowerShell in the project folder.

```powershell
uv run --locked python -m scripts.taskbot_api [OPTIONS] GROUP COMMAND [ARGUMENTS]
uv run --locked python -m scripts.taskbot_api runs --help
```

## Safety rules

- **Origin.** `--origin` takes a literal loopback address with a port, `http://127.0.0.1:<port>` or `http://[::1]:<port>`. Anything else, including `localhost`, another host, `https`, port 0, a user name, a path, a query or a control character, is refused before anything is sent. Without `--origin` the client uses `http://127.0.0.1:<TASKBOT_API_PORT>` (default 8765). The client ignores proxy variables and never follows a redirect.
- **Token.** It comes from `TASKBOT_API_TOKEN` (process environment or the project dotenv file) or, when that is empty, from a hidden prompt. There is no token argument, and a token with anything other than visible ASCII characters is refused without being printed. `health` needs no token.
- **Credentials.** `operators set-credentials` and `operators create --with-credentials` ask for the email and PIN with hidden prompts. They are never arguments and never printed.
- **Customer numbers.** `batches create --input`, `runs start-all --input`, `customers search --numbers` and `customers db2-manual --numbers` read them from a file or from stdin (`-`), never from arguments. Entries are separated by commas or line breaks; spaces around an entry and blank entries are dropped. Reviews show counts only.
- **Masked output.** Every 16-digit number in the output is masked (`999900****000042`), even when the API returns it in full because `mask_nik` is off. `--show-numbers` prints the API's values. `recovery reveal` prints the one number the rate-limited reveal route returns and nothing else.
- **Reviewed writes.** Every write prints a review on stderr and asks for confirmation. `--yes` skips the question. When an input comes from stdin, `--yes` is required.
- **Replay.** Batch, run and deduplication writes send a new `Idempotency-Key` and print it. If no reply arrives (exit 5), resend the same command with `--replay-key KEY`. The client resends only if a local record holds that key with the same SHA-256 of method, path and body; a different body, operator or unknown key is refused without sending. The record keeps the key and the digest only, never the body, in `%LOCALAPPDATA%\TaskBot\api-client\replay-keys.json` (last 500 keys).
- **Settings.** `settings set FIELD=VALUE ...` reads the current settings and `ETag`, shows each change as `old -> new`, and sends only the changed fields with `If-Match`. If the settings changed meanwhile (412), it prints the server state and stops; run the command again after checking it. Values are JSON (`true`, `null`, `3`); anything else is sent as text. An invalid [wait time](operator-api-guide.md#wait-times) is saved as its default: the review says so before you confirm, and `warnings` in the output names it.

## Global options

| Option | Effect |
| --- | --- |
| `--origin URL` | API origin (literal loopback only) |
| `--yes` | Send writes without asking |
| `--format json\|table` | Output as indented JSON (default) or a simple table |
| `--show-numbers` | Do not mask 16-digit numbers in the output |
| `--verbose` | Print one `METHOD path -> status` line per request on stderr (no headers or token) |

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success (2xx, or 304 for a conditional summary read) |
| 2 | Usage error, local refusal or declined confirmation; nothing was sent. Options cannot be abbreviated |
| 3 | Refused by the API (4xx) or answered with a redirect |
| 4 | Unavailable: 5xx, no connection, no reply to a read, or a reply that is not valid JSON |
| 5 | Ambiguous write: sent, no reply. The message prints the replay key when there is one |

## Commands and API operations

`!` marks a required argument. Filters and paging have the API's names and limits; the API validates them.

| Command | Operation |
| --- | --- |
| `health` | GET `/v1/health` |
| `settings get` | GET `/v1/settings` |
| `settings set FIELD=VALUE…!` | GET `/v1/settings`, then PATCH `/v1/settings` with `If-Match` |
| `settings history [--limit]` | GET `/v1/settings/history` |
| `operators list` | GET `/v1/operators` |
| `operators get OPERATOR!` | GET `/v1/operators/{operator_id}` |
| `operators create OPERATOR! --name! [--table] [--inactive] [--with-credentials]` | POST `/v1/operators` |
| `operators edit OPERATOR! [--name] [--table] [--active true\|false]` | PATCH `/v1/operators/{operator_id}` |
| `operators remove OPERATOR!` | DELETE `/v1/operators/{operator_id}` |
| `operators set-credentials OPERATOR!` | PUT `/v1/operators/{operator_id}/credentials` |
| `customers preview OPERATOR! [--limit] [--first-processing-day]` | GET `/v1/operators/{operator_id}/queue-preview` |
| `customers daily OPERATOR! [--day] [--limit] [--offset]` | GET `/v1/operators/{operator_id}/daily` |
| `customers anomalies OPERATOR! [--limit] [--offset]` | GET `/v1/operators/{operator_id}/anomalies` ([three-month rule](three-month-rule.md)) |
| `customers return OPERATOR! REVIEW! --fingerprint VALUE!` | POST `/v1/operators/{operator_id}/anomalies/{review_id}/return` |
| `customers search [--operator]… [--area] [--status]… [--exclude-status]… [--status-code]… [--quota-min] [--quota-max] [--max-quota-min] [--max-quota-max] [--updated-from] [--updated-to] [--sort] [--limit] [--offset] [--numbers FILE]` | POST `/v1/customers/search` (a read) |
| `customers counts` | GET `/v1/customers/status-counts` |
| `customers db2 OPERATOR! [--area inside\|outside] [--first-processing-day] [--inside-sales] [--outside-sales] [--outside-state open\|closed] [--limit] [--offset]` | GET `/v1/operators/{operator_id}/db2-preview` (needs `TASKBOT_API_DB2_PREVIEW=1`) |
| `customers db2-manual OPERATOR! --numbers FILE! [area and outside options]` | POST `/v1/operators/{operator_id}/db2-preview/manual-comparison` (a read; counts only) |
| `customers db2-day-open OPERATOR! [area and outside options]` | POST `/v1/operators/{operator_id}/db2-preview/day-comparisons` |
| `customers db2-day-close COMPARISON! [--inside-sales] [--outside-sales] [--outside-state]` | POST `/v1/db2-preview/day-comparisons/{comparison_id}/close` |
| `customers db2-day-discard COMPARISON!` | DELETE `/v1/db2-preview/day-comparisons/{comparison_id}` |
| `dedupe preview [--limit] [--offset] [--snapshot]` | GET `/v1/deduplication/preview` |
| `dedupe prepare --snapshot! --pair!… --operator-approved! [--replay-key]` | POST `/v1/deduplication/plans` |
| `dedupe confirm PLAN! --owner-confirmed! --no-cli-active! [--replay-key]` | POST `/v1/deduplication/plans/{plan_id}/confirm` |
| `dedupe job JOB!` | GET `/v1/deduplication/jobs/{job_id}` |
| `dedupe cancel JOB!` | POST `/v1/deduplication/jobs/{job_id}/cancel` |
| `batches create OPERATOR! --input! FILE\|- [--replay-key]` | POST `/v1/operators/{operator_id}/batches` |
| `batches list [--operator] [--status] [--limit] [--offset]` | GET `/v1/batches` |
| `batches get BATCH!` | GET `/v1/batches/{batch_id}` |
| `batches items BATCH! [--state] [--skip-reason] [--limit] [--offset]` | GET `/v1/batches/{batch_id}/items` |
| `batches delete BATCH!` | DELETE `/v1/batches/{batch_id}` |
| `runs start OPERATOR! [--source] [--batch-id] [--max-items] [--first-processing-day] [--area] [--outside-sales I,O,open\|closed] [--replay-key]` | POST `/v1/operators/{operator_id}/runs` |
| `runs start-all [--operator]… [--input OPERATOR=FILE]… [--batch OPERATOR=BATCH_ID]… [--outside OPERATOR=I,O,open\|closed]… [--area] [--first-processing-day] [--max-items] [--replay-key]` | POST `/v1/runs` |
| `runs holds [--limit]` | GET `/v1/rekap-holds` |
| `runs worker` | GET `/v1/worker` |
| `runs evidence [--day]` | GET `/v1/run-evidence` |
| `runs list [--operator] [--status] [--limit] [--offset]` | GET `/v1/runs` |
| `runs get RUN!` | GET `/v1/runs/{run_id}` |
| `runs items RUN!` | GET `/v1/runs/{run_id}/items` |
| `runs totals RUN!` | GET `/v1/runs/{run_id}/totals` |
| `runs summary RUN! [--if-none-match ETAG] [--watch POLLS] [--interval SECONDS]` | GET `/v1/runs/{run_id}/summary` |
| `runs group RUN! GROUP! [--limit] [--offset] [--if-none-match] [--watch] [--interval]` | GET `/v1/runs/{run_id}/summary/customers` |
| `runs cancel RUN!` | POST `/v1/runs/{run_id}/cancel` |
| `recovery list` | GET `/v1/recovery/events` |
| `recovery show EVENT!` | GET `/v1/recovery/events/{event_id}` |
| `recovery reveal EVENT!` | GET `/v1/recovery/events/{event_id}/customer-number` |
| `standalone-runs list [--days] [--status] [--limit] [--offset]` | GET `/v1/standalone-runs` |
| `standalone-runs get REPORT_RUN_ID!` | GET `/v1/standalone-runs/{report_run_id}` |

The two documentation endpoints (`/v1/docs`, `/v1/openapi.json`) have no command. The `standalone-runs` commands need `TASKBOT_API_STANDALONE_RUNS=1` on the backend; while it is off they say so and exit as refused. `runs summary` and `runs group` with `--if-none-match` print `{"not_modified": true, "etag": …}` on 304. With `--watch N` they poll N times, send the last `ETag`, and print each new representation once as one JSON line.

Runs, credentials and settings act on the configured shop and database when the worker runs. Try them only against the local dummy shop.

## Examples

All values are synthetic.

```powershell
uv run --locked python -m scripts.taskbot_api health
uv run --locked python -m scripts.taskbot_api --format table operators list
uv run --locked python -m scripts.taskbot_api settings set max_concurrent_accounts=null
uv run --locked python -m scripts.taskbot_api settings set wait_sale_result_seconds=15
Get-Content .\numbers.txt | uv run --locked python -m scripts.taskbot_api --yes batches create operator_01 --input -
uv run --locked python -m scripts.taskbot_api runs start operator_01 --batch-id 3fa85f64-5717-4562-b3fc-2c963f66afa6
uv run --locked python -m scripts.taskbot_api runs summary 3fa85f64-5717-4562-b3fc-2c963f66afa6 --watch 12 --interval 10
```
