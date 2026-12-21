# Publication push rule on `forge` · 2026-12-22

Task `task_a2d9154aebc9`, branch `docs/publication-push-rule` from local `forge`
`c72e66a`. This documents-only change records the owner's answers to D3 and D7 as
DEC-093, records F804, and replaces the guidance that named local `forge` as the
branch to push. No code, test, configuration or installation changes. The public
tree carries this note as the record of that change; its own changes are in the
[sanitization note](2026-12-22-publication-sanitize.md).

Only counts, repository paths and line numbers appear here. The name and the hosts
of the target application are left out on purpose.

## Owner answers

The coordinator passed on the owner's exact answers on 2026-12-22:

| Question | Owner's answer |
| --- | --- |
| D3, [Publication Q3](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-q3--numbers-in-the-test-history): may the 22 numbers in the test data be published? | "ya, boleh" (yes) |
| D7, [Publication Q4](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-q4--the-target-applications-name-and-hosts): may the target application's name and the addresses of its real site be visible in the public repository? | "tidak" (no) |

## The rule

- Never push the original `forge` or any branch made from it, even after the latest
  files are cleaned. Their history keeps the name and the hosts, the GitHub
  repository is public, and history is not rewritten.
- Publication goes only through a separate sanitized snapshot based on
  `origin/forge`. Its own dispatch builds it, runs G1 over every commit it would
  send, and asks Publication Q2 for that snapshot's SHA only.
- Never push with `--mirror` or a wildcard refspec.

The sanitized tree the snapshot starts from is on local branch
`chore/publication-sanitize` at `5ce8aaa`, reviewed by the coordinator. It is made
from `forge`, so the rule covers it too: it is neither merged nor pushed.

## F804 on the operational `forge`

The [sanitization note](2026-12-22-publication-sanitize.md#f804--verified--production-code-pinned-the-target-applications-data-api-host)
defines F804 for the public tree, where the host is gone from the code. This is
the operational side.

At `c72e66a`, `src/business_workflow/operator_run/rekap_reader.py:45` defines the
data-API origin as a constant, and `shop_origins()` returns it for every shop that
is not on loopback (line 454). The guarded reader, the pilot observer and
`scripts.rekap_reconcile` accept Rekap data only from that origin.
`scripts/rekap_capture_browser.py:72` lists the shop's two registrable domains.
Published code would therefore show the site's addresses, which the owner declined.

The coordinator decided to keep `forge` as it is, because the owner's installation
runs from it. `forge` has no setting for this host and needs none, so nothing is
added to `.env`. Only the sanitized tree removes the host from the code.

## Guidance replaced

| File | Change |
| --- | --- |
| [Owner Q&A](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-and-privacy-questions) | Q3 and Q4 answered. The Q2 suggestion no longer pushes `forge` and waits for the snapshot's SHA |
| [December 21 handoff](../handoff/2026-12-21-handoff.md#prosedur-pemeriksaan-publikasi-untuk-dispatch-berikutnya) | Procedure steps 1 and 9, D1, D3, D7, checklist c and d, the dispatch table and the risk |
| [December 17 handoff](../handoff/2026-12-17-handoff.md#9-prioritas-18-desember) | The push step |
| [W01 note](2026-12-21-w01-publication-check.md#update-2026-12-22) | Gate G2 and next step 3 |
| [Register](2026-12-21-plan-handoff-recap.md#publication) | W03, W04, W47 and the gates |
| December [2](../handoff/2026-12-02-handoff.md#d4--push-forge-to-github), [5](../handoff/2026-12-05-handoff.md#d7--push-forge-to-github-carried-over), [6](../handoff/2026-12-06-handoff.md), [14](../handoff/2026-12-14-handoff.md#d3--push-forge-to-github-carried-over) and [16](../handoff/2026-12-16-handoff.md) handoffs | The recommendation to push `forge` is marked withdrawn |

## Verification

| Check | Result |
| --- | --- |
| Scope | 13 files, all under `docs/`. No application, database or golden-master run, because no code changed |
| `markdownlint-cli2` over all 212 Markdown files | 0 issues |
| Relative links and anchors in the 13 files | 1 of 1,593 does not resolve: `AGENTS.md#agent-skills` in the December 5 handoff, already so at `c72e66a`. Three planted errors, two anchors and one file: 3 of 3 caught |
| Private count probe for the name and the hosts | 0 in the added lines. The tree's counts equal those of `c72e66a` in every class, so this change neither adds nor removes one |
| Records | 662 finding rows, all unique, matching the coverage line. 93 decision rows, all unique |
| The literal command that pushed `forge` | 0 occurrences left in tracked files |
| `git diff --check` and added lines | Clean. No run of 12 or more digits, email, URL, IP or user path |

## Open risks

- **A bare push still works.** `forge` tracks `origin/forge` and is checked out in
  the main folder, so `git push` without arguments, or an editor's sync button,
  would publish it. Nothing technical blocks that. A local `pre-push` hook or a
  disabled push remote for `forge` would, but both change the owner's setup and
  need the owner's approval.
- **Merging spreads the history.** Local `main` and `development` match their
  fetched `origin` branches and hold none of it. After a merge of `forge` into
  `development`, pushing `development` would publish the same history.
- **No copy on GitHub.** 1,000 commits of `forge` at `c72e66a` are on no fetched
  `origin` branch, and the snapshot will not carry them. Unless the owner has
  another backup, they exist only on this PC. A private copy, for example a
  `git bundle` on another disk, is the owner's choice.
- **Two wordings of the same records.** `5ce8aaa` held DEC-093 and F804 under the
  same numbers with text that fits the sanitized tree, and it lacked the notes on
  the December 2, 5, 6, 14 and 16 handoffs. Resolved in the
  [publication snapshot](2026-12-22-publication-sanitize.md#publication-snapshot), which carries one wording and
  all the notes.
