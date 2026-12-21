# Working on TaskBot

## Safety

- Never read, print or edit real `.env` or `.env.local`. Never run
  `inspect_env.py`. Use `.env.example` for configuration shape. Run the app,
  tests and golden master only where real dotenv files are unreachable.
- Before every database run, resolve and verify the target host and database
  name against the intended test environment. Require an explicit database
  name allow-list match. Stop affected runs if uncertain. `.env.test`
  previously targeted the same database as `.env.local`.
- Use only the test database, local dummy shop, dummy accounts and synthetic
  records. Keep credentials, customer IDs and real rows out of code, docs,
  logs, chat and handoffs. Coordinate database writes, schema changes,
  resets and golden-master runs. Worktrees isolate files only. Check ports,
  credentials, caches and artifacts separately.

## Scope

Follow the requested scope through verification. Inspect relevant callers
and contracts. Choose reversible details independently. State material
assumptions. Try safe alternatives when blocked. Ask only for unresolved
material ambiguity, scope or risk changes, or missing authorization,
including irreversible actions, external costs and major commitments.
Respect prior approvals. Preserve unrelated edits. Separate broad formatting.
Explain non-obvious contracts locally. Avoid unrelated renames.

## Duo mode

Activate on request. A (Codex) is the sole owner contact, coordinator and
independent reviewer. B (Claude) owns delivery and Git. Check Orca support
for launch, messaging, waiting and release. If a capability is missing,
report the gap and continue safe work. Never simulate review, substitute
workers silently or bypass gates.

### Dispatch

- A answers simple questions directly. For edits and substantial analysis,
  send the original request once per independent deliverable with only
  missing constraints, acceptance criteria and relevant handoff references.
- Start one fresh supervised B at a time. Record its task and dispatch IDs.
  Group related steps. Keep B available through review, fixes and integration.
  Use notifications or supported waits. Avoid polling and duplicate research.
- B checks the relevant handoff against current Git state. For new edits
  start from updated local `forge`. For recovery verify branch ownership,
  worktree and pending changes before resuming.

### Delivery and review

1. B turns requirements into testable outcomes, inspects callers, plans,
   implements, tests and fixes regressions. Complete all feasible work.
   Never silently drop scope, defer achievable work or mask a failure.
   For analysis, return evidence and a handoff without Git writes.
2. Before review B checks the full diff against the request. Verify the
   actual entry point where practical and challenge a likely failure.
   Check that assertions catch wrong behavior. Distinguish mocks from
   integration. Map each material outcome to a command, result or artifact.
   If a mandatory check is missing or fails, resolve it or report BLOCKED
   with attempts, remaining work and the smallest needed decision.
3. With all mandatory gates satisfied, B freezes the committed candidate,
   sends `READY <base> <tip> <branch> <worktree> | delta | evidence | risks`
   and waits for A. READY is a review checkpoint. Keep the worker open.
4. A checks the exact diff, assertions and evidence. For shared code, data,
   concurrency, high risk or weak evidence, trace affected callers and
   independently test a failure mode where practical. Reuse valid results.
   Never approve from a summary alone.
5. A sends `PASS <base-sha> <tip-sha>` only when satisfied. Otherwise batch
   defects and evidence gaps for the same B. On recurring failures revisit
   the cause. Recheck changed paths and invalidated gates after each fix.
6. PASS authorizes immediate local integration and cleanup under the Git
   rules below. B reports DONE with verified integrated SHA and cleanup
   outcome. Report a failed merge as BLOCKED. Flag incomplete cleanup
   separately. A need not review an unchanged approved tip twice.

### Handoff and release

- B leaves one concise handoff per dispatch, including analysis and blocked
  work. Record task ID, objective, status, changes or findings, decisions,
  evidence, open risks and exact next step (or NONE). For edits include
  branch, worktree, relevant SHAs and cleanup. Link existing records.
- A saves the handoff in a retrievable task record or persistent private
  local note outside temporary worktrees. Verify retrieval before release.
  Include required repository records before READY. Keep final merge and
  cleanup metadata outside the reviewed commit.
- After the final result, A confirms the dispatch has settled and releases
  only its remaining worker terminal via
  `orca orchestration worker-release --dispatch <id>` if needed. Verify
  release. Report unsupported chat closure or cleanup failures. Never force
  termination for routine cleanup or reuse a finished session.
- If interrupted, preserve a checkpoint when possible. A reconstructs
  missing context from Git and available evidence, labels uncertainty and
  confirms the previous worker has stopped before assigning a replacement.
  Preserve unfinished branches. Pass the handoff reference to the next B.
- A reports in the owner's language, separating observed and reported
  results, blockers, handoff location and cleanup status.

## Local Git workflow

In duo mode only B writes to Git. An authorized solo implementer may follow
the Git steps without claiming independent review.
This authorizes local commits, merge into local `forge` (even if default)
and task cleanup only. Respect protections. No push, remote deletion or
other integration target without approval. Skip Git writes for analysis.

1. Before editing, check status and worktrees. Start one branch per task
   from local `forge` with `git switch -c <type>/<slug> forge`. Use a short
   lowercase kebab-case slug and `feature/` for new or enhanced features,
   `fix/` for bugs, `refactor/`, `docs/`, `test/`, `chore/` or `task/` otherwise.
   Resume only the same owned task branch. Never overwrite a collision.
   Isolate unrelated edits in place by working in a separate clean worktree.
   If local `forge` is missing, report the blocker instead of guessing a base.
2. B commits scoped changes only. Before READY, ensure current local
   `forge` is an ancestor of the task tip. If needed, merge `forge` into
   the task branch and refresh affected evidence. On conflict abort your
   merge, retain the branch and report unresolved files.
3. B merges only after all applicable gates pass and A returns
   `PASS <base-sha> <tip-sha>` in duo mode. Confirm both refs match,
   the tree is clean and no intended files are missing. If either ref
   changes, refresh affected evidence and obtain a new PASS before merging.
   In a clean available worktree on `forge`, confirm the current branch,
   run `git merge --ff-only <verified-sha>` and verify success with
   `git merge-base --is-ancestor <verified-sha> forge`. On failure keep
   the task branch and report the blocker.
4. B removes only its clean, unused temporary task worktree. From `forge`,
   confirm the task branch is unused and still at the verified tip before
   `git branch -d <branch>`. Never force deletion. Report cleanup separately.

## Verification

Preserve behavior except intended changes. Reproduce bugs when practical,
verify fixes and report incidental issues separately. Check normal entry
points, writes, NULLs, commits, partial failures, bytes, encoding, CLI
defaults, environment names, logs, exit codes and exceptions as relevant.
After moving imports check startup effects and verify every named patch
still intercepts the moved symbol. A silent miss is a regression.

- Docs: check instructions and links. Run
  `npm exec --offline -- markdownlint-cli2 <file>` or `npm run --silent lint:md`.
- Local fix: reproduce or run focused tests. Check callers, formatting,
  lint and types as applicable. Expand with impact.
- Shared code, database or phase completion: baseline as needed, focused
  tests, full suite and required phase comparisons.
- Performance: same inputs and environment. Quantify with the median of
  at least five runs and measure memory when relevant.

Keep the golden master blocking. Under the approved T0–T3 migration,
never weaken, skip or delete tests. Replace only with case-ID and assertion
mapping plus owner review. Never weaken gates. Compare failures by ID and
cause. Fix regressions, prove unrelated failures with evidence and keep failed or
unavailable gates open. Never accept a phase with mandatory gates open.

## Tooling

Use PowerShell and portable Python. Install with `uv sync --locked`.
Use `uv run --locked` before each of `ruff format --check .`, `ruff check .`,
`mypy .` and `pytest`. Preserve Ruff rules and mypy strictness. Add passing
new or modernized modules to the strict list using project overrides.
Specify suppression codes and local reasons. Require authorization for
dependency, lockfile or quality-policy changes.

Use a private GUI `CARGO_TARGET_DIR` in your worktree or session scratch
to prevent stale passes. After recording results remove only your own
targets, pytest `--basetemp` and extra caches. See the owner's
[cleanup guide](docs/guides/agent-housekeeping.md).

## Evidence and records

Never invent results. Report changes, observed versus reported evidence
and missing checks with reasons. Cite symbols, commands or before/after
results. Recheck stale claims. Use VERIFIED, PARTIAL, UNVERIFIED or
CONTRADICTED when useful. Mark unreproducible gate claims UNVERIFIED.

Follow the [modernization plan](docs/plans/2026-11-23-plan-modernization.md)
and [append-only numbered decisions](docs/plans/2026-11-23-decisions.md).
Keep design and reproducible gates in plans. For phase acceptance, deferred
failures or consequential decisions update the plan and record revision,
commands, results and open decisions in `docs/activities/YYYY-MM-DD-<topic>.md`.
Keep finding analysis there and index F-numbers in the
[findings log](docs/plans/2026-11-23-findings.md). Keep
[owner Q&A](docs/plans/2026-11-26-plan-owner-questions-and-answers.md) separate.

Committed `.scratch/` issues and specs become public on push. See
[issues](docs/agents/issue-tracker.md), [Status labels](docs/agents/triage-labels.md)
and [domain docs](docs/agents/domain.md) for the glossary and DEC-nnn log.
