# Publication sanitization of the public tree · 2026-12-22

Task `task_a2d9154aebc9` records the owner's answers to D3 and D7 and prepares a
tree that may become public. Branch `chore/publication-sanitize` starts from local
`forge` at `c72e66a`, where W15 is integrated. The coordinator chose to keep the
operational `forge` and the owner's installation unchanged: this branch is
reviewed and kept, never merged into `forge` and never pushed. A separate dispatch
builds the isolated publication snapshot from it and runs the final history check
(G1): see [Publication snapshot](#publication-snapshot).

Only counts, classes, repository paths and line numbers appear here. No name or
host of the target application, no local path and no private artifact is written.

## Owner answers

The coordinator passed on the owner's exact answers on 2026-12-22:

| Question | Owner's answer | Record |
| --- | --- | --- |
| D3, [Publication Q3](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-q3--numbers-in-the-test-history): may the 22 numbers in the test data be published? | "ya, boleh" (yes) | DEC-093 |
| D7, [Publication Q4](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-q4--the-target-applications-name-and-hosts): may the target application's name and the addresses of its real site be visible in the public repository? | "tidak" (no) | DEC-093 |

Agents change neither the repository's visibility nor any history. The history of
`forge` holds the name and the hosts, so the original `forge`, and every branch
made from it, this one included, is never pushed, even after its latest files are
cleaned. Publication Q2 is asked again only for the SHA of the isolated
publication snapshot, after G1. The push guidance in the
[December 21 handoff](../handoff/2026-12-21-handoff.md#prosedur-pemeriksaan-publikasi-untuk-dispatch-berikutnya),
the [December 17 handoff](../handoff/2026-12-17-handoff.md), the
[W01 note](2026-12-21-w01-publication-check.md#update-2026-12-22), the
[register](2026-12-21-plan-handoff-recap.md#publication) and the owner Q&A now
says so.

## Public tree and operational forge

| | Public tree: this branch, then the publication snapshot | Operational local `forge` and the owner's installation |
| --- | --- | --- |
| Name and hosts of the target application | None in any tracked file, path or example | In code, tests and docs, and in the history |
| Rekap data-API origin | Read from `TASKBOT_REKAP_API_ORIGIN`, required for an HTTPS shop | Pinned in code; the setting is not read |
| Hosts the capture counts as the shop's own | The shop host, its siblings on the same registrable domain and the exact configured API host | The same, plus every host on the two pinned registrable domains |
| Merge and push | Kept for review and the snapshot. Never merged into `forge`, never pushed | Unchanged. Never pushed |

The public tree and the operational `forge` therefore differ in behavior only when
`TASKBOT_REKAP_API_ORIGIN` is missing or invalid: the public tree then records
`unsupported_origin`, reads nothing and settles nothing, while the sale runs as
before. Anyone running the public tree against an HTTPS shop adds that one line.
The owner's installation needs nothing, because it keeps running the operational
`forge`.

## Inventory

A private probe outside the repository scanned every tracked blob as bytes and
reported counts only. Its classes: the brand word, with separators allowed inside
it; the program name used as a host label; host-like tokens containing the brand,
split into real hosts under the two real registrable domains and look-alikes;
brand fragments; reversed and ROT13 forms; base64 at all three alignments, hex,
percent, `\x`, `\u`, HTML-entity, UTF-16LE and UTF-16BE encodings; and file paths.

| Class | `c72e66a` | This branch |
| --- | --- | --- |
| Brand word | 31 hits in 10 files: docs 3, scripts 1, src 1, tests 5 | 0 |
| Real hosts | 5 distinct under 2 registrable domains, 24 occurrences: src 1, scripts 2, tests 15, docs 6 | 0 |
| Look-alike test hosts containing the brand | 3 distinct, 5 occurrences, all in tests | 0 |
| Program name in a host label | 2 hits in 1 test file | 0 |
| Test function name containing the brand | 1 test, 2 occurrences | 0 |
| Paths, encoded, reversed and ROT13 forms | 0 | 0 |
| The `origin/forge` tree | 0 | — |

The four mascot PNGs were viewed: they show the mascot and no name or address.
The probe read the SQLite fixture's bytes with the other blobs: 0 hits. The
probe's self-test catches every planted form and flags none of 10 generic
phrases. A throwaway repository with nine planted blobs, including a file name
with the brand and each encoding, was caught in every class.

Kept on purpose, as the coordinator confirmed: generic business words such as
LPG, pangkalan and merchant, the shop's UI labels and its API paths. They name
neither the application nor a site address, and the sale and Rekap code need
them. A pattern scan cannot find a description of the application in other
words, and personal names in free text are out of its reach.

## Configuration

`TASKBOT_REKAP_API_ORIGIN` sits in the Rekap block of `.env.example`, empty. It is
read when a reader, observer or command starts, never at import:

- Accepted: exactly `https://` and a lowercase DNS name of at least two labels with
  an alphabetic top-level label, optionally with a port from 1 to 65535 other than
  443.
- Refused, with the existing code `unsupported_origin` and never the value: a
  missing or blank value, surrounding whitespace or quotes, another scheme or
  uppercase, any path including `/`, query, fragment or credentials, a trailing
  dot, empty labels or labels starting or ending with a hyphen, an underscore, an
  IP literal, a single label, `xn--` labels, a host over 253 characters, the
  default or an out-of-range port, and documentation or local names: `*.example`,
  `*.invalid`, `*.localhost`, `example.com`, `example.net` and `example.org` with
  their subdomains. `.test` names stay accepted so that tests can reach the
  configured path; they never resolve on the internet.
- The loopback dummy shop (`http://127.0.0.1:<port>`) ignores the setting and
  serves both origins, as before.
- Receipt recording uses only the shop origin and works without the setting.
- `scripts.rekap_reconcile` refuses before login with a message naming the
  setting. `scripts.rekap_capture` refuses before the browser starts.
- The value travels like the other `TASKBOT_REKAP_*` settings: `.env` → the
  process environment → the worker's child environment. The worker strips only
  the values the database owns.

The [user guide](../guides/how-to-use-taskbot.md#run-the-rekap-shadow-check) and the
[activation guide](../guides/recovery-activation.md) describe it.

## Changes

- `src/business_workflow/operator_run/rekap_reader.py`: `configured_api_origin()`,
  `shop_origin()` and `shop_origins()` replace the pinned host.
- `src/business_workflow/operator_run/rekap_receipt.py`: the recorder uses
  `shop_origin()`.
- `scripts/rekap_capture_browser.py`, `scripts/rekap_capture.py`: the capture takes
  the exact configured API host instead of the domain list, and its entry point
  refuses without a valid value.
- `scripts/rekap_reconcile.py`: a separate refusal for the API origin.
- Tests: `tests/unit/test_rekap_api_origin.py` (new, on the strict mypy list) and
  synthetic hosts in eight existing files. Docs: the guides, `.env.example`, two
  historical notes that named the hosts, the owner answers and the push guidance.

### Test mapping

No test was removed or weakened. One test was renamed, and the capture's shop-owned
set is narrower by decision.

| Before, at `c72e66a` | After | Assertions |
| --- | --- | --- |
| `test_rekap_capture_boundaries.py::test_<brand>_domains_are_shop_owned_across_registrable_domains`, two cases: the real shop host, and `shop.synthetic.invalid` | `test_configured_api_host_is_shop_owned_across_registrable_domains`, two cases: `app.shop.test` and `shop.synthetic.invalid` | Kept: the API host on another registrable domain is the shop's own; a sibling of the shop host is the shop's own when the shop is on its domain; a look-alike of the shop's domain, the API host under a `.invalid` suffix and a tracker are third party; the blocked-request split and the dependency flag. Added: another host on the API's domain and the API host with a trailing dot are third party, and the third-party set is asserted. Changed by decision: in the second case the sibling host on a domain the shop is not on is now third party, because no domain list remains |
| `test_default_port_shop_api_host_header_allows_publication` | Same ID | Same assertions with synthetic hosts; the API host is passed to the capture |
| `test_rekap_shadow_hook.py::test_https_shop_reads_data_only_from_the_api_host` | Same ID | Same assertions with a configured synthetic origin. Added: a sibling host and a port variant are not queued |
| RS1, RS2 and RS3 reader tests, 399 cases | Same IDs | Unchanged; the API constant is synthetic and set through the environment |
| Four capture entry-point tests | Same IDs | Unchanged; the setting is provided and one asserts the host passed on |

New: 82 cases in `test_rekap_api_origin.py`, 7 in the capture boundaries and 4 in
the reconcile command.

## Findings

### F804 · VERIFIED · Production code pinned the target application's data-API host

On `c72e66a`, `rekap_reader.py` defined the data-API origin as a constant, and
`shop_origins()` returned it for every non-loopback shop. That origin is the only
one from which the guarded reader, the pilot observer and `scripts.rekap_reconcile`
accept Rekap data. `scripts/rekap_capture_browser.py` listed the two registrable
domains. No existing configuration holds the host: `URL_APPLICATION` names the shop
on another registrable domain, and the database's runtime settings hold only that
URL. Removing the host from the code therefore needs a new setting, and an
installation without it loses Rekap reads and settlement. The coordinator kept the
operational `forge` as it is and confined the change to the public tree.

## Gates

Code and tests are commit `d7c79f0`; the next commit changes only Markdown. All
runs used the clean worktree, with no dotenv file in it and none set in the
environment, the dummy shop on loopback and synthetic records only.

| Gate | Result |
| --- | --- |
| Test first | With the five changed source files taken from `c72e66a`, every new or updated test file fails: the new file, the capture boundaries, reconcile, refusal and click files at import, the shadow hook with 1 failure and 21 errors, RS1, RS2 and RS3 with 196, 76 and 127 errors. Restored afterwards |
| Mutants | 15 of 15 killed, among them a placeholder or default port accepted, case or whitespace tolerated, the value in the error, a guessed origin, the API host's whole domain counted as the shop's, the capture or reconcile check dropped and the worker stripping the setting |
| `ruff format --check .`, `ruff check .`, `mypy .` | Clean: 423 files formatted, 413 source files with no mypy issue. A planted untyped function in the new strict-list module was caught |
| Full suite, no test database | 4,287 passed, 262 skipped, 0 failed, 22 subtests, in 24 minutes 51 seconds. The W15 record on `fe584c1` is 4,194 passed and 262 skipped; the 93 more are the new cases. The skips are the 258 opt-in database cases and 4 symlink cases Windows does not allow here |
| Contract and integration, no test database | 984 passed, 258 skipped, 0 failed, in 22 minutes 28 seconds. The 258 skips name the database opt-in, in 19 files |
| The 19 database files | Each on a newly created `taskbot_quota_test_` database of the Phase 1 test cluster, identity and name allow-list checked before every file: 318 passed, 0 failed. Afterwards 28 leftover test databases, as before the runs, and 0 test roles |
| Harness `api_db_settlement`, `api_input_settlement` | Both PASS on the loopback dummy shop without the setting: 3 sales settled in the database case, no `unsupported_origin`, postmaster unchanged |
| Golden master | `replay_external.ps1 -Mode golden`: PASS, 7 pairs, 56 business file comparisons, both operator tables and the diagnostic signatures; raw files clean in all 7 runs; the database failure-then-recovery drain identical; 14 disposable databases dropped. 5 minutes 52 seconds, postmaster unchanged |
| GUI, private target | `cargo fmt --check` and clippy with `-D warnings` for the default, `bench` and `fixture` features are clean. `cargo test --locked`: 363 passed, 5 ignored, as recorded for W16. No GUI file changed |
| Probe | Worktree, 797 tracked files including this note: 0 in every class; the committed tip is checked again before review |
| Markdown | `markdownlint-cli2` over all 212 Markdown files: 0 issues. The relative links in the 12 changed files: 1,473, and 3 that do not resolve, all already on `c72e66a`: two `#L` line anchors into Python files and `AGENTS.md#agent-skills` in the December 5 handoff |
| Diff hygiene | `git diff --check` clean. The set of 16-digit numbers is the same 156 as on `c72e66a`. The added addresses are reserved names (`.test`, `.invalid`, `.example`, `.localhost` and the `example` domains), loopback and documentation IPs, and malformed forms the refusal tests feed in. The only added email-shaped value is the synthetic `.invalid` address the capture tests already used; no user path or credential was added |

### Incidental observations

- One contract and integration sweep was cut off by the agent's own time limit
  just before its summary, with one failure mark and no report. By its position
  it was the third case of
  `tests/integration/test_rekap_capture.py::test_capture_click_guard_rejects_a_misdirected_report_tile`.
  That file is unchanged here. The case passed in the full suite, the file alone
  (22 passed), the full rerun of the sweep and 5 more rounds of its three cases
  (15 passed). The cause is unknown.
- `tests/harness/test_process_job.py`, unchanged here, can leave a suspended
  Python process behind. Its `sentinel` fixture kills the stand-in within
  milliseconds; the virtual environment's `python.exe` is a launcher, and when it
  dies before it resumes its interpreter child, the child stays suspended with
  no CPU time. Running the file's tests one by one left such a process after two
  of the fastest tests. Older ones from other worktrees exist on this machine.

## Open risks

- Closed on 2026-12-22: the operational `forge` now records DEC-093, F804, the
  owner answers and the push prohibition at `b6f79c2`, a documents-only change
  ([push rule](2026-12-22-publication-push-rule.md)).
- The public tree's Rekap path is proven with synthetic hosts only. Agents never
  run it against the real shop.
- This branch shares the history of `forge`, which holds the name and the hosts.
  Never push it.
- Generic business words, UI labels and API paths stay and can hint at the
  application's field to an informed reader.
- The probe is pattern-based. A description in other words or a personal name in
  free text is out of its reach.

## Publication snapshot

Task `task_6f1dcd807276` built the snapshot on 2026-12-22 on local branch
`chore/publication-snapshot-r2`. It is one commit, and its only parent is
`origin/forge` at `254bfbf`, confirmed by a fresh fetch. No commit of the private
`forge` history is among its ancestors, so none would be sent. It is not merged
into `forge`.

- **Content.** The tree of `5ce8aaa`. Outside Markdown under `docs/`, only 13 test
  files differ ([test fixtures](#test-fixtures)). All other files, the program's
  code included, are byte-identical. The gates were run again on the snapshot's code
  ([gates of the snapshot](#gates-of-the-snapshot)).
- **Documents.** The push rule of `forge` `b6f79c2` replaces the wording of this
  branch, with its withdrawal notes on the older handoffs. DEC-093 and F804 have
  one wording each, the [push rule note](2026-12-22-publication-push-rule.md) is included, and no document
  names a direct push of `forge` as a step any more.
- **Links.** Dated records from November still link to source files that were moved
  later, and to private evidence on the owner's PC. Those links do not open on
  GitHub. They stay as written, because they describe the revision of that day.
- **Cited revisions.** The records cite commits, branches and worktrees of the
  private local history. On GitHub only commits up to `254bfbf` resolve. The
  citations stay, because they tie each result to the revision it was measured on.
- **SHA and G1.** A commit cannot name its own SHA. The coordinator keeps the SHA
  and the G1 counts for it outside the repository and asks Publication Q2 for that
  SHA only.
- **After a push.** GitHub's `forge` would then hold the snapshot, and the local
  `forge` would diverge from it on purpose. Never pull, sync, merge or rebase
  `origin/forge` into the local `forge`: a later push of the result would send the
  private history.

### Test fixtures

The customer numbers in 13 test files were consolidated: these tests now reuse
fixture numbers that other tests already carry. This applies
the optional step in [Publication Q3](../plans/2026-11-26-plan-owner-questions-and-answers.md#publication-q3--numbers-in-the-test-history)
to part of the test data.
No new number was added, and the structurally valid numbers in the snapshot are a
subset of the 27 reviewed ones. No test was removed, renamed or weakened: the 4,520
test IDs of the default collection (unit, contract and integration) and the 29 of
`tests/harness`, which that collection leaves out, are each the same as before.

| File | Change | Assertions |
| --- | --- | --- |
| `tests/harness/shop.py` | The number of the `unclear` customer | Unchanged. The harness finds customers by label, and the numeric order of the queue is the same |
| `tests/contract/test_transaction_processor.py` | The numbers of the one-customer and two-customer flows | Unchanged. The two customers still differ |
| `tests/contract/test_reporting_and_main.py`, `tests/unit/test_artifact_metadata.py`, `tests/unit/test_nik_parsing_release.py` | The number and the masked form expected for it | Same rule: the first six and last six digits stay, the four between them are hidden |
| `tests/unit/test_customer_workflow.py` | The number, and the birth date expected in `test_update_uses_parsed_region_and_birth_date_then_restarts_same_nik` | Same fields: region, city, day, month and year from the parsed number |
| `tests/unit/test_interaction_diagnostics.py` | The number, plain and with dashes | Unchanged |
| `tests/unit/test_customer_page_objects.py`, `tests/unit/test_logging_utils.py`, `tests/unit/test_page_objects.py`, `tests/unit/test_receipt_id_redaction.py` | The number | Unchanged |
| `tests/unit/test_status_rules.py` | The start of the generated block | Unchanged. One distinct valid number per status |
| `tests/contract/test_status_rules_postgres.py` | A list of 20 numbers replaces a generated block | Unchanged. All are in the same district, and every number the tests parse is valid. Index 0 is never parsed and has birth-day code 00; with a valid number there the same cases pass, and with a wrong queue rule for index 0 the rule test fails |

### Gates of the snapshot

Run on the snapshot's code in its own clean worktree, with no dotenv file in reach, the
dummy shop on loopback and synthetic records only. After the runs only Markdown
changed.

| Gate | Result |
| --- | --- |
| `ruff format --check .`, `ruff check .`, `mypy .` | Clean: 423 files formatted, 413 source files with no mypy issue |
| Full suite, no test database | 4,258 passed, 262 skipped, 0 failed, in 65 parallel parts: the unit folder and each of the 64 contract and integration files in its own process. The 29 harness self-tests pass too, which gives the 4,287 of the gates above |
| The 19 database files | Each on a new allow-listed test database: 318 passed. `test_status_rules_postgres.py` first failed one case, because the queue query leaves out numbers of another district and index 0 was one. With a number of the same district it passes 22 of 22 |
| Harness `unclear`, `stock`, `direct`, `api_sequence`, `api_parity`, `api_db_settlement`, `api_input_settlement` | All 7 PASS |
| Golden master | PASS, 7 pairs, 56 business file comparisons, raw files clean in all 7 runs, the failure-then-recovery drain identical, 14 disposable databases dropped. 5 minutes 13 seconds, postmaster unchanged |
| GUI | Not run again. No GUI file differs from `5ce8aaa` |

## Next

1. The sanitized branch stays unmerged and unpushed. The coordinator reviews the
   snapshot.
2. The owner answers Publication Q2 for the snapshot's SHA. Nothing is pushed
   before that.
