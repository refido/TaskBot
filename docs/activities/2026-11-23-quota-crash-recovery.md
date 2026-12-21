# Recover quota after TaskBot or the machine stops

A confirmed sale now survives an interrupted TaskBot process when its recovery disk survives. TaskBot saves the work locally, sends the quota update to PostgreSQL, and removes the local entry only after PostgreSQL commits. An ID saved with the database update prevents a second increment if the acknowledgement was interrupted. The recovery command only works with the journal and the database. [Local delivery](../../src/database/quota_delivery/quota_journal.py) · [PostgreSQL receipt](../../src/database/operator_quota_store/operator_store.py)

## What to do after an interruption

Revised for Phase QR. [Why it changed, F147–F151](2026-11-26-quota-recovery-tool-findings.md) · [Phase QR command changes](2026-12-02-phase-qr-recovery-command.md)

### The recovery at a glance (5W1H)

- **What.** A command that settles customers TaskBot was working on when it stopped. It records each one as a sale or as no sale, then sends the result to PostgreSQL.
- **Why.** TaskBot cannot tell on its own whether the shop finished that sale. Guessing could count quota twice or lose a sale. So it refuses to start that operator until a person decides.
- **Who.** The person who can open the shop's receipt history for that operator. Use the same Windows user and the same `.env` as the interrupted run, because the journal and the database target depend on both.
- **When.** When `uv run main.py` logs `account.run.fatal_error` with `Quota event <id> has no recorded outcome`, or after TaskBot, the browser or the machine stopped in the middle of a run. Run it while TaskBot is **not** running for that operator.
- **Where.** PowerShell in the project folder (`D:\MyProject\TaskBot`). The journal is under `%LOCALAPPDATA%\TaskBot\quota-recovery`, one folder per operator and database. The sale and quota go to the PostgreSQL database named in `.env`.
- **How.** For each operator in the error log: `list`, check the shop receipt, then `confirmed` or `no-sale`, then `list` again. Use `drain` only for items that already have an outcome. The steps are below.

### Commands

Replace `operator_01` with the operator ID from the error log (`operator_id=…`). Every command starts with `uv run python -m src.infrastructure.database.recover_quota <operator>`.

- **`list`** — show what is outstanding. Reads the journal and looks up customer names and types in a read-only PostgreSQL transaction. Keep the output private because it shows full customer numbers.

  ```powershell
  uv run python -m src.infrastructure.database.recover_quota operator_01 list
  ```

- **`confirmed EVENT_ID RECEIPT_TIME`** — the shop's receipt proves a sale. Records it with the receipt's time and sends it to PostgreSQL.

  ```powershell
  uv run python -m src.infrastructure.database.recover_quota operator_01 confirmed EVENT_ID RECEIPT_TIME
  ```

- **`no-sale EVENT_ID`** — the shop proves there was no sale. Removes the open item; nothing is written for that customer.

  ```powershell
  uv run python -m src.infrastructure.database.recover_quota operator_01 no-sale EVENT_ID
  ```

- **`drain`** — send items that already have an outcome (**pending delivery** or **confirmed**) to PostgreSQL. It cannot settle a **needs receipt check** item.

  ```powershell
  uv run python -m src.infrastructure.database.recover_quota operator_01 drain
  ```

`EVENT_ID` is the first column of `list`. `RECEIPT_TIME` is the time printed on the shop's receipt, in the form `YYYY-MM-DDTHH:MM:SS+07:00`. Never copy a time from an example or from `list`.

### Step 1 · `list`: see what is outstanding

- **What.** One line per entry shows the event ID, status, full customer number, name, type, source run's report path, and labelled start and finish times. A missing time, a missing customer field, or a failed customer lookup is shown as `unavailable`. An empty list means nothing is outstanding for the operator.
- **Why.** The status says which command settles the entry.

  | Status in `list` | Meaning | Settle it with |
  | --- | --- | --- |
  | **needs receipt check** | TaskBot started this customer and has no answer from the shop. | Step 2, then `confirmed` or `no-sale` |
  | **confirmed** | The shop confirmed the sale before TaskBot stopped. | `drain` |
  | **pending delivery** | The journal is waiting for PostgreSQL delivery or acknowledgement. | `drain` |

- **Who / When / Where.** Run this first for each operator in the interruption log. Each operator has a separate journal.
- **How.** Use the event ID and start time to check the sale. There is at most one **needs receipt check** item per operator.

### Step 2 · Check the shop's receipt history

- **What / Why.** Find out whether the shop actually sold to that customer. This is the only proof of the outcome; TaskBot's files and the database can't show it.
- **How.** In Rekap Penjualan, open that operator's receipt history and match the full customer number, outcome and approximate time to the attempt. Use the run's `items.jsonl` as a quick reference when available. Note the shop receipt time with its time zone.
- **If you can't tell yet,** leave the item open and run nothing. TaskBot will keep refusing to start that operator, which is safer than a wrong answer.

### Step 3a · `confirmed`: the receipt shows a sale

- **What.** Marks the item as a completed sale at `RECEIPT_TIME`, then sends the sale and its quota to PostgreSQL in one database transaction.
- **Why.** So the customer's used quota matches what the shop sold.
- **Who / When.** Only after Step 2 found the receipt. Use the operator ID that `list` was run with.
- **Where.** The journal entry, then the operator's table in PostgreSQL. The command first runs the usual database setup, so its log also shows `Database setup started` and `Monthly quota reset started`.
- **How.**

  ```powershell
  uv run python -m src.infrastructure.database.recover_quota operator_01 confirmed EVENT_ID RECEIPT_TIME
  ```

  Run this in an interactive terminal. Check the masked customer number and receipt time at the prompt, then enter `y` or `yes` only if they match. Enter alone declines. The command refuses a time before the attempt started or in the future. Success ends with `Quota recovery complete.`. Run `list` again to check for outstanding entries.

- **Take care.** There is no undo. Confirming a sale that did not happen uses one unit of quota. If the receipt time is refused, leave the event open. If it has no valid start time, leave it open and review it with the owner. Never use `no-sale` to clear an event without a valid start time or a sold item.

### Step 3b · `no-sale`: the shop shows no sale

- **What.** Removes the open item. Nothing is written for that customer, so the quota stays as it was.
- **Why.** The customer can be served again in a later run.
- **Who / When.** Only after Step 2 proved there was no sale. Run either `confirmed` or `no-sale` for an event, never both.
- **How.**

  ```powershell
  uv run python -m src.infrastructure.database.recover_quota operator_01 no-sale EVENT_ID
  ```

  Success ends with `Quota recovery complete.`. Run `list` again; it should print nothing.

### Step 3c · `drain`: deliver outcomes that are already known

- **What.** Sends **confirmed** and **pending delivery** items to PostgreSQL, oldest first. Each local entry is removed only after PostgreSQL commits it. Sending the same item twice leaves the quota unchanged.
- **Why.** Usually TaskBot did save the outcome, but the database was unreachable or the process stopped before sending it.
- **When.** When `list` shows **confirmed** or **pending delivery** items, including when a separate receipt check remains. An ordinary `uv run main.py` does the same delivery at startup and leaves that operator's new work unstarted for that run (`execution_status=not_started`).
- **How.**

  ```powershell
  uv run python -m src.infrastructure.database.recover_quota operator_01 drain
  ```

- **If a needs receipt check item remains,** `drain` delivers the other items and exits with code 3. It names the open event and prints the `confirmed` and `no-sale` commands. Go back to Step 2 before choosing one.

### Step 4 · Start TaskBot again

- **What / When.** Once `list` prints nothing for every operator in the error log, run `uv run main.py`.
- **Why.** On every launch TaskBot first checks each operator's journal. With nothing outstanding, that operator starts normally. If the check delivers an old result, that operator does no new work in that run. Review the customer list before the next sales run.

### Messages and what they mean

- **0** — `Quota recovery complete.` means the operator's outstanding work is settled. An empty successful `list` confirms this.
- **1** — An unexpected error prints a traceback. If delivery failed after confirming the sale, use `list` to check the pending outcome, then `drain` to retry delivery.
- **2** — The command arguments are invalid. Use the shop's receipt time in ISO format with its time zone.
- **3** — An event needs a receipt check. Follow Steps 2 and 3a or 3b using the printed event ID and operator.
- **4** — The event cannot be settled under the selected operator. Use the operator named in the message, `drain` if the outcome is already recorded locally, or consult the interruption log if the event is missing or unverified. A matching database receipt proves delivery. A cleared `no-sale` event leaves no receipt or journal entry to look up later.
- **5** — The selected operator's journal is locked or unavailable. Wait for TaskBot or the other recovery command to finish and retry.
- **6** — The receipt time falls outside the attempt window, or the journal has no valid attempt start. Leave the event open while you check the records.
- **7** — Confirmation was declined or the command had no interactive terminal. The event remains open.

[Recovery command](../../src/database/quota_delivery/recover_quota.py) · [Journal](../../src/database/quota_delivery/quota_journal.py) · [Command output and evidence](2026-12-02-phase-qr-recovery-command.md)

## F92 · VERIFIED · Where the record lives

- Before work on a customer, TaskBot commits an open item to a private SQLite file. When the shop confirms the sale, it saves that confirmation before returning to the dashboard or writing final reports. The terminal row then supplies the same finished time used in the business report. A hard stop before that row uses the earlier saved confirmation. A zero-quota skip keeps its usual report and database path. [Start and confirmation](../../src/infrastructure/database/quota_journal.py#L73) · [Confirmation call](../../src/orchestration/transaction_processor.py#L434) · [Terminal row](../../src/infrastructure/database/report_syncer.py#L51)
- On Windows the journal lives under `%LOCALAPPDATA%\TaskBot\quota-recovery`; on POSIX it uses the user’s state directory. Each destination has a separate folder keyed by PostgreSQL host, port, database, operator table and operator ID. `pending.sqlite3` holds outstanding work, including the customer number needed for the database. `owner.sqlite3` provides the exclusive writer lock. Keep this folder private and retain it when replacing or reinstalling the app. [Path and lock](../../src/infrastructure/database/quota_journal.py#L10) · [Destination binding](../../src/infrastructure/database/report_syncer.py#L24)
- The database role needs permission to create and use `public.taskbot_quota_receipts`. Each entry contains the event UUID, operator table, customer number, event time and status. TaskBot commits it in the **same transaction** as the quota update. Replay of the same ID leaves quota alone. Two distinct confirmed sales can share a timestamp and each counts once. A recovered prior-month sale stays recorded and does not consume current-month quota. [Schema and durability checks](../../src/infrastructure/database/operator_store.py#L558) · [Commit setting](../../src/infrastructure/database/operator_store.py#L629) · [Database tests](../../tests/contract/test_quota_receipts_postgres.py#L56)

## F93 · VERIFIED · Crash tests

Each test began with quota 2 in the isolated PostgreSQL 18 instance. We terminated the dummy-shop app with `os._exit(77)`, started a fresh Python process and ran recovery twice. Shop receipts came from the separate dummy shop. Quotas and database receipts came from a separate PostgreSQL connection.

| Where the process stopped | Shop receipts | Quota at stop → after recovery | What settled the event |
| --- | ---: | --- | --- |
| Item started, before a sale | 0 | 2 → 2 | Owner path verified no sale |
| Shop had a receipt, local confirmation not yet saved | 1 | 2 → 3 | Owner path confirmed the receipt and its time |
| Confirmation saved, before terminal report | 1 | 2 → 3 | Automatic delivery |
| Terminal row saved locally, before reporting completed | 1 | 2 → 3 | Normal startup recovered quota and left the shop unopened for this operator |
| Inside PostgreSQL, before commit | 1 | 2 → 3 | Uncommitted receipt and quota rolled back together, then recovered |
| PostgreSQL committed, before local acknowledgement | 1 | 3 → 3 | Existing database receipt recognized |

All six finished with zero pending entries. Each confirmed case ended with one database receipt. The no-sale case ended with zero. The tests exercise abrupt process loss on the local machine. A physical power cut was not performed. Recovery assumes the journal storage survives and honors flushes, or the database commit survives. Losing both copies requires an independent shop record or backup. Database-disabled runs and crashes predating this feature have no new journal to replay.

## F94 · VERIFIED · Tests and rollback

The baseline was `6371ed3`. The before suite printed `1431 passed in 51.01s`. The final full suite printed `1445 passed in 78.94s (0:01:18)`, including the real PostgreSQL tests. The two new contract modules separately printed `14 passed in 1.90s`. They cover rollback, replay, distinct late and equal-time receipts, month rollover, rejection of unlogged tables and re-import of an already delivered business report. [Crash tests](../../tests/contract/test_quota_crash_recovery.py) · [PostgreSQL tests](../../tests/contract/test_quota_receipts_postgres.py)

Seven paired whole-app runs matched on all **56 business-file comparisons**, both operator tables, shop receipts and diagnostic event checks. The pairs covered a clean sale, one-time and persistent JSONL failures, one-time and persistent DB failures, customer updates and ordinary routes. After recording the persistent DB failure, we restored database access for that dummy case and ran the recovery command twice. The independent readback showed `[quota, database receipts, pending entries]` moving from `[2, 0, 1]` to `[3, 1, 0]`. The second recovery returned the same result.

Exact commands used in the isolated checkouts are shown below. The test launcher printed the pytest command and saved complete output. It provided a new disposable database for the opt-in tests. The whole-app launchers used the local dummy shop and the guarded test instance on port 55432.

```powershell
$ev = Join-Path $env:LOCALAPPDATA 'TaskBot/phase1-pg18/verification'
$py = (Resolve-Path '.venv/Scripts/python.exe').Path
& $py -I -B (Join-Path $ev 'quota-0893a30d/suite.py') before
& $py -I -B (Join-Path $ev 'quota-0893a30d/accepted.py')
& $py -I -B (Join-Path $ev 'acceptedcrash-45a12f05/crashes.py')
& $py -I -B (Join-Path $ev 'acceptedgold-37984ff0/goldens.py')
& $py -I -B (Join-Path $ev 'acceptedgold-37984ff0/verify-raw.py')
```

To review the retained evidence, read `before-suite.log`, `accepted-contracts.log` and `accepted-suite.log` beside the suite launcher. The crash directory contains `crashes.json`, the process logs and the shop-test fixtures. The golden directory contains `goldens.json`, the raw before/after evidence, `verify-raw.log` and `db-recovery.json`. The last command consumes the deliberately pending event in a fresh test pair.

Before rolling back, settle pending events and verify each operator’s list is empty. Keep the receipt table with the operator tables in the same PostgreSQL backup. Restoring an older database while discarding the matching receipts would break the evidence needed to distinguish a replay from a new sale.
