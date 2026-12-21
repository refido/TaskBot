# Publication docs and ignore rules · 2026-12-17

**Objective.** Make the repository presentable before the first push to GitHub: a concise README with working GUI and API usage (including the P0 run diagnosis, `d7fbdee`), a `WIKI.md` in the repository (GitHub's wiki is off), a one-line explanation of each tracked `db_query/` file, and ignore rules that keep private artifacts out. Local docs and ignore changes only: no push, history rewrite or deletion.

## Changes

- `README.md` is now a front page: components, install, configuration, run, operator API with the P0 table, desktop GUI, reports, development and data safety. Its existing anchors stay (`install`, `configuration`, `postgresql`, `run`, `reports`, `development`, `find-an-operators-input-result-and-quota`).
- `WIKI.md` holds the long reference moved word for word from the README (features, workflow catalogue with its `complete-workflow-catalogue` anchor, customer number data, configuration, reports, run status, architecture, tests) and a map of every Markdown document. The three plan links to the moved workflow sections now point to `WIKI.md`.
- Configuration examples use `<placeholders>` with a replace-before-use note. Install never overwrites an existing `.env`. The README says the CLI refuses with `TASKBOT_REKAP_SETTLEMENT=1`, to use one backend and not to sell for the same operators from two places, and that masking does not cover `.env`, the operator tables, the quota journal or `MASK=0` reports.
- `db_query/README.md` explains each tracked file, names the required migration (004 and its grants) and the optional ones (005 upgrade, 006, 007), excludes 003 and undo scripts from installation, and says what may be published.
- `docs/guides/gui-user-guide.md` describes the P0 worker line, **Today's run evidence** and **Why the run ended**; the old "no worker heartbeat" text was out of date.
- `.gitignore`: ignores raw `*.sql` everywhere before the exact `db_query/` allow-list, which now includes the 007 pair (tracked, but missing from the list); ignores all dotenv variants except `.env.example`, dumps and backups, CSV/TSV/Excel exports, SQLite files except the one tracked test fixture, browser state (`storage_state`, `storage-state` and `storageState` variants, `*.har`, `cookies*.json`), passfiles, keys and `.claude/settings.local.json`.

## Evidence

| Check | Result |
| --- | --- |
| Tracked `db_query/` files scanned for 16-digit numbers, emails, addresses, secrets and string literals | Only the loopback guard, the placeholder shop URL and a `<choose one>` password placeholder; no customer data. |
| `git ls-files -ci --exclude-standard` | No tracked file is ignored. |
| `git check-ignore --no-index` on 43 synthetic paths, then 21 more after review (`export.sql`, `local/storage-state.json`, `tests/private.csv` and others) | Dotenv variants, new `db_query/` SQL, dumps, exports, state and key files ignored; `.env.example`, allow-listed SQL, sources, docs, tests and fixtures kept. |
| Relative links and anchors in the five changed docs | 0 broken. Across all docs the broken count is unchanged (145, all pre-existing `#Lnnn` or historical anchors). |
| `npm exec --offline -- markdownlint-cli2 "**/*.md"` | 0 issues in 194 files. |
| `python -m scripts.taskbot_api --help` and `runs --help` (dotenv disabled) | `runs worker` and `runs evidence` exist as documented. |
| `docs/api/openapi.json` | Has `/v1/worker`, `/v1/run-evidence` and `/v1/runs/{run_id}`. |

## Open risks

- No `LICENSE` file: a public repository without one is "all rights reserved". The owner decides.
- Ignore rules protect new files only. Anything already in Git history stays there.
