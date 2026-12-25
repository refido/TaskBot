# TaskBot

TaskBot automates LPG customer sales in a web shop. It drives one Playwright browser per operator account, works through each customer number, handles the optional customer-type, consent and data-update screens, solves the transaction puzzle, writes durable reports and keeps each customer's quota in PostgreSQL.

It comes with an operator API, a terminal client and a Windows desktop GUI, so runs can be queued, watched and explained without reading log files.

> [!IMPORTANT]
> TaskBot submits real sales when it reaches a real shop. Try it against a dummy shop and a test database first, and keep customer data out of Git (see [Data safety](#data-safety)).

**Contents:** [Components](#components) · [Install](#install) · [Configuration](#configuration) · [Run](#run) · [Operator API](#operator-api) · [Desktop GUI](#desktop-gui) · [Reports](#reports) · [Development](#development) · [Documentation](#documentation)

## Components

| Part | Entry point | What it does |
| --- | --- | --- |
| Command line | `main.py` | Runs every configured operator once from `.env` and prints a run summary. |
| Operator API | `api_server.py`, `api_worker.py`, `taskbot_serve.py` | Loopback HTTP API with Swagger docs; the worker executes queued runs. Settings, operators and batches live in PostgreSQL. |
| Terminal client | `scripts/taskbot_api.py` | Every API operation from PowerShell. |
| Desktop GUI | `gui/` (Rust, egui) | Dashboard, operators, batches, runs, customer search, recovery and deduplication over the API. |
| Database SQL | `db_query/` | Schema migrations, the runtime queue query and reviewed maintenance scripts. |
| Backend package (pilot) | `scripts/backend_package/` | Builds the backend as an offline Windows folder with its own Python and Firefox. It runs only against a test database. |

## Install

Requirements: Windows with PowerShell (the API, worker and GUI are Windows-first), Python 3.14+, [uv](https://docs.astral.sh/uv/) and a Playwright browser. PostgreSQL is needed for quota sync, the database queue and the API. The GUI needs the Rust MSVC toolchain to build.

```powershell
uv sync --locked
uv run --locked playwright install
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

The last line never overwrites an existing `.env`. On macOS or Linux use `cp -n .env.example .env`.

## Configuration

Edit `.env`. [`.env.example`](.env.example) lists every setting with a comment. The minimum for one operator:

```env
URL_APPLICATION=<shop-url>
EMAIL_1=<operator-1-login-email>
PIN_1=<operator-1-pin>
```

Also copy operator 1's customer number line from [`.env.example`](.env.example) and list the customer numbers, comma-separated, in processing order. Replace every `<placeholder>` before use, and never commit `.env`.

Add `EMAIL_2`, `PIN_2` and operator 2's customer number line for a second operator; numbered operators run at the same time. `MASK` (default on) masks customer numbers in logs, report files and artifact names, but not everywhere: `.env`, the operator tables, the quota journal and any report written with `MASK=0` (needed for manual database sync) hold full numbers, so keep them private. `HEADLESS` hides the browser, and `USE_DATABASE_CUSTOMERS=TRUE` takes customers from the database queue instead of the customer number lists. All settings: [Configuration reference](WIKI.md#configuration).

### PostgreSQL

Set `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` and `DB_PASSWORD` in `.env`, then create the operator tables:

```powershell
uv run --locked python -m scripts.db_management init
```

A confirmed sale adds one to the customer's quota; a skip adds nothing. The API needs migration 004 from [`db_query/`](db_query/README.md) (005 upgrades an older 004; 006 and 007 add deduplication and Rekap settlement) and its own login; follow the [one-time API setup](docs/guides/operator-api-guide.md#one-time-setup). More: [PostgreSQL reference](WIKI.md#postgresql).

## Run

```powershell
uv run --locked main.py
```

Each operator runs in its own browser; one failing operator does not stop the others. At the end TaskBot prints `RUN SUMMARY` with one line per operator, for example `operator_01: completed=5 skipped=1 failed=0 status=completed_with_errors remaining=0`. The exit code is 0 whenever the run returns normally, so schedulers should read `status` in `run_meta.json`.

Use one way of selling at a time. With `TASKBOT_REKAP_SETTLEMENT=1` the command line refuses and starts nothing: start sales from the API or GUI instead. Start one backend (one worker per database), and do not run `main.py` for operators the API worker is selling for, because both would log in to the same account and could sell to the same customers. [Daily use](docs/guides/how-to-use-taskbot.md#daily-use)

## Find an operator’s input, result and quota

Here’s where to look for **operator 2** with the default report folder.

1. **Who is on the list?** In the project’s `.env` file, find operator 2’s customer number line, the one `.env.example` describes next to `PIN_2`. It lists operator 2’s customer numbers in order.

2. **Did the sale go through?**

   - Open `operators/operator_02/items.jsonl` in the [run’s report folder](#reports).
   - Find the customer’s line. If `status` is `completed`, TaskBot recorded a confirmed sale.

3. **What is this customer’s quota?** In pgAdmin, open the `OPERATOR_2` table and find the customer’s row. Read these two columns:

   - `KUOTA` is the current count for this customer.
   - `MAX_KUOTA` is the highest count recorded for this customer.

## Operator API

After the [one-time setup](docs/guides/operator-api-guide.md#one-time-setup), start the API and the worker together:

```powershell
uv run --locked taskbot_serve.py   # API and worker; Ctrl+C stops both
uv run --locked api_server.py      # API only: answers HTTP, never opens a browser
```

Swagger UI is at <http://127.0.0.1:8765/v1/docs> (port `TASKBOT_API_PORT`, docs switch `TASKBOT_API_DOCS`). Click **Authorize** and paste `TASKBOT_API_TOKEN`. The same operations from a terminal:

```powershell
uv run --locked python -m scripts.taskbot_api health
uv run --locked python -m scripts.taskbot_api --format table operators list
uv run --locked python -m scripts.taskbot_api runs start operator_01 --batch-id <batch_id>
uv run --locked python -m scripts.taskbot_api runs summary <run_id> --watch 12 --interval 10
```

The client reads `TASKBOT_API_TOKEN` from the environment or `.env`, or asks for it; it is never a command-line argument.

### Why a run ended

| Question | API | Terminal |
| --- | --- | --- |
| Why did this run end? | `GET /v1/runs/{run_id}` → `diagnosis` (cause, error name, reasons, outcome counts, Rekap holds) | `runs get <run_id>` |
| Is a worker running? | `GET /v1/worker` → `supervisor_lock` `held` or `absent`, running and queued counts | `runs worker` |
| What happened today? | `GET /v1/run-evidence?day=YYYY-MM-DD` → per-operator counts for one WIB day, no customer numbers | `runs evidence [--day]` |

A count that cannot be read is `null`, never `0`. A run marked `preparation_failed:<ErrorName>` sold nothing; do not replay it to find out why. Full guide: [Operator API](docs/guides/operator-api-guide.md) · [terminal client](docs/guides/taskbot-api-cli.md) · [OpenAPI schema](docs/api/openapi.json).

## Desktop GUI

Build and start the GUI from `gui/` (or run `taskbot-gui.exe` from an approved portable ZIP):

```powershell
cd gui
cargo run --locked --release --bin taskbot-gui
```

1. Start the backend from the **Backend** panel, or with `taskbot_serve.py` as above.
2. Enter the origin `http://127.0.0.1:8765` and the API token, then click **Unlock**.
3. On a new installation, open **Setup** for the first-run checklist.

The **Dashboard** shows the worker supervisor and **Today's run evidence** with **Copy evidence**. Open a finished run in **Runs** and expand **Why the run ended** for its cause, reasons and counts. To try the GUI without a backend, use the [synthetic fixture](gui/README.md#run-with-the-standalone-fixture). Guides: [desktop user guide](docs/guides/gui-user-guide.md) · [first run](docs/guides/gui-first-run.md) · [GUI developer README](gui/README.md).

## Reports

Each run writes one folder:

```text
reports/<yyyy>/<mm>/<dd>/<run_id>/
  run_meta.json               run and per-operator status
  application.log             human-readable log (.jsonl: structured)
  operators/operator_01/      items.csv, items.jsonl, summary.json, analytics.json, ...
  artifacts/                  screenshots and traces per operator
```

`items.jsonl` has one terminal row per customer: `completed`, `error`, `failed_puzzle_solve` or a `skipped_*` reason. Files, statuses and their guarantees: [Reports reference](WIKI.md#reports) · [account and run status](WIKI.md#account-and-run-status).

## How it works

After a customer number is submitted, TaskBot reads the page as a state machine rather than a fixed sequence: it may pick a customer type, accept consent, update the customer's data from the customer number and restart for the same customer once, then check the order, submit the sale and solve the puzzle. Known blockers (under 17, not registered, monthly limit, out of stock and others) end that customer with one recorded skip. [Workflow catalogue](WIKI.md#complete-workflow-catalogue) · [architecture](WIKI.md#architecture) · [where to look in the code](docs/guides/where-to-look.md)

## Development

Run the checks in a test checkout with dotenv loading disabled and only a local test database configured. [Test procedure](docs/plans/2026-11-23-plan-modernization.md#phase-1-acceptance-procedure)

```powershell
$env:PYTHONPATH = (Get-Location).Path
$env:PYTHON_DOTENV_DISABLED = '1'
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked pytest
npm run --silent lint:md
```

The tests of the API's docs page need three Swagger files on the PC, outside the repository, and use no network. Fetch them once with `uv run --locked python tests/harness/swagger_assets.py provision`. [What is locked](docs/activities/2026-12-25-test-gate-evidence.md#swagger-without-a-network)

GUI checks (`cargo fmt`, `clippy`, `test`) are in the [GUI README](gui/README.md#build-and-test). The semantic selectors for `Pernyataan Persetujuan`, `Update Data Pelanggan`, `btnSubmitUpdate`, `YA, Perbarui DATA PELANGGAN` and `KEMBALI KE HALAMAN UTAMA` need live verification whenever the shop's UI changes. Contributors and automated agents follow [AGENTS.md](AGENTS.md).

## Documentation

The [wiki](WIKI.md) maps every document in the repository and holds the full reference: features, the workflow catalogue, configuration, reports and architecture.

## Data safety

- Real settings stay in `.env` and its variants, which Git ignores; only [`.env.example`](.env.example) is published.
- Reports, logs, screenshots, traces and session exports go to `reports/`, which Git ignores.
- `db_query/` is ignored except for reviewed, allow-listed files that hold schema and rules only. [What may be published](db_query/README.md#is-a-query-safe-to-publish)
- Tests and examples use synthetic customer numbers. Masking protects logs and reports only; the database and quota journal always hold full numbers.
