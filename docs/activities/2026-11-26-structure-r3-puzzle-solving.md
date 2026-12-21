# Structure Phase R3 · Make the puzzle service one folder

- **What is true now.** The puzzle code lives in one folder, `src/puzzle_solving/`: the puzzle service, the image matching and the slider movement. Every old import path still works ([F182](#f182--verified--old-paths-return-the-moved-modules-and-no-module-loads-twice)). Branch `structure/r3-puzzle-solving`, stacked on the R2 branch (`e50ec02`), because R2 is not yet approved. Waits for owner review.
- **Behavior.** Unchanged. The puzzle diagnostics are identical by name and bytes ([F187](#f187--verified--saved-puzzle-diagnostics-keep-their-names-and-bytes)). The golden master passes, and the logs differ only where they differ between two runs of the same revision ([F188](#f188--verified--the-golden-master-passes-and-the-logs-are-unchanged)). All 1,452 tests pass, and no test changed ([F186](#f186--verified--all-1452-existing-tests-pass-and-no-test-changed)).
- **Owner answers applied.** Structure Q20: the Ruff exemption follows the code to two exact new paths ([F184](#f184--verified--the-ruff-exemption-covers-the-same-32-findings-at-the-new-paths)). Structure Q19: no contract test; the identity check is recorded here.
- **Found on the way.** The slider movement works on the browser page, which the plan’s description of the folder does not say ([F189](#f189--verified--the-slider-movement-works-on-the-browser-page)).

| Today | Old path (still works until R10) |
| --- | --- |
| [`src/puzzle_solving/puzzle_solving_service.py`](../../src/puzzle_solving/puzzle_solving_service.py) | `src/application/services/puzzle_service.py` |
| [`src/puzzle_solving/image_matching/`](../../src/puzzle_solving/image_matching/) (`puzzle_solver.py`, `overlay.py`, `puzzle/`) | `src/vision/` |
| [`src/puzzle_solving/slider_movement/`](../../src/puzzle_solving/slider_movement/) | `src/pipelines/slider/` |

`src/pipelines/solve_slider.py`, the older compatibility module, stays where it is and now imports from `src.puzzle_solving.slider_movement`.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline structure/r2-shared-helpers..structure/r3-puzzle-solving
git log --follow --oneline -- src/puzzle_solving/slider_movement/solver.py | Select-Object -Last 1
git diff --stat e50ec02 -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the seven R3 commits, `cc62f28 Add type definitions and visualization for puzzle matching` (history followed through the move), an empty diff, `179 files already formatted`, `All checks passed!`, `Success: no issues found in 176 source files` and `Summary: 0 issues in 0 files`.

The verification folders `structure-r3move-a13b05c3` and `structure-r3final-0568e7b7` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` hold the golden master, the test logs and the puzzle diagnostics of both sides. To repeat the diagnostics comparison, run the script in [F187](#f187--verified--saved-puzzle-diagnostics-keep-their-names-and-bytes) once per snapshot, with an empty output folder each time, and compare the two outputs.

## F181 · VERIFIED · The move changed only import lines

**Claim.** Commit `087a82b` moved 21 files with `git mv`. Inside them, only import lines changed: each import of a moved module now names its new path. Without that, the new packages would import the old ones, whose stand-ins import the new ones again, which is a circular import on partially loaded modules.

**Evidence.**

- `git diff --find-copies-harder -M --name-status` against the parent pairs 20 moved files with their originals, at 59–100% similarity. The 21st, `image_matching/__init__.py`, was a 3-line file. `src/puzzle_solving/__init__.py` is new.
- Filtering that diff for changed lines that are not part of an import statement printed nothing. Ruff’s safe import-sort fix (I001, 8 blocks) only reordered the moved files’ own imports.
- An `ast` scan of every module under `src/puzzle_solving/` found no top-level code besides imports, definitions, constants and `TYPE_CHECKING` blocks, and no import of a service other than `src.shared`. The new import order therefore cannot change what runs at import time.
- `git log --follow` reaches the original history, for example `cc62f28` for `slider_movement/solver.py`.

## F182 · VERIFIED · Old paths return the moved modules, and no module loads twice

**Claim.** The 18 old leaf modules are stand-ins that return the moved module itself, as in R2 ([R2 F173](2026-11-26-structure-r2-shared-helpers.md#f173--verified--every-old-path-returns-the-moved-module-itself)). The three old package files (`src/vision/__init__.py`, `src/vision/puzzle/__init__.py`, `src/pipelines/slider/__init__.py`) keep their name re-exports and are not stand-ins. A stand-in package would make Python look for submodules in the new folder and load them a second time under the old name.

**Evidence.** A fresh-process check imported every old and new path and printed `old path is new module: 18 of 18 | package re-exports identical`. It asserted that each old package exports the same names, as the same objects, as its new package, and that `src.pipelines.solve_slider.SliderSolver` and `src.application.services.PuzzleService` are the moved objects. A second check imported every submodule of the old and new packages, plus `main`, and grouped the loaded modules by file: `files loaded: 27 | files with more than one module object: 0`.

`tests/unit/test_slider_solver.py:4` imports `src.pipelines.slider.solver as slider_solver_module`. Through the stand-in, that is the moved module, so the test’s replacements reach the code. The test passes (F186).

## F183 · VERIFIED · The remaining importers use the new paths

**Claim.** Commit `21b5e5b` changed the imports in the customer loop (`src/orchestration/transaction_processor.py`), `src/application/services/__init__.py`, `src/pipelines/solve_slider.py` and the three old package files. Tests keep the old paths (Structure Q3).

**Evidence.** Before the change, `git grep` found old-path imports outside `tests/` and `src/puzzle_solving/` only in those six files and the stand-ins. The diff is 30 insertions and 22 deletions, all import lines except one docstring line in `solve_slider.py`.

The customer loop imported `solve_slider_with_puzzle` from the older `src.pipelines.solve_slider`. It now imports it from the package `src.puzzle_solving.slider_movement`, which exports the same function object (F182). The loop passes it to `PuzzleService` (`slider_solver = solve_slider_with_puzzle` in `_get_puzzle_service`).

## F184 · VERIFIED · The Ruff exemption covers the same 32 findings at the new paths

**Claim.** The owner answered Structure Q20: replace the two `RUF046` entries with `"src/puzzle_solving/image_matching/**"` and `"src/puzzle_solving/slider_movement/**"`. To keep every commit passing, commit `5279c66` added the new entries before the move, and commit `9ab2392` removed the old ones after it.

**Evidence.** Without the exemption, `ruff check --config 'lint.per-file-ignores = {}' --statistics` reported `32 RUF046 unnecessary-cast-to-int` for `src/vision src/pipelines` before the move, and `Found 32 errors.` for `src/puzzle_solving` after it. With the final configuration, `ruff check .` prints `All checks passed!`.

## F185 · VERIFIED · Thirty-five of forty R3 modules joined the mypy strict list

**Claim.** Commit `5f027bb` adds `src.puzzle_solving`, 16 moved modules and the 18 stand-ins. The list now has 51 modules.

**Evidence.** With all 40 listed, `mypy .` printed 6 errors in 5 moved modules:

```text
src/puzzle_solving/puzzle_solving_service.py:33: error: Function is missing a type annotation for one or more parameters  [no-untyped-def]
src/puzzle_solving/image_matching/puzzle/preprocessing.py:24: error: Returning Any from function declared to return "ndarray[tuple[Any, ...], dtype[Any]]"  [no-any-return]
src/puzzle_solving/image_matching/puzzle/matching.py:215: error: Returning Any from function declared to return "ndarray[tuple[Any, ...], dtype[Any]]"  [no-any-return]
src/puzzle_solving/image_matching/puzzle/features.py:29: error: Returning Any from function declared to return "ndarray[tuple[Any, ...], dtype[Any]]"  [no-any-return]
src/puzzle_solving/image_matching/puzzle/features.py:83: error: Returning Any from function declared to return "ndarray[tuple[Any, ...], dtype[Any]]"  [no-any-return]
src/puzzle_solving/image_matching/puzzle_solver.py:303: error: Returning Any from function declared to return "ndarray[tuple[Any, ...], dtype[Any]]"  [no-any-return]
```

Fixing them needs annotations or casts around OpenCV and NumPy results, which is modernization, not a move. Those five stay off the list. With the other 35, `mypy .` printed `Success: no issues found in 176 source files`.

**Docstrings.** Commit `afe594b` gives each of the 21 moved modules a docstring saying what it is for and who calls it. The callers were taken from `git grep`. Three were corrected against the code before the commit, for example that `PuzzleService` receives the slider solver from the customer loop and does not import it.

**Also fixed.** Checking R3 surfaced a mypy configuration warning from R2. The fix is on the R2 branch ([R2 F180](2026-11-26-structure-r2-shared-helpers.md#f180--verified--warn_redundant_casts-was-also-added-inside-the-strict-list)) and was merged into this branch (`f378a28`).

## F186 · VERIFIED · All 1,452 existing tests pass, and no test changed

**Evidence.** `suite.ps1` in `structure-r3final-0568e7b7`, on the `current` snapshot (`5f027bb`), under the same isolation as in R1 and R2:

```text
Stage current. Command: uv run --locked pytest tests/unit/test_slider_solver.py tests/unit/test_success_detector.py tests/unit/test_artifact_metadata.py tests/contract/test_import_initialization.py tests/contract/test_transaction_processor.py tests/integration/test_transaction_confirmation.py
============================ 101 passed in 18.04s =============================
Stage current. Command: uv run --locked pytest
============================ 1452 passed in 53.74s ============================
```

The focused tests are every test file that imports puzzle code, plus the fresh-process import test. `git diff --stat e50ec02 -- tests uv.lock` prints nothing.

## F187 · VERIFIED · Saved puzzle diagnostics keep their names and bytes

**Claim.** R3’s “done when” requires the saved puzzle diagnostics to keep the same names and bytes. The golden master cannot show this, because its harness replaces the puzzle step with a fixture. No test runs the image matching on images, and no test image is tracked (`git ls-files` finds no `.png` or `.jpg`).

**Evidence.** A script (below) builds three seeded synthetic puzzles. For each, it runs `PuzzleSolver.discern_xy()`, which writes the match visualization `result.png`, then the slider writers `DiagramCreator` (`movement_diagram.jpg`) and `MetadataWriter` (`meta.json`). It imports through the pre-R3 paths, so the same script runs on both snapshots. Run twice on the starting code, its output was identical. Run on `reference` (`e50ec02`) and `current` (`5f027bb`) of `structure-r3final-0568e7b7`, `diff` of the two outputs printed nothing. Both list the same three match results and the same 15 files with the same SHA-256, for example:

```text
seed 1: x=83 y=58 score=0.7323013863890342 scale=0.95 size=(66, 57)
seed1/meta.json 13022658cd7185cae224282cc89406bbe5ce7e801c80698e56e348959a53a4f5
seed1/movement_diagram.jpg af2dc080db044bba5e8879860695a0a81147c104c7b707100b1729687dd10f01
seed1/result.png 7ecb62f03162b7bd342083817fa99dfe2434e1e874562fd30b21f8347c6a60f8
```

The synthetic matches do not land on the drawn notch. The check measures that the code behaves the same on both sides, not how well it solves.

<details>
<summary>Puzzle diagnostics script, as run (`uv run --locked python -I &lt;script&gt; &lt;snapshot&gt; &lt;empty folder&gt;`)</summary>

```python
"""Run the puzzle image matching and the slider artifact writers on seeded synthetic images.

Usage: python -I puzzle_diagnostics.py <source snapshot> <empty output folder>
Imports through the pre-R3 module paths, so the same script runs on both sides of the move.
Prints each match result and the SHA-256 of every file written. Timing values are not
printed, because they vary between runs.
"""

import hashlib
import sys
from pathlib import Path

source, output = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(source))
assert output.is_dir() and not any(output.iterdir()), "output folder must exist and be empty"

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from src.pipelines.slider.artifacts import DiagramCreator, MetadataWriter  # noqa: E402
from src.pipelines.slider.types import CoordinateMapping  # noqa: E402
from src.vision.puzzle_solver import PuzzleSolver  # noqa: E402

for seed, notch_x in ((1, 180), (2, 95), (3, 240)):
    case = output / f"seed{seed}"
    case.mkdir()
    rng = np.random.default_rng(seed)
    background = cv2.GaussianBlur(rng.integers(0, 256, (160, 320, 3), dtype=np.uint8), (5, 5), 0)
    piece = background[50:100, notch_x : notch_x + 50].copy()
    background[50:100, notch_x : notch_x + 50] = (background[50:100, notch_x : notch_x + 50] * 0.45).astype(np.uint8)
    gap = np.full((160, 70, 3), 255, dtype=np.uint8)
    gap[50:100, 10:60] = piece
    cv2.imwrite(str(case / "bg.png"), background)
    cv2.imwrite(str(case / "gap.png"), gap)
    solver = PuzzleSolver(str(case / "gap.png"), str(case / "bg.png"), str(case / "result.png"))
    x, y, score, scale, size = solver.discern_xy()
    print(f"seed {seed}: x={x!r} y={y!r} score={score!r} scale={scale!r} size={size!r}")
    mapping = CoordinateMapping(
        slot_left_x_img=float(x), puzzle_tile_width=size[0], target_x_screen=float(x) + 100.0,
        target_y_screen=60.0, current_x=40.0, current_y=60.0, distance_px=float(x) + 60.0,
        clamped_target_x=float(x) + 100.0, rail_limits=(20.0, 400.0),
    )
    if (case / "result.png").exists():
        DiagramCreator().create_diagram(case / "result.png", mapping, 30.0, 40.0, 320, case)
    MetadataWriter().write_metadata(case, (x, y, score, scale, size), mapping, (320, 160),
                                    run_id="20261126_120000_ab01", operator_id="operator_01", nik="357305xxxx000001")

for path in sorted(p for p in output.rglob("*") if p.is_file()):
    print(path.relative_to(output).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest())
```

</details>

The customer number in the script is a masked dummy value.

## F188 · VERIFIED · The golden master passes, and the logs are unchanged

**Evidence.** The pair harness of R1 and R2:

| Folder | `reference` | `current` | Result |
| --- | --- | --- | --- |
| `structure-r3move-a13b05c3` | `e50ec02` | `087a82b` (move) | `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, 5 minutes, `RAW PASS` for all 7 cases |
| `structure-r3final-0568e7b7` | `e50ec02` | `5f027bb` (final) | `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, 5 minutes |

The final run also printed `All receipt columns matched: [('clean', 1), ('permanent', 1), ('jsonl', 1), ('db_once', 1), ('db_always', 0), ('updates', 5), ('common', 8)]`, the unchanged quota recovery line and `RAW PASS` for all 7 cases.

**Logs** (the R2 method, [R2 F179](2026-11-26-structure-r2-shared-helpers.md#f179--verified--logs-change-only-where-structure-q4-allows)):

- `application.log` is identical after removing the leading timestamp, in all 7 cases.
- In the JSON logs, the fields that differ are the same as between two runs of the same revision, key by key and count by count (`same varying keys and counts as the baseline: True`, 371 records). All 12 tracebacks are equal once per-run paths are masked.
- No module name changed. The golden master replaces the puzzle step with a fixture, so the moved modules write no log record there. Their own log calls (for example `log_print` in the slider) record the new module name when the real puzzle runs. Structure Q4 accepts that change.

## F189 · VERIFIED · The slider movement works on the browser page

**Claim.** The plan describes `puzzle_solving` as “images in, slider movement out” and says “it receives images, it does not read the page”. The image matching does work on images only. The slider movement, however, finds the slider elements and drags the knob on the Playwright page itself:

- `src/puzzle_solving/slider_movement/elements.py`: `bg_el = page.locator(self.config.bg_selector).first` in `ElementResolver.resolve(self, page: Page)`.
- `src/puzzle_solving/slider_movement/execution.py`: `DragExecutor` performs the drag on the page.
- `src/puzzle_solving/slider_movement/success.py`: `SuccessDetector` reads the page to see that the puzzle stage completed.

**Why this is allowed today.** These modules import Playwright directly, not `web_automation`, so the allowed-imports table holds. The R1 import review found no forbidden import from `puzzle_solving`.

**What it means.** Moving the page parts to `web_automation/puzzle_capture` would change how the workflow calls the slider. That is a design change, not a move, so it is left for an owner decision (open items).

## Rollback

Revert in reverse order: `5f027bb` (strict list), `afe594b` (docstrings), `9ab2392` (old exemption entries), `21b5e5b` (imports), `087a82b` (move), `5279c66` (new exemption entries). `f378a28` is the merge of the R2 fix and belongs to R2.

## Open items

- **Approved.** The owner approved R3 on 2026-11-26 (Structure Q22), and it was merged into `forge` (`a556074`).
- **Slider movement on the page (F189).** Decide whether the page parts of the slider move to `web_automation` in Phase R6, or whether the plan’s description of `puzzle_solving` should change.
- **Five modules off the strict list (F185)** until a modernization task adds the annotations.
- **Missing contract tests** for R2 and R3 old paths: the first item of the later test plan (Structure Q19).

Python 3.14.2, OpenCV and NumPy from `uv.lock`, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
