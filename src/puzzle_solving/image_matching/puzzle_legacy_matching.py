"""The earlier match search, kept as the fallback: `PuzzleLegacyMatching`.

`PuzzleSolver` uses it when the main search's best score or margin is too low. A mixin of
`PuzzleSolver` (`puzzle_solver.py`), split out of it in Phase R8 with no code change.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

from src.puzzle_solving.image_matching.puzzle.features import (
    adaptive_edge_mask,
    compute_template_distinctiveness,
    multi_scale_gradient,
)
from src.puzzle_solving.image_matching.puzzle.matching import (
    filter_candidates_by_complexity,
    is_uniform_region,
)
from src.puzzle_solving.image_matching.puzzle.preprocessing import normalize_minmax
from src.puzzle_solving.image_matching.puzzle.refinement import (
    chamfer_refine,
    local_ncc_refine,
    subpixel_refine,
)

if TYPE_CHECKING:
    from src.puzzle_solving.image_matching.puzzle.types import (
        Candidate,
        GrayImage,
        MaskImage,
        Point,
        YRoi,
    )


class PuzzleLegacyMatching:
    """Solver methods of the fallback search; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        _MAX_K_CANDIDATES: int
        _UNIFORM_EDGE_DENSITY_THRESHOLD: float
        _UNIFORM_STD_THRESHOLD: float

        @staticmethod
        def _normalize_map(res_map: np.ndarray) -> np.ndarray: ...

    @staticmethod
    def _legacy_match_maps_fused(
        bg_gray: GrayImage, tpl_gray: GrayImage, tpl_mask: MaskImage | None
    ) -> np.ndarray:
        mask = None
        if tpl_mask is not None:
            mask = tpl_mask.astype(np.uint8)
            if mask.max() <= 1:
                mask = (mask > 0).astype(np.uint8) * 255

        if mask is not None:
            res_corr = cv2.matchTemplate(
                bg_gray, tpl_gray, cv2.TM_CCORR_NORMED, mask=mask
            )
        else:
            res_corr = cv2.matchTemplate(bg_gray, tpl_gray, cv2.TM_CCORR_NORMED)

        res_coef = cv2.matchTemplate(bg_gray, tpl_gray, cv2.TM_CCOEFF_NORMED)
        res_sqdiff = cv2.matchTemplate(bg_gray, tpl_gray, cv2.TM_SQDIFF_NORMED)
        res_sqdiff = 1.0 - res_sqdiff

        res_corr = normalize_minmax(res_corr, 0, 1)
        res_coef = normalize_minmax(res_coef, 0, 1)
        res_sqdiff = normalize_minmax(res_sqdiff, 0, 1)

        max_corr = float(res_corr.max())
        max_coef = float(res_coef.max())
        max_sqdiff = float(res_sqdiff.max())

        total = max_corr + max_coef + max_sqdiff + 1e-7
        w_corr = max(0.3, max_corr / total)
        w_coef = max(0.3, max_coef / total)
        w_sqdiff = max(0.2, max_sqdiff / total)

        total_w = w_corr + w_coef + w_sqdiff
        w_corr /= total_w
        w_coef /= total_w
        w_sqdiff /= total_w

        return (w_corr * res_corr + w_coef * res_coef + w_sqdiff * res_sqdiff).astype(
            np.float32
        )

    def _legacy_find_position(
        self,
        tpl_gray: GrayImage,
        bg_gray: GrayImage,
        raw_mask: MaskImage | None = None,
        y_roi: YRoi = None,
    ) -> tuple[Point, float]:
        distinctiveness = compute_template_distinctiveness(tpl_gray)
        low_texture_mode = distinctiveness < 0.35

        tpl_grad = multi_scale_gradient(tpl_gray)
        bg_grad = multi_scale_gradient(bg_gray)

        edge_mask = adaptive_edge_mask(tpl_gray, raw_mask)
        bg_edges_full = adaptive_edge_mask(bg_gray, None)
        inv_full = (bg_edges_full == 0).astype(np.uint8) * 255
        dt_full = cv2.distanceTransform(inv_full, cv2.DIST_L2, 5).astype(np.float32)

        tpl_edges = adaptive_edge_mask(tpl_gray, None)
        tpl_edges_f = (tpl_edges > 0).astype(np.float32)

        if y_roi is not None:
            y0, y1 = y_roi
            fused_map = self._legacy_match_maps_fused(
                bg_grad[y0:y1, :], tpl_grad, edge_mask
            )
            res_dt = cv2.matchTemplate(dt_full[y0:y1, :], tpl_edges_f, cv2.TM_SQDIFF)
            res_dt = normalize_minmax(res_dt, 0, 1)
            chamfer_sim = 1.0 - res_dt
            bg_gray_for_rank = bg_gray[y0:y1, :]
        else:
            y0 = 0
            fused_map = self._legacy_match_maps_fused(bg_grad, tpl_grad, edge_mask)
            res_dt = cv2.matchTemplate(dt_full, tpl_edges_f, cv2.TM_SQDIFF)
            res_dt = normalize_minmax(res_dt, 0, 1)
            chamfer_sim = 1.0 - res_dt
            bg_gray_for_rank = bg_gray

        if low_texture_mode:
            w_grad, w_chamfer = 0.50, 0.50
        else:
            w_grad, w_chamfer = 0.65, 0.35

        combined_map = self._normalize_map(w_grad * fused_map + w_chamfer * chamfer_sim)

        th, tw = tpl_gray.shape[:2]
        candidates = filter_candidates_by_complexity(
            combined_map,
            bg_gray_for_rank,
            (th, tw),
            top_k=self._MAX_K_CANDIDATES,
            use_complexity=not low_texture_mode,
        )

        valid: list[Candidate] = []
        for candidate in candidates:
            if not low_texture_mode and is_uniform_region(
                bg_gray_for_rank,
                candidate.loc,
                (th, tw),
                threshold=self._UNIFORM_EDGE_DENSITY_THRESHOLD,
                uniform_std_threshold=self._UNIFORM_STD_THRESHOLD,
            ):
                continue

            y, x = int(candidate.loc[1]), int(candidate.loc[0])
            s_grad = float(fused_map[y, x])
            s_chamfer = float(chamfer_sim[y, x])
            candidate.final_score = (
                0.50 * s_grad + 0.50 * s_chamfer
                if low_texture_mode
                else 0.60 * s_grad + 0.40 * s_chamfer
            )
            valid.append(candidate)

        if not valid:
            _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(combined_map)
            best_loc = (int(max_loc[0]), int(max_loc[1]))
            best_score = float(max_val)
        else:
            valid.sort(key=lambda item: float(item.final_score or 0.0), reverse=True)
            best_loc = valid[0].loc
            best_score = float(valid[0].final_score or 0.0)

        loc_sub = subpixel_refine(combined_map, (int(best_loc[0]), int(best_loc[1])))

        if y_roi is not None:
            y0, _y1 = y_roi
            coarse_xy = (int(round(loc_sub[0])), int(round(loc_sub[1] + y0)))
        else:
            y0 = 0
            coarse_xy = (int(round(loc_sub[0])), int(round(loc_sub[1])))

        refined_loc, _ = chamfer_refine(
            bg_gray,
            tpl_gray,
            coarse_xy,
            search_radius=5,
            mask=None,
        )

        refined_loc_ncc, ncc_score = local_ncc_refine(
            bg_gray,
            tpl_gray,
            refined_loc,
            radius=3,
            mask=None,
        )
        final_loc = refined_loc_ncc if ncc_score > 0 else refined_loc
        final_score = float(
            np.clip(0.82 * best_score + 0.18 * max(0.0, ncc_score), 0.0, 1.0)
        )
        return final_loc, final_score
