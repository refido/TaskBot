"""Refine a candidate position around its first estimate: `PuzzleCandidateRefinement`.

Searches near each candidate, and maps the result back to the original image resolution. A
mixin of `PuzzleSolver` (`puzzle_solver.py`), split out of it in Phase R8 with no code change.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

from src.puzzle_solving.image_matching.puzzle.matching import match_maps_fused
from src.puzzle_solving.image_matching.puzzle.preprocessing import (
    build_match_mask,
    preprocess_for_matching,
)
from src.puzzle_solving.image_matching.puzzle.refinement import (
    chamfer_refine,
    ecc_refine,
    local_ncc_refine,
    subpixel_refine,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from contextlib import contextmanager

    from src.puzzle_solving.image_matching.puzzle.types import (
        GrayImage,
        MaskImage,
        Point,
    )


class PuzzleCandidateRefinement:
    """Solver methods that refine candidates; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.

        @contextmanager
        def _timed(self, stage: str) -> Iterator[None]: ...

        @staticmethod
        def _normalize_map(res_map: np.ndarray) -> np.ndarray: ...

        @staticmethod
        def _point_template_score(
            bg_gray: GrayImage,
            tpl_gray: GrayImage,
            loc: Point,
            mask: MaskImage | None = None,
            match_mask: MaskImage | None = None,
        ) -> float: ...

    def _refine_candidate_loc(
        self,
        bg_gray: GrayImage,
        tpl_gray: GrayImage,
        coarse_xy: Point,
        score_map: np.ndarray,
        raw_mask: MaskImage | None = None,
        search_radius: int = 4,
        score_offset: Point = (0, 0),
    ) -> tuple[Point, float, float]:
        local_x = int(
            np.clip(
                coarse_xy[0] - score_offset[0],
                0,
                max(0, score_map.shape[1] - 1),
            )
        )
        local_y = int(
            np.clip(
                coarse_xy[1] - score_offset[1],
                0,
                max(0, score_map.shape[0] - 1),
            )
        )
        loc_sub = subpixel_refine(score_map, (local_x, local_y))

        coarse_from_sub = (
            int(round(loc_sub[0] + score_offset[0])),
            int(round(loc_sub[1] + score_offset[1])),
        )
        chamfer_xy, _ = chamfer_refine(
            bg_gray,
            tpl_gray,
            coarse_from_sub,
            search_radius=search_radius,
            mask=raw_mask,
        )

        ecc_xy, ecc_score = ecc_refine(
            bg_gray,
            tpl_gray,
            chamfer_xy,
            mask=raw_mask,
        )
        ecc_xy_int = (int(round(ecc_xy[0])), int(round(ecc_xy[1])))

        ncc_xy, ncc_score = local_ncc_refine(
            bg_gray,
            tpl_gray,
            ecc_xy_int,
            radius=2,
            mask=raw_mask,
        )

        if ncc_score > 0:
            final_xy = ncc_xy
        else:
            final_xy = ecc_xy_int

        return final_xy, float(max(0.0, ecc_score)), float(max(0.0, ncc_score))

    def _refine_original_resolution(
        self,
        bg_gray: GrayImage,
        tpl_gray: GrayImage,
        raw_mask: MaskImage | None,
        coarse_xy: Point,
        base_score: float,
        tpl_match: GrayImage | None = None,
    ) -> tuple[Point, float]:
        th, tw = tpl_gray.shape[:2]
        radius = 6

        x0 = max(0, coarse_xy[0] - radius)
        y0 = max(0, coarse_xy[1] - radius)
        x1 = min(bg_gray.shape[1], coarse_xy[0] + tw + radius)
        y1 = min(bg_gray.shape[0], coarse_xy[1] + th + radius)

        if y1 - y0 < th or x1 - x0 < tw:
            return coarse_xy, float(base_score)

        roi = bg_gray[y0:y1, x0:x1]
        with self._timed("refine_original.preprocess"):
            roi_match = preprocess_for_matching(roi)
            if tpl_match is None:
                tpl_match = preprocess_for_matching(tpl_gray)

        with self._timed("refine_original.match_map"):
            local_map = match_maps_fused(roi_match, tpl_match, raw_mask)
            _min_val, max_val, _min_loc, local_best = cv2.minMaxLoc(local_map)
        loc_sub = subpixel_refine(local_map, (int(local_best[0]), int(local_best[1])))
        coarse_local_xy = (int(round(x0 + loc_sub[0])), int(round(y0 + loc_sub[1])))

        with self._timed("refine_original.local_refine"):
            refined_xy, ecc_score, ncc_score = self._refine_candidate_loc(
                bg_gray,
                tpl_gray,
                coarse_local_xy,
                self._normalize_map(local_map),
                raw_mask=raw_mask,
                search_radius=4,
                score_offset=(x0, y0),
            )

        with self._timed("refine_original.validate_scores"):
            match_mask = build_match_mask(raw_mask, erode_iterations=1)
            coarse_score = self._point_template_score(
                bg_gray, tpl_gray, coarse_xy, raw_mask, match_mask=match_mask
            )
            refined_template_score = self._point_template_score(
                bg_gray, tpl_gray, refined_xy, raw_mask, match_mask=match_mask
            )
        if (
            refined_template_score < coarse_score + 0.01
            and abs(refined_xy[0] - coarse_xy[0]) > max(4, tw // 8)
        ) or refined_template_score < coarse_score:
            refined_xy = coarse_xy
            refined_template_score = coarse_score

        final_score = float(
            np.clip(
                0.60 * base_score
                + 0.20 * max(float(max_val), max(0.0, refined_template_score))
                + 0.08 * ecc_score
                + 0.07 * ncc_score,
                0.0,
                1.0,
            )
        )
        return refined_xy, final_score
