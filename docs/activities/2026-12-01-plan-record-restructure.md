# 2026-12-01 · Plan and agent-rule restructure

- **Why.** An audit found that the modernization plan held design, decisions, findings and command evidence in one 243 KB file, and that `AGENTS.md` was duplicated byte-for-byte in `CLAUDE.md`. The owner approved the restructure on 2026-12-01 ([DEC-026 to DEC-035](../plans/2026-11-23-decisions.md)).
- **Scope.** Documentation and Git refs only. No file under `src/`, `tests/`, `scripts/` or `db_query/` changed.

## What changed

| Change | Result |
| --- | --- |
| Checkpoint refs | Deleted all six `refs/t3/orchestration-v2/checkpoints/...` refs, so a mirror push no longer publishes those six. Other local checkpoint refs exist since, so never push with a mirror option ([push rule](2026-12-22-publication-push-rule.md)). The commits remain in the object database until a future `git gc`. |
| Agent rules | `AGENTS.md` is the single rule file. `CLAUDE.md` is a pointer to it. |
| Decisions | [`2026-11-23-decisions.md`](../plans/2026-11-23-decisions.md), numbered `DEC-001` to `DEC-035`, append-only. |
| Findings | [`2026-11-23-findings.md`](../plans/2026-11-23-findings.md), F1–F291, each with its tier and a link to the note that defines it. |
| Evidence | Five command-evidence appendices moved verbatim to `docs/activities/2026-11-23-*-evidence.md`. |
| Plan | The plan now holds design, phases and gates, plus a pointer to each moved file. |

## Measurements

| Item | Before | After |
| --- | ---: | ---: |
| `2026-11-23-plan-modernization.md` words | 22,900 | 12,422 |
| The same file, fenced words | 9,686 | 855 |
| `AGENTS.md` words | 2,869 | 1,189 |
| `CLAUDE.md` words | 2,869 | 36 |

## Verification

- `npm run --silent lint:md` reported `Summary: 0 issues in 0 files` across the repository.
- A link check over 73 Markdown files reported 31 broken file targets and 1 broken anchor, identical to the pre-change baseline. Both are pre-existing: absolute `C:/Users/...` evidence paths, placeholder labels such as `path#L<n>`, and one `#L2981` anchor.
- The 229 inbound links to the moved evidence anchors were rewritten and resolve.
- The full test suite was not run. No isolated test environment was established, and `.env.test` isolation is unverified, so the 55 baseline failures could not be reproduced here.

## Not done

- The plan still explains the system with inline F-references in "Read this first". New findings no longer belong there, but the existing explanatory prose was preserved rather than rewritten.
- [`2026-11-26-plan-owner-questions-and-answers.md`](../plans/2026-11-26-plan-owner-questions-and-answers.md) still carries 77 open items across 8 sections. The owner has not approved a cap.
- The 55 baseline failures and the 135 disarmed tests remain open under DEC-019 and DEC-031.
