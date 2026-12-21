# Handoff: Rekap capture and Rekap checking (TaskBot, 2026-12-05)

The next session continues the **Rekap Penjualan** work. The aim is to use the shop's sales list as the source of truth and correct TaskBot's sale outcomes at the end of each run. Everything below is on local `forge` at **`9be3361`**. Nothing is pushed. Only `main`, `development` and `forge` exist locally.

## Ground rules (binding; read these first)

- **`AGENTS.md`** is the rulebook. `CLAUDE.md` only points to it.
- Agent memory: `C:\Users\user\.claude\projects\D--MyProject-TaskBot\memory\MEMORY.md`. The most relevant entries:
  - `forge-branch-workflow`: task branches come from `forge` and merge into `forge`. Never touch `main` or `development`. Never push without asking. Since 2026-12-22 `forge` and every branch made from it are never pushed at all ([DEC-093](../activities/2026-12-22-publication-push-rule.md)).
  - `real-shop-supervised-access` (DEC-051): only the owner runs tools against the real shop. **Agents never contact the real shop.**
  - `agent-b-fallback-model`: if Codex hits its usage limit, **hand the task off** to Claude Sonnet 5.5 medium in the same worktree. Never restart it.
  - `live-api-runs-from-forge` and `merge-check-checked-out-branch`: **merge only while TaskBot is stopped.**
    - No python process matches `taskbot_serve|api_worker|api_server|main.py|recover_quota|rekap_capture`.
    - Port 8765 is not listening.
    - The main folder is on `forge` and clean.
  - `handoff-review-format`: the owner's handoff format.
- **Never** open `.env`, `.env.local`, `backup/`, `reports/`, `db_query/basic query.sql` or `%LOCALAPPDATA%\TaskBot\quota-recovery`. **Never** run `inspect_env.py`.
- Never put customer numbers, names, tokens, report IDs or receipt IDs in code, docs, logs or chat. The owner pastes real data at times; read only its **structure**, with values masked (as was done for the paste in this session).
- An existing test may change only through a mapping the owner approves. DEC-057 is the precedent.
- The test cluster at `127.0.0.1:55432` is granted to one worker at a time:
  - start it detached with `Start-Process pg_ctl`;
  - set `PYTHON_DOTENV_DISABLED=1` and use a scratch `LOCALAPPDATA`;
  - check the test database allow-list;
  - use an API port other than 8765.
- Orchestration roles:
  - Agent A coordinates. Its Orca run is `run_eadc4cfef285`.
  - Agent B implements: Codex gpt-6.2-sol at medium effort, or Sonnet 5.5 medium as the fallback.
  - Agent C reviews: Claude Opus 5.5 medium.
  - Agent D advises: Codex gpt-6.2-sol at high effort.
  - Orca CLI: `C:\Users\user\AppData\Local\Programs\orca\resources\bin\orca.exe`.

## Where the facts live (read; do not re-derive)

| Topic | Path |
| --- | --- |
| Owner decisions DEC-051 (supervised read-only access), DEC-054 (an unconfirmed sale stops the operator), DEC-055 (end-of-run reconciliation), DEC-056 (TaskBot may read Rekap automatically; shadow only), DEC-057 (approved capture test change) | `docs/plans/2026-11-23-decisions.md` |
| Findings index (F494–F534 cover Rekap) | `docs/plans/2026-11-23-findings.md` |
| Capture tool, v1–v4 | `docs/activities/2026-12-03-rekap-capture.md`, `docs/activities/2026-12-04-rekap-capture-v3.md` |
| Shadow check, Phase 1: design, wire facts, pilot, review fixes (F524–F533) | `docs/activities/2026-12-05-rekap-shadow.md` |
| Capture tag false positive and slow-click fix (F534 onward) | `docs/activities/2026-12-05-capture-tag-names.md` |
| Owner guide: capture section and "Run the Rekap shadow check" | `docs/guides/how-to-use-taskbot.md` |
| Agent D's reconciliation design: matching, completeness, journal limits, phases | `docs/plans/2026-12-05-plan-rekap-reconciliation.md` (copied from the temporary file on 2026-12-05) |
| Agent C's reviews of the shadow branch | `C:\Users\user\AppData\Local\Temp\claude\8a63771a619f93e7\e75c1765-da1e-488f-8f8e-5654605d77eb\scratchpad\review-rekap-shadow-a0e84dc.md` and `...\11b932da-04cb-4f7d-be6c-eeae58359198\scratchpad\review-rekap-shadow-1e2e68b.md` (temporary) |
| Implementer specs from this session | `C:\Users\user\AppData\Local\Temp\claude\9759c01d49f98d3a\fb5d8924-a9aa-442f-9943-c08540cc7859\scratchpad\spec-b-rekap-shadow*.md`, `spec-b-capture-*.md` (temporary) |
| Last owner handoff, written before the shadow and capture fixes | `docs/handoff/2026-12-05-handoff.md` (D1, D2, D3 and D5 relate) |
| Owner Q&A (API Q17–Q20 relate) | `docs/plans/2026-11-26-plan-owner-questions-and-answers.md` |
| Code | `scripts/rekap_capture*.py`, `src/business_workflow/operator_run/rekap_{shadow,reader,run,matching}.py`, `src/web_automation/pages/rekap_navigation.py`, the hook in `account_runner.py`, the dummy shop in `tests/harness/rekap_fixture.py` and `worker_shop.py` |

## State at handoff

- **The capture tool** (owner-run, read-only, leak-scan fail-closed) has three fixes merged that **are not yet verified on the real shop**:
  - **F524:** the Rekap tab route allows any query on the exact report path and records the safe parts of the route.
  - **Tag fix:** all standard HTML and SVG tag names are recognized. Unknown tags are still scanned.
  - **Slow-click fix:** if a click has already reached its route, the capture continues. The post-click wait is 20 seconds. A failed click records its reason in `click_failure_detail`.
- **The owner's last capture runs, before the two newest merges:**
  - `--date 2026-12-05`: refused by the leak scan on a `dom_tag` hit. That run used the old code; it printed no `stage=`.
  - `--date 2026-12-04`: saved to `%LOCALAPPDATA%\TaskBot\rekap-capture\20261205_120942_447824`. It stopped at `stage=report`, `selector_not_found`, `report_tile`. The URL had already changed to the report path, which matches the slow-render theory the slow-click fix addresses.
- **The shadow check, Phase 1,** is merged:
  - The switch is `TASKBOT_REKAP_SHADOW`. **It defaults to 0.** With 0, the golden master is byte-identical.
  - With 1, at the end of each operator run (skipped after a Stop or a dashboard failure), TaskBot reads Rekap in the same session and writes a private `rekap-shadow.json`. It never writes to the database, the journal, the quota or the run outcome.
  - With the switch on, the whole operator session runs with service workers blocked and WebSockets proxied. **The real sale flow has never run this way.**
- **The owner's answers** (DEC-056):
  - A shop account allows one session, so a second login logs the first one out. No manual sale can happen while TaskBot runs that account.
  - How long a sale takes to show in Rekap is unknown. It can take minutes at month end.

## Next steps, in order

1. **Get the owner's capture reruns on `9be3361`, with TaskBot stopped:** `uv run --locked python -m scripts.rekap_capture --operator operator_01 --date 2026-12-04`, then the same with `--date 2026-12-05`.
   - Read only the sanitized `capture.json`, `README.txt` and the console summary.
   - Confirm `stopped_reason=none` and `stage=complete`. That verifies F524 and the slow-click fix; update F524 from PARTIAL.
   - Read the route diagnostics (`report_routes`) to learn the real query shape after the RINCIAN PENJUALAN click.
   - If it refuses or stops again, the console line now shows `stage=`, the counts and `click_failure_detail`.
2. **The supervised shadow pilot.** The owner sets `TASKBOT_REKAP_SHADOW=1`, restarts the backend, and runs one operator with a small queue.
   - Ask only for verdict counts (`match`, `no_match_yet`, `ambiguous`, `error`), reason codes, `rereads` and `visible_after_seconds`.
   - Check the pilot's sales too, because of the different browser environment.
3. **Phase 2: automatic settlement.** Plan it after the pilot validates the verdicts. Agent D's advisory covers the details. The open items:
   - a no-sale waiting time ("visibility horizon") set from the pilot's lag data; this needs owner approval;
   - recording the shop receipt ID: TaskBot does not do this today, and it is `transactionIdUnique` in detail;
   - a reconcile-only command for stopped, crashed or force-killed runs;
   - migrating the quota journal from one open event to several deferred events;
   - settling through the existing `recover_quota` primitives;
   - matching the Rekap report sale total against TaskBot's confirmed sales for the day.
4. **Phase 3: continue after an unconfirmed sale.** Mark the customer "unverified", never retry them, and stop after N unverified in a row (proposed N=2). **This supersedes DEC-054 and needs an explicit owner decision card.**
5. **Smaller items:**
   - Put the shadow results in the run summary, API and GUI. This is additive; update openapi, `gui/contract-projection.txt` and the drift test.
   - Detail pagination: only one response shape was observed (`endCursor: false`). Fail closed until more are seen.
   - `tests/harness/entry.py` and `replay_external.py` still call `close()` inside the WebSocket handler, the known freeze pattern.
   - Fit together with the error-status redesign (handoff D2): technical errors should stop overwriting customer status.
6. **Write the next owner handoff** in the owner's format. It must cover DEC-056, DEC-057, F524–F534 and the slow-click fix, which the December 5 handoff predates.

## Wire traps (summary; the full detail is in the shadow activity note)

- The masked `nationalityId` is not unique: 8 to 10 collisions per 100 rows. Decide only with an exact full-number `search`, or with mask, name, category and time window.
- The detail `createdAt` ends in `Z` but is **WIB wall time**. The receipt epoch (`LPG…T<ms>`) is true UTC. The report `createdAt` has `+07:00` and 7 to 9 fraction digits.

## Suggested skills

- **`orchestration`**: required. Starting and continuing Orca workers, handoffs, replies, releasing workers.
- **`orca-cli`**: worktree removal and reading worker terminals.
- **`mattpocock-skills:tdd`**: for Phase 2 and Phase 3 implementation specs; tests come first, including mutations that must fail.
- **`mattpocock-skills:diagnosing-bugs`**: if the owner's capture reruns stop again.
- **`engineering:testing-strategy`**: for the dummy-shop rehearsal matrix of the settlement phases.
- **`mattpocock-skills:grilling`**: before putting the Phase 3 (DEC-054 supersession) decision card to the owner.
