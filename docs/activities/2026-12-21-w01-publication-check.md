# W01 publication check of `forge` · 2026-12-21

W01 is the publication check in the
[December 21 handoff](../handoff/2026-12-21-handoff.md#prosedur-pemeriksaan-publikasi-untuk-dispatch-berikutnya)
and the [open-work register](2026-12-21-plan-handoff-recap.md#publication).
Analysis task `task_8f6e61c336bb` ran it on 2026-12-21 against local `forge` at
`4c6c405`. Its second revision replaces the first wherever the two differ, and
the coordinator reviewed that revision. Docs task `task_cd202013d267` wrote this
note and rechecked from local Git what it could without a fetch.

Only counts, classes, repository paths and line numbers appear here. No value,
no name or host of the real target application, no local path and no private
artifact is written. The W01 scripts and their redacted outputs stay outside
the repository.

## Scope

- **Range.** `254bfbf..4c6c405`, from `origin/forge` as fetched on 2026-12-21
  to local `forge` before this note. The evidence covers that range only.
- **G1 is not cleared for a later tip.** This note and the record updates that
  come with it move `forge`. Before the agents confirm readiness to the owner,
  W01 runs again on the final tip with the revision 2 method below, and the
  coordinator reviews that run.
- Authorized and done: one `git fetch origin` without `--prune`, and read-only
  GitHub calls. Not done: push, GitHub writes, dotenv reads, tests, database or
  live runs.

## Results

In this note, "on GitHub" means in the remote history W01 scanned: everything
reachable from the `origin` branches as fetched on 2026-12-21 (`forge`, `main`
and `development`). GitHub content outside those branches was not scanned.

| Check | Result | Basis |
| --- | --- | --- |
| Destination | The GitHub repository is **public**. Branch protection is off. Secret scanning and push protection are disabled. Issues #19–#28 are open and no pull request is open | W01 read-only calls, reviewed |
| Fast-forward | `origin/forge` at `254bfbf` is an ancestor of `4c6c405`: 0 behind, 980 ahead | W01 after the fetch, reviewed. Rechecked on the cached ref |
| Push setup | `origin` has the default fetch refspec and no push or mirror refspec | W01. Rechecked |
| Local-only refs | 12 `refs/codex/...` and 273 `refs/orca/...` at the audit, 279 `refs/orca/...` when this note was written. Orca adds more over time. All stay local, so never push with `--mirror` or a wildcard refspec | W01. Recounted |
| 16-digit numbers | 27 under the strict definition, 0 new since `d7a8f24`. 5 already on GitHub, 22 first-time | [Section below](#16-digit-numbers). Rechecked |
| Secrets | No secret confirmed within the scan limits | [Secret review](#secret-review) |
| Identities | One author and committer address in the range, already on GitHub. Commit messages hold no sensitive value | W01 |
| Phone numbers | 0. Every hit was a digest fragment | W01 |
| IP addresses | Loopback, one documentation-range address, `0.0.0.0`, two private-range test inputs and one version string | W01 |
| User folders | Paths name only the generic `user` account | W01 |
| Files | No dotenv file other than `.env.example`, no HAR, browser state or `.scratch/` file. No blob is over 1 MB | W01 |
| SQLite fixture | `tests/fixtures/quota/legacy.sqlite3` holds 1 table and 1 row, with no 16-digit number or email | W01, shape only |
| Target application name | The real target application's name appears 0 times in the remote history W01 scanned. The push would add it in 104 blobs, 10 of them files at the tip. Host names were not counted as a separate class | W01, reported. Not rechecked, so that the name stays out of this task. [Publication Q4](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-q4--the-target-applications-name-and-hosts) |
| Markdown lint | 207 files, 0 issues, mutation probe caught | W01 |
| Tests | Not re-run. No file outside `docs/` changed between `877712d` and `4c6c405`. On `877712d` the full suite passed 3932 with 252 skipped, and the golden master passed all seven pairs | [December 20 checks](2026-12-20-recovery-handoff.md#other-checks). Rechecked with `git diff` |

Optional owner action from W01: turn on GitHub secret scanning and push
protection for the repository. Agents do not change GitHub settings.

## 16-digit numbers

Numbers are found in three separate steps, so that a hit inside a longer
token is reported instead of silently dropped:

1. **Candidates.** Every run of exactly 16 digits with no digit directly before
   or after it. Letters may touch the run, so runs inside hexadecimal digests
   and other tokens are candidates too. W01 also extracted 16 digits split by
   spaces, dots or hyphens.
2. **Structure.** The **strict definition**: the province, regency and district
   codes of the candidate all exist in `nik_region_mapping.json`, and its
   birth-date digits form a valid date, with 40 added to the day for women. A
   looser variant checks only the province code and the date.
3. **Context.** Each structurally valid candidate is then classed as standalone,
   with no letter or digit on either side, or embedded in a longer token such
   as a digest. Both classes are reported.

The 27 below are strict and standalone. No strict candidate is embedded. The
one embedded value with a valid province and date is the digest fragment of
[F785](#f785--verified--the-extra-number-is-a-digest-fragment).

| Set | Count |
| --- | --- |
| Strict numbers in all blobs reachable from `d7a8f24` | 27 |
| Strict numbers in the blobs the range adds | The same 27 |
| Strict numbers added since `d7a8f24` | 0 |
| Of the 27, already in the fetched remote history, so on GitHub | 5 |
| Of the 27, reaching GitHub for the first time with a push | 22 |

All 27 occur as standalone numbers, not inside digests. The 22 first-time
numbers are all in the tip, in seven test files. Some appear in more than one
file.

| File at `4c6c405` | Lines |
| --- | --- |
| `tests/harness/database_cases.py` | 47–49 |
| `tests/harness/recovery_seed.py` | 3 |
| `tests/harness/settlement_cases.py` | 32–36 |
| `tests/harness/shop.py` | 13–21 |
| `tests/harness/worker_shop.py` | 53, 64 |
| `tests/unit/test_nik_parsing_release.py` | 19 |
| `tests/unit/test_rekap_reconcile_command.py` | 38, 39 |

Outside the 27, three values have a valid province code and birth date. Two
are standalone numbers that fail the regency or district check, both on GitHub
since before this range. The third is the digest fragment of
[F785](#f785--verified--the-extra-number-is-a-digest-fragment).

What the owner said on 2026-12-17, that all 27 numbers are dummy, refers to the
list they checked then. Whether that list is the same 27 is not known
([F784](#f784--verified--the-december-17-split-of-6-and-21-does-not-reproduce)).

## Secret review

Revision 2 method over the range `254bfbf..4c6c405`:

- Extractors for quoted and unquoted values (YAML, INI, dotenv, PowerShell),
  command-line and PowerShell flags, connection strings, SecureString and URL
  credentials. Overlapping matches are kept, so a harmless key on the same line
  cannot hide a credential key.
- Recall probe: of 98 random literals planted in 14 syntaxes, all 98 were
  flagged. Of 7 reference or template probe lines, 0 were flagged as literals.
- 409 distinct key and value pairs: 148 expressions or references, 65 templates
  or trivial values and 196 literal-looking values.
- 48 of the 196 were explained automatically: dependency manifests 13, OpenAPI
  schema 11, code type annotations 12, prose with spaces 8, Rust enum labels 3
  and SQL identifiers 1.
- The other 148, plus 2 of those 48 that were only partly explained, were
  reviewed with masked contexts. 81 values already exist exactly on GitHub, and
  none of them looks random. 69 are not on GitHub: 40 are names or single words
  such as header names, environment variable names, file patterns and list
  entries, and 29 were scored one by one, with none looking random.
- The five values of 33–64 characters, all in test or rehearsal code, are
  phrases of 6–11 word chunks. Three carry the marker words synthetic, example,
  invalid or fixture, and the two GUI test values carry secret or token. The
  rest are code types, prose, proxy bypass lists, test constructs, the
  dummy-shop harness PIN and a 6-digit PIN next to other synthetic constants.

**Result: no secret confirmed within these limits.**

- Regex-based. It reads text, and the raw bytes of binaries and zip members.
- Images are not read (no OCR).
- Personal names in free text cannot be detected.
- Nothing was compared with real credentials, because agents never read dotenv
  files.

## Corrections to revision 1

Revision 1 never entered the repository. Its claims are listed so that later
readers know which ones were withdrawn.

| Item | Revision 1 | Revision 2, reviewed |
| --- | --- | --- |
| `PGPASSWORD` | A 21-character test-database password under `PGPASSWORD`, already on GitHub | Withdrawn as a false positive ([F786](#f786--verified--the-first-secret-scan-was-unreliable)) |
| Secret scan | No secrets: 81 pairs, 17 not placeholders, 6 new values | No secret confirmed within the scan limits. The first filter was too broad |
| Pair counts | 17 pairs that were not placeholders, 10 of them absent from GitHub | 17 hits are 16 distinct pairs. Of the 10 pairs absent from GitHub, 3 values exist exactly on GitHub under other keys. That leaves 7 hits with 6 distinct values, because the harness keys `PIN` and `pin_user` share one value |
| Extra number | A number outside the 27, to go back to the owner | A digest fragment, not a customer number. No owner decision is needed ([F785](#f785--verified--the-extra-number-is-a-digest-fragment)) |
| The 27 | Identical to the set of the December 17 audit | Only the computed set is the same. Whether it equals the owner's checked list cannot be inferred ([F784](#f784--verified--the-december-17-split-of-6-and-21-does-not-reproduce)) |

## Findings

### F784 · VERIFIED · The December 17 split of 6 and 21 does not reproduce

The December 17 audit recorded 27 structurally valid numbers in the history,
6 already on GitHub and 21 first-time
([12-17 §8.1](../handoff/2026-12-17-handoff.md#81-audit-riwayat-dan-privasi-analisis)).
It kept counts only. No definition W01 tried reproduces that split. The strict
definition gives 27, 5 and 22, and a looser one 28, 6 and 22. The strict set in
the range equals the strict set computed from the `d7a8f24` history, so no
number was added since that audit. Whether these 27 are the 27 the owner checked
on 2026-12-17 cannot be inferred from the record. The owner confirms it by
comparing the 22 first-time numbers at the
[listed locations](#16-digit-numbers) with that list
([Publication Q3](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-q3--numbers-in-the-test-history)).

### F785 · VERIFIED · The extra number is a digest fragment

The only value outside the 27 that revision 1 sent back to the owner is a run of
16 digits inside a 64-character lowercase SHA-256 hex digest, at
`edges_False.meta_after_each_row[6]` in
`tests/contract/reporter_aggregation_legacy.json`. It exists only in the blob of
`f68bd11`, which regenerated that digest. `14a56e1` restored the frozen golden
file, so the value is in intermediate history only. It is absent at `254bfbf`
and `4c6c405`, never occurs as a standalone number, and differs in at least 12
of its 16 digits from every strict number. It is not a customer number and needs no
owner decision.

### F786 · VERIFIED · The first secret scan was unreliable

- **False positive.** The "password" was the first 21 characters of a
  PowerShell .NET call, cut off at its first quote. On `254bfbf` the
  [Phase 1 baseline note](2026-11-23-phase-1-behavior-baseline.md) assigns
  `PGPASSWORD` six times, four times as `$env:PGPASSWORD =` and twice as a
  dictionary entry, and `TASKBOT_P1_DB_SECRET` six times. Each assignment takes
  a variable or a .NET call.
- **Low recall.** Its placeholder filter dismissed a value when it contained
  hint substrings such as `pass`, `local`, `admin`, `test`, `$`, `ok` or `%`.
  Of the 98 probe literals it extracted 64, dismissed 58 of those and flagged 6.
  It missed unquoted YAML, PowerShell `-Password`, connection strings and
  SecureString entirely.

The revision 2 method and its limits are in the [secret review](#secret-review).
The rerun on the final tip uses that method.

## Rechecked by this task

Local Git only, on 2026-12-21, without a fetch. Values were compared in memory
and never printed.

| Check | Command | Result |
| --- | --- | --- |
| 16-digit sets | In-memory Python over the blobs from `git rev-list --objects` for `d7a8f24`, `254bfbf`, all `origin` branches, `254bfbf..4c6c405` and `4c6c405`, with the three steps above. It printed counts, paths and line numbers only | 27 in the `d7a8f24` history and in the tip history, the same 27 in the range, 0 new. 5 in the remote history, the same 5 whether only `origin/forge` or all three `origin` branches are read (771 blobs either way). 22 first-time, all at the seven files and lines above. 0 strict candidates embedded in a longer token. Two standalone values with only a valid province and date, both in the remote history. One digest fragment |
| Digest fragment | The same check on each commit that touched the golden file | 1 hit in `f68bd11`. 0 in `5da2369`, `14a56e1`, `254bfbf` and `4c6c405` |
| `PGPASSWORD` | In-memory classification of every `PGPASSWORD` and `TASKBOT_P1_DB_SECRET` assignment in the files of `254bfbf` by the form of its assigned expression. It printed counts only, never a line or value | `PGPASSWORD`: 2 `$env:` assignments from a variable, 2 from a .NET call and 2 dictionary entries from a variable. `TASKBOT_P1_DB_SECRET`: 6 `$env:` assignments from a .NET call. Each of the 8 .NET calls reaches its first quote after 21 characters |
| Fast-forward | `git rev-list --left-right --count origin/forge...4c6c405` | `0 980` |
| Local-only refs | `git for-each-ref refs/codex` and `refs/orca` | 12 and 279 |
| Code since the last test run | `git diff --stat 877712d 4c6c405 -- . ":!docs"` | Empty |

Not rechecked: GitHub's live state, the secret review and the target
application's counts. They rely on the reviewed W01 report. A future check
must not print matched lines or values: classify in memory and print counts.

## Gates after W01

| Gate | State on 2026-12-21 |
| --- | --- |
| G1 | Reviewed for `254bfbf..4c6c405` only. Open for the final tip, which includes this correction |
| G2 | Open. [Publication Q3](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-q3--numbers-in-the-test-history) (the 22 first-time numbers) and [Publication Q4](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-q4--the-target-applications-name-and-hosts) (the target application's name and hosts) have no answer. Answered on 2026-12-22: Q3 yes, Q4 no (DEC-093) |
| G3 | Open. [Publication Q2](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-q2--push-forge-to-github) waits for the final SHA after readiness is confirmed. No push is approved |

## Next

1. After this correction merges, A dispatches a fresh W01 run on the final tip
   with the revision 2 method. It also counts the target application's name and
   host names as separate classes. Any later merge into `forge` repeats it.
2. The owner answers Publication Q3 and Q4, then Publication Q2 for the SHA the
   agents name.
3. **Replaced on 2026-12-22:** never push the original `forge` or a branch made
   from it. See the update below.

The next implementation work is W16, then W15.

## Update 2026-12-22

The owner answered Publication Q3 yes and Publication Q4 no (DEC-093). The
history of `forge` holds the target application's name and hosts, so the original
`forge` and every branch made from it must never be pushed, even after the latest
files are cleaned. Publication goes only through a separate sanitized snapshot
based on `origin/forge`. Its own dispatch builds it and runs G1 over every commit
it would send, and Publication Q2 is asked for that snapshot's SHA only. Right
before that push, fetch again and confirm `origin/forge` is still an ancestor of
the snapshot. The [push rule note](2026-12-22-publication-push-rule.md) records the
decision, and the [sanitization note](2026-12-22-publication-sanitize.md#publication-snapshot) the public tree, F804
and the snapshot.
