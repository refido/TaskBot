# Structure Phase R8 · Split the puzzle solver by job (sixth R8 iteration)

- **What is true now.** `src/puzzle_solving/image_matching/puzzle_solver.py` (904 lines) is split by job. `PuzzleSolver` keeps the main search and `discern_xy` (5 methods, 479 lines). Preparing the images, the fallback search and candidate refinement moved word for word to three mixins, and the two match-context records to their own module ([F244](#f244--verified--the-split-moved-code-word-for-word-and-is-the-same-code-at-run-time)). Branch `structure/r8-split-puzzle-solver`, from `forge` at `54fd6b9`. Waits for owner review.
- **Behavior.** Unchanged. Seeded synthetic puzzles give the same match results and write byte-identical files ([F245](#f245--verified--the-puzzle-diagnostics-are-byte-identical)); the golden master passes, and no test that passed before fails ([F246](#f246--verified--tests-and-golden-master)).
- **No test patch is affected.** No test replaces anything on this module.

| Module | Holds | Lines |
| --- | --- | --- |
| [`puzzle_solver.py`](../../src/puzzle_solving/image_matching/puzzle_solver.py) | `PuzzleSolver`: `discern_xy`, `find_position_of_slide`, the main search | 479 |
| [`puzzle_match_preparation.py`](../../src/puzzle_solving/image_matching/puzzle_match_preparation.py) | `PuzzleMatchPreparation`: load the images, build the match contexts, score single positions | 171 |
| [`puzzle_legacy_matching.py`](../../src/puzzle_solving/image_matching/puzzle_legacy_matching.py) | `PuzzleLegacyMatching`: the fallback search | 207 |
| [`puzzle_candidate_refinement.py`](../../src/puzzle_solving/image_matching/puzzle_candidate_refinement.py) | `PuzzleCandidateRefinement`: refine a candidate, map it to the original resolution | 187 |
| [`puzzle_match_contexts.py`](../../src/puzzle_solving/image_matching/puzzle_match_contexts.py) | `_BackgroundContext`, `_TemplateContext` | 40 |

The OpenCV calls, flags and NumPy types did not change: no line inside a definition changed (F244). The new modules sit under `image_matching/`, so the existing Ruff exemption for deliberate `int(...)` around NumPy values (Structure Q20) covers them.

## How to check

```powershell
git log --oneline forge..structure/r8-split-puzzle-solver
git diff --stat forge structure/r8-split-puzzle-solver -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
```

Expected: the commits in [Rollback](#rollback) plus the docs commit, an empty diff, `254 files already formatted`, `All checks passed!` and `Success: no issues found in 251 source files`. The verification folder is `structure-r8puzzle-a947d181` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification`. To repeat the diagnostics, run the R3 script ([R3 F187](2026-11-26-structure-r3-puzzle-solving.md#f187--verified--saved-puzzle-diagnostics-keep-their-names-and-bytes)) on each snapshot with an empty output folder and compare the outputs.

## F244 · VERIFIED · The split moved code word for word and is the same code at run time

**Evidence.** `fab5f34` moves the two records (`moved definitions: 2 | text changed: []`; at run time `functions and methods compared: 8 | with any difference: []`, and the solver module still provides both as the same objects). `9ae2c63` moves the methods: `original methods: 15 | methods after split: 15 | methods whose text changed: []`. The run-time probe (bytecode, sorted constants, names, nested code, globals and evaluated annotations), `forge` against the split:

```text
MRO after:  ['PuzzleSolver', 'PuzzleMatchPreparation', 'PuzzleLegacyMatching', 'PuzzleCandidateRefinement', 'object']
DIFFERS _prepare_background_context globals ... _BackgroundContext now from puzzle_match_contexts
DIFFERS _prepare_template_context globals ... _TemplateContext now from puzzle_match_contexts
methods with any difference: 2
```

The new modules keep the original's `from __future__ import annotations` (Structure Q33). The import filler dropped the `np` alias of `import numpy as np` on its first run; Ruff and mypy reported the undefined name, the filler was fixed and the step was redone from the committed state. `puzzle_match_contexts.py`, `puzzle_match_preparation.py` and `puzzle_candidate_refinement.py` are on the strict list; `puzzle_legacy_matching.py` is not, for the same reason as `puzzle_solver.py` since R3: `puzzle_legacy_matching.py:91: error: Returning Any from function declared to return "ndarray[...]"`, an OpenCV result.

## F245 · VERIFIED · The puzzle diagnostics are byte-identical

**Claim.** The golden master replaces the puzzle step with a fixture, so it cannot show this split. The R3 diagnostics script runs `PuzzleSolver.discern_xy()` on three seeded synthetic puzzles and the slider artifact writers, and prints each match result and the SHA-256 of every file written.

**Evidence.** On `forge` and on the split (`9ae2c63`), and again on the final code: `puzzle diagnostics identical: 15 files`, with the same match results, for example `seed 1: x=83 y=58 score=0.7323013863890342 scale=0.95 size=(66, 57)`.

## F246 · VERIFIED · Tests and golden master

`suite.ps1` in `structure-r8puzzle-a947d181`: the focused selection (every test file that imports puzzle code, plus the import and confirmation tests) `101 passed` on `forge` and on the final code. Full suite: `51 failed, 1401 passed`, `same failing tests as forge: True | same messages: True` (the earlier R8 decisions, Structure Q32). Golden master: `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, `RAW PASS` for all 7 cases; logs equal in all 7 cases with no allowed change needed. `check_guide_links.ps1`: 145 code links, 0 off their line.

## Rollback

Revert the guide-link, docstring and strict-list commits, then `9ae2c63` (the mixins) and `fab5f34` (the records).

## Open items

- **Owner review.**
- **Next R8 iterations:** `interaction_diagnostics.py` and `transaction_processor.py`.
