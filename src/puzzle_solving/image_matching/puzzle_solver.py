"""`PuzzleSolver`: locate the gap for the puzzle piece and write the match visualization.

Used by the customer loop and by `slider_movement/solver.py`. Preparing the images, the
fallback search and candidate refinement are mixins in `puzzle_match_preparation.py`,
`puzzle_legacy_matching.py` and `puzzle_candidate_refinement.py`; the match-context records
are in `puzzle_match_contexts.py` (split in Phase R8).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter

import cv2
import numpy as np

from src.puzzle_solving.image_matching.puzzle.matching import (
    compute_fused_and_chamfer_maps,
    compute_orb_match,
    extract_top_peak_candidates,
    filter_candidates_by_complexity,
    is_uniform_region,
    match_maps_fused,
    non_max_suppress_candidates,
    rescore_candidate,
)
from src.puzzle_solving.image_matching.puzzle.preprocessing import (
    center_from_mask,
    compute_processing_scale,
    crop_by_mask,
    ensure_output_dir,
    preprocess_for_matching,
    resize_gray,
    resize_mask,
    scale_template_and_mask,
    scale_y_roi,
    to_gray,
)
from src.puzzle_solving.image_matching.puzzle.types import (
    Candidate,
    GrayImage,
    ImageArray,
    MaskImage,
    Point,
    PointF,
    YRoi,
)
from src.puzzle_solving.image_matching.puzzle.visualization import (
    draw_match_visualization,
)
from src.puzzle_solving.image_matching.puzzle_candidate_refinement import (
    PuzzleCandidateRefinement,
)
from src.puzzle_solving.image_matching.puzzle_legacy_matching import (
    PuzzleLegacyMatching,
)
from src.puzzle_solving.image_matching.puzzle_match_contexts import (
    _BackgroundContext,
    _TemplateContext,
)
from src.puzzle_solving.image_matching.puzzle_match_preparation import (
    PuzzleMatchPreparation,
)


class PuzzleSolver(
    PuzzleMatchPreparation, PuzzleLegacyMatching, PuzzleCandidateRefinement
):
    """
    Puzzle gap locator for slider CAPTCHA.

    External API preserved:
    - __init__(gap_image_path, bg_image_path, output_image_path)
    - discern_xy(y_roi=None, scales=(...)) -> (x, y, score, scale, (tw, th))
    - find_position_of_slide(tpl_gray, bg_gray, raw_mask=None, y_roi=None) -> ((x, y), score)
    """

    _WHITE_BRIGHTNESS_THRESHOLD: int = 240
    _WHITE_PERCENT_THRESHOLD: float = 70.0

    _MAX_K_CANDIDATES: int = 14
    _TOP_REFINED_CANDIDATES: int = 3
    _CANDIDATE_NMS_IOU: float = 0.35
    _MAX_PROCESSING_SIDE: int = 420
    _UNIFORM_EDGE_DENSITY_THRESHOLD: float = 0.02
    _UNIFORM_STD_THRESHOLD: float = 15.0

    _LEGACY_FALLBACK_SCORE_THRESHOLD: float = 0.62
    _LEGACY_FALLBACK_MARGIN_THRESHOLD: float = 0.05

    def __init__(
        self,
        gap_image_path: str,
        bg_image_path: str,
        output_image_path: str | None,
        *,
        gap_image: ImageArray | None = None,
        bg_image: ImageArray | None = None,
        enable_timing: bool = True,
    ) -> None:
        self.gap_image_path = gap_image_path
        self.bg_image_path = bg_image_path
        self.output_image_path = output_image_path
        self.gap_image = gap_image
        self.bg_image = bg_image
        self.enable_timing = enable_timing
        self.timing_metrics: dict[str, float] = {}

        self.tpl_center_local: PointF | None = None

    @contextmanager
    def _timed(self, stage: str) -> Iterator[None]:
        if not self.enable_timing:
            yield
            return

        started = perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (perf_counter() - started) * 1000.0
            self.timing_metrics[stage] = (
                self.timing_metrics.get(stage, 0.0) + elapsed_ms
            )

    def find_position_of_slide(
        self,
        tpl_gray: GrayImage,
        bg_gray: GrayImage,
        raw_mask: MaskImage | None = None,
        y_roi: YRoi = None,
    ) -> tuple[Point, float]:
        """
        Find position using coarse candidate generation plus multi-cue rescoring.

        The detector first builds a candidate pool from fast matchers and ORB,
        then reranks those locations with stronger masked/template/edge signals,
        then refines the top candidates with subpixel, chamfer, ECC, and NCC.
        """
        bg_context = self._prepare_background_context(bg_gray)
        tpl_context = self._prepare_template_context(tpl_gray, raw_mask)
        return self._find_position_prepared(bg_context, tpl_context, y_roi)

    def _find_position_prepared(
        self,
        bg_context: _BackgroundContext,
        tpl_context: _TemplateContext,
        y_roi: YRoi = None,
    ) -> tuple[Point, float]:
        tpl_match = tpl_context.match
        raw_mask = tpl_context.mask
        low_texture_mode = tpl_context.low_texture_mode

        if y_roi is not None:
            y0, y1 = y_roi
            bg_match_search = bg_context.match[y0:y1, :]
            bg_edges_search = bg_context.edges[y0:y1, :]
        else:
            y0 = 0
            bg_match_search = bg_context.match
            bg_edges_search = bg_context.edges

        with self._timed("match.template_map"):
            template_map = match_maps_fused(bg_match_search, tpl_match, raw_mask)
        with self._timed("match.gradient_chamfer_maps"):
            fused_map, chamfer_sim, bg_gray_for_rank = compute_fused_and_chamfer_maps(
                bg_grad=bg_context.grad,
                tpl_grad=tpl_context.grad,
                edge_mask=tpl_context.edge_mask,
                dt_full=bg_context.distance_transform,
                tpl_edges_f=tpl_context.edges_f,
                bg_gray=bg_context.match,
                y_roi=y_roi,
            )

        if low_texture_mode:
            w_tpl, w_grad, w_chamfer = 0.45, 0.20, 0.35
        else:
            w_tpl, w_grad, w_chamfer = 0.34, 0.33, 0.33

        combined_map = self._normalize_map(
            w_tpl * template_map + w_grad * fused_map + w_chamfer * chamfer_sim
        )

        th, tw = tpl_match.shape[:2]
        candidate_pool: list[Candidate] = []
        suppression_radius = max(6, min(tw, th) // 5)

        with self._timed("candidate.extract"):
            for res_map, top_k in (
                (template_map, 6),
                (fused_map, 5),
                (chamfer_sim, 5),
                (combined_map, 8),
            ):
                candidate_pool.extend(
                    extract_top_peak_candidates(
                        res_map,
                        top_k=top_k,
                        suppression_radius=suppression_radius,
                    )
                )

            candidate_pool.extend(
                filter_candidates_by_complexity(
                    combined_map,
                    bg_gray_for_rank,
                    (th, tw),
                    top_k=6,
                    use_complexity=not low_texture_mode,
                )
            )

        with self._timed("match.orb"):
            orb_match = compute_orb_match(bg_match_search, tpl_match, raw_mask)
        if orb_match is not None:
            candidate_pool.append(
                Candidate(
                    loc=orb_match.loc,
                    match_score=orb_match.score,
                    combined_score=orb_match.score,
                )
            )

        candidate_pool = non_max_suppress_candidates(
            candidate_pool,
            (th, tw),
            iou_threshold=self._CANDIDATE_NMS_IOU,
            limit=self._MAX_K_CANDIDATES,
        )

        rescored: list[Candidate] = []
        with self._timed("candidate.rescore_initial"):
            for candidate in candidate_pool:
                rescored_candidate = rescore_candidate(
                    bg_gray=bg_match_search,
                    tpl_gray=tpl_match,
                    tpl_mask=raw_mask,
                    template_map=template_map,
                    gradient_map=fused_map,
                    chamfer_map=chamfer_sim,
                    bg_edges=bg_edges_search,
                    tpl_edges=tpl_context.edges,
                    bg_gray_for_rank=bg_gray_for_rank,
                    initial_loc=candidate.loc,
                    orb_match=orb_match,
                    distinctiveness=tpl_context.distinctiveness,
                    search_radius=4,
                )

                if not low_texture_mode and is_uniform_region(
                    bg_gray_for_rank,
                    rescored_candidate.loc,
                    (th, tw),
                    threshold=self._UNIFORM_EDGE_DENSITY_THRESHOLD,
                    uniform_std_threshold=self._UNIFORM_STD_THRESHOLD,
                ):
                    continue

                rescored.append(rescored_candidate)

        if not rescored:
            _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(combined_map)
            best_loc = (int(max_loc[0]), int(max_loc[1]))
            final_loc = (best_loc[0], best_loc[1] + y0)
            return final_loc, float(max_val)

        rescored = non_max_suppress_candidates(
            rescored,
            (th, tw),
            iou_threshold=self._CANDIDATE_NMS_IOU,
            limit=self._TOP_REFINED_CANDIDATES,
        )

        refined_candidates: list[Candidate] = []
        with self._timed("candidate.refine_top"):
            for candidate in rescored:
                refined_xy, ecc_score, ncc_score = self._refine_candidate_loc(
                    bg_match_search,
                    tpl_match,
                    candidate.loc,
                    combined_map,
                    raw_mask=raw_mask,
                    search_radius=4,
                )

                refined_candidate = rescore_candidate(
                    bg_gray=bg_match_search,
                    tpl_gray=tpl_match,
                    tpl_mask=raw_mask,
                    template_map=template_map,
                    gradient_map=fused_map,
                    chamfer_map=chamfer_sim,
                    bg_edges=bg_edges_search,
                    tpl_edges=tpl_context.edges,
                    bg_gray_for_rank=bg_gray_for_rank,
                    initial_loc=refined_xy,
                    orb_match=orb_match,
                    distinctiveness=tpl_context.distinctiveness,
                    search_radius=1,
                )
                refined_candidate.final_score = float(
                    np.clip(
                        0.78 * refined_candidate.confidence
                        + 0.12 * ecc_score
                        + 0.10 * ncc_score,
                        0.0,
                        1.0,
                    )
                )
                refined_candidate.confidence = float(refined_candidate.final_score)
                refined_candidates.append(refined_candidate)

        refined_candidates.sort(
            key=lambda candidate: float(candidate.final_score or 0.0), reverse=True
        )
        best = refined_candidates[0]
        runner_up_score = (
            float(refined_candidates[1].final_score or 0.0)
            if len(refined_candidates) > 1
            else 0.0
        )

        margin = max(0.0, float(best.final_score or 0.0) - runner_up_score)
        best_score = float(
            np.clip(
                0.90 * float(best.final_score or 0.0) + 0.10 * min(1.0, margin / 0.12),
                0.0,
                1.0,
            )
        )

        final_loc = best.loc
        if y_roi is not None:
            final_loc = (final_loc[0], final_loc[1] + y0)

        new_loc_search = (final_loc[0], final_loc[1] - y0)
        new_template_support = self._local_peak_score(template_map, new_loc_search, 1)
        new_selection_score = 0.65 * best_score + 0.35 * new_template_support

        should_check_legacy = (
            best_score < self._LEGACY_FALLBACK_SCORE_THRESHOLD
            or margin < self._LEGACY_FALLBACK_MARGIN_THRESHOLD
            or new_template_support < 0.35
        )
        if not should_check_legacy:
            return final_loc, float(np.clip(new_selection_score, 0.0, 1.0))

        with self._timed("match.legacy_fallback"):
            legacy_loc, legacy_score = self._legacy_find_position(
                tpl_context.gray,
                bg_context.gray,
                raw_mask=raw_mask,
                y_roi=y_roi,
            )

        legacy_loc_search = (legacy_loc[0], legacy_loc[1] - y0)
        legacy_template_support = self._local_peak_score(
            template_map, legacy_loc_search, 1
        )
        legacy_selection_score = 0.65 * legacy_score + 0.35 * legacy_template_support

        if legacy_selection_score > new_selection_score + 0.02 or (
            abs(legacy_loc[0] - final_loc[0]) > max(4, tw // 8)
            and legacy_template_support > new_template_support + 0.05
            and legacy_score >= best_score - 0.03
        ):
            return legacy_loc, float(np.clip(legacy_selection_score, 0.0, 1.0))

        return final_loc, float(np.clip(new_selection_score, 0.0, 1.0))

    def discern_xy(
        self,
        y_roi: YRoi = None,
        scales: tuple[float, ...] = (0.95, 1.0, 1.05),
    ) -> tuple[int, int, float, float, tuple[int, int]]:
        """Main solver with preprocessing, coarse localization, and final refinement."""
        self.timing_metrics.clear()
        total_started = perf_counter()
        gap_raw, bg_raw = self._load_image_inputs()

        with self._timed("preprocess.crop_and_gray"):
            gap_cropped, gap_mask = crop_by_mask(
                gap_raw, self._WHITE_BRIGHTNESS_THRESHOLD, self._WHITE_PERCENT_THRESHOLD
            )
            tpl_gray_raw = to_gray(gap_cropped)
            bg_gray_raw = to_gray(bg_raw)

            self.tpl_center_local = center_from_mask(gap_mask)

        with self._timed("preprocess.resize"):
            processing_scale = compute_processing_scale(
                bg_gray_raw.shape[:2], max_processing_side=self._MAX_PROCESSING_SIDE
            )
            bg_gray_proc = resize_gray(bg_gray_raw, processing_scale)
            tpl_gray_proc = resize_gray(tpl_gray_raw, processing_scale)
            gap_mask_proc = resize_mask(gap_mask, processing_scale)
            y_roi_proc = scale_y_roi(y_roi, processing_scale)

        bg_context = self._prepare_background_context(bg_gray_proc)

        best_loc_proc: Point | None = None
        best_score = -1.0
        best_scale: float | None = None

        for scale in scales:
            scale_key = f"{scale:.3f}".rstrip("0").rstrip(".")
            with self._timed(f"scale.{scale_key}.resize_template"):
                tpl_s_proc, mask_s_proc = scale_template_and_mask(
                    tpl_gray_proc, gap_mask_proc, scale
                )
            tpl_context = self._prepare_template_context(tpl_s_proc, mask_s_proc)
            with self._timed(f"scale.{scale_key}.locate"):
                loc_proc, score = self._find_position_prepared(
                    bg_context,
                    tpl_context,
                    y_roi=y_roi_proc,
                )

            if score > best_score:
                best_loc_proc = loc_proc
                best_score = score
                best_scale = scale

        if best_loc_proc is None or best_scale is None:
            raise RuntimeError("No valid puzzle match found")

        with self._timed("refine_original.scale_template"):
            best_tpl_orig, best_mask_orig = scale_template_and_mask(
                tpl_gray_raw, gap_mask, best_scale
            )
            best_tpl_orig_match = preprocess_for_matching(best_tpl_orig)

        coarse_xy_orig = (
            int(round(best_loc_proc[0] / processing_scale)),
            int(round(best_loc_proc[1] / processing_scale)),
        )

        refined_xy, refined_score = self._refine_original_resolution(
            bg_gray_raw,
            best_tpl_orig,
            best_mask_orig,
            coarse_xy_orig,
            best_score,
            tpl_match=best_tpl_orig_match,
        )

        th, tw = best_tpl_orig.shape[:2]
        tpl_center_for_vis = None
        if self.tpl_center_local is not None:
            tpl_center_for_vis = (
                float(self.tpl_center_local[0] * best_scale),
                float(self.tpl_center_local[1] * best_scale),
            )

        if self.output_image_path:
            with self._timed("debug.write_visualization"):
                vis = draw_match_visualization(
                    bg_gray_raw,
                    (float(refined_xy[0]), float(refined_xy[1])),
                    tw,
                    th,
                    refined_score,
                    tpl_center_local=tpl_center_for_vis,
                )
                ensure_output_dir(self.output_image_path)
                cv2.imwrite(self.output_image_path, vis)

        if self.enable_timing:
            self.timing_metrics["total"] = (perf_counter() - total_started) * 1000.0

        return (
            int(round(refined_xy[0])),
            int(round(refined_xy[1])),
            float(refined_score),
            float(best_scale),
            (int(tw), int(th)),
        )
