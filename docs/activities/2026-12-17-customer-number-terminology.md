# Customer number terminology · 2026-12-17

**Objective.** The owner asked that documentation say "customer number" (English) or "nomor kustomer" (Indonesian) instead of the older identity-number abbreviation, because the target application now uses those words. Scope: tracked Markdown (README, WIKI, guides, plans, activities, handoffs), `.env.example` comments and the API's human titles and descriptions at source. No runtime renames.

## Changes

- Prose, headings, tables and text diagrams now say "customer number", with natural phrasing such as "restart for the same customer", "per customer" and "under-17 customers". The Indonesian plan uses "nomor kustomer".
- Public pages (README, WIKI, guides, GUI README, product notes) paraphrase shop dialogs, GUI labels and stored status texts that contain the abbreviation. They mark these as *summary* and link to the exact text in the source. README names no customer list key; it points to the commented `.env.example` and the [WIKI configuration](../../WIKI.md#configuration).
- Renamed headings changed five anchors; every link to them was updated: the WIKI section on customer data, the first item of the Indonesian GUI usability plan, December 2 handoff D2, GUI Q2 in the owner Q&A and the release procedure in [How to use TaskBot](../guides/how-to-use-taskbot.md#release-a-customer-held-after-a-failed-customer-number-check).
- The [glossary](../guides/glossary.md) row is now "Customer number (*nomor kustomer*)". [Domain docs](../agents/domain.md) carry a short rule for future docs.
- `.env.example` comments describe masking, the customer number lists and the pacing channel in the new words. Keys and values are unchanged.
- `src/api/http/models.py` and `routes.py`: the customer number fields have the title "Customer number", the masking setting "Mask customer numbers", and four descriptions use the new words. `docs/api/` was regenerated with `scripts/export_openapi.py`.

## Kept on purpose

- Names a reader must type or match: configuration keys in the WIKI configuration section and `.env.example`, the database column in the glossary's column table, API field names, file paths, module commands, branch and test names.
- Historical records: fenced command output, quoted logs, SQL and exact texts in earlier plans, activities and handoffs.
- The GUI checkbox label itself. Renaming it is a GUI code change, with its tests, outside this docs task.
- Code comments and docstrings outside the API metadata.

## Evidence

| Check | Result |
| --- | --- |
| Residual scan of public pages (README, WIKI, guides, GUI README, product notes, agent docs) | README has no occurrence. Other matches are the kept names above or link targets. |
| Residual scan of all Markdown prose outside code spans, fences and link targets | Remaining matches are historical exact shop texts, the GUI label in historical records, the SQL column and stored status strings. |
| OpenAPI before and after, ignoring `title` and `description` | Structurally equal for both documents. Only 15 metadata values changed in each. |
| Relative links and anchors across all Markdown | Same broken list as before the change (128, all pre-existing). No new broken anchors. |
| `npm run --silent lint:md` | 0 issues. |
| `ruff format --check .`, `ruff check .`, `mypy .` | Pass. |
| API contract tests (`test_api_openapi`, `test_api_http`, `test_api_switches`, DB2 preview, standalone runs, diagnostics) | 168 passed, 15 skipped. |
| Full suite and GUI drift test | Recorded in the task handoff. |
