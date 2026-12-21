"""Load the two puzzle images and prepare what the match search compares.

`PuzzleMatchPreparation` loads the background and the puzzle piece, builds their match
contexts (grey, gradient, edge and distance images) and scores single positions. A mixin of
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
from src.puzzle_solving.image_matching.puzzle.preprocessing import (
    build_match_mask,
    imread_any,
    normalize_minmax,
    preprocess_for_matching,
)
from src.puzzle_solving.image_matching.puzzle_match_contexts import (
    _BackgroundContext,
    _TemplateContext,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from contextlib import contextmanager

    from src.puzzle_solving.image_matching.puzzle.types import (
        GrayImage,
        ImageArray,
        MaskImage,
        Point,
    )


class PuzzleMatchPreparation:
    """Solver methods that prepare and score; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        bg_image: ImageArray | None
        bg_image_path: str
        gap_image: ImageArray | None
        gap_image_path: str

        @contextmanager
        def _timed(self, stage: str) -> Iterator[None]: ...

    def _load_image_inputs(self) -> tuple[ImageArray, ImageArray]:
        with self._timed("io.load_images"):
            gap_raw = (
                self.gap_image
                if self.gap_image is not None
                else imread_any(self.gap_image_path)
            )
            bg_raw = (
                self.bg_image
                if self.bg_image is not None
                else imread_any(self.bg_image_path)
            )
        return gap_raw, bg_raw

    @staticmethod
    def _normalize_map(res_map: np.ndarray) -> np.ndarray:
        res_map = res_map.astype(np.float32)
        if res_map.size == 0:
            return res_map

        min_val = float(np.min(res_map))
        max_val = float(np.max(res_map))
        if max_val - min_val < 1e-6:
            return np.zeros_like(res_map, dtype=np.float32)

        return normalize_minmax(res_map, 0.0, 1.0).astype(np.float32)

    @staticmethod
    def _local_peak_score(res_map: np.ndarray, loc: Point, radius: int = 1) -> float:
        x, y = int(loc[0]), int(loc[1])
        y0 = max(0, y - radius)
        y1 = min(res_map.shape[0], y + radius + 1)
        x0 = max(0, x - radius)
        x1 = min(res_map.shape[1], x + radius + 1)
        patch = res_map[y0:y1, x0:x1]
        if patch.size == 0:
            return 0.0
        return float(np.max(patch))

    def _prepare_background_context(self, bg_gray: GrayImage) -> _BackgroundContext:
        with self._timed("preprocess.background.match"):
            bg_match = preprocess_for_matching(bg_gray)
        with self._timed("preprocess.background.gradient"):
            bg_grad = multi_scale_gradient(bg_match)
        with self._timed("preprocess.background.edges_dt"):
            bg_edges = adaptive_edge_mask(bg_match, None)
            inv_full = (bg_edges == 0).astype(np.uint8) * 255
            dt_full = cv2.distanceTransform(inv_full, cv2.DIST_L2, 5).astype(np.float32)

        return _BackgroundContext(
            gray=bg_gray,
            match=bg_match,
            grad=bg_grad,
            edges=bg_edges,
            distance_transform=dt_full,
        )

    def _prepare_template_context(
        self, tpl_gray: GrayImage, raw_mask: MaskImage | None
    ) -> _TemplateContext:
        with self._timed("preprocess.template.distinctiveness"):
            distinctiveness = compute_template_distinctiveness(tpl_gray)
        with self._timed("preprocess.template.match"):
            tpl_match = preprocess_for_matching(tpl_gray)
        with self._timed("preprocess.template.gradient_edges"):
            tpl_grad = multi_scale_gradient(tpl_match)
            tpl_edges = adaptive_edge_mask(tpl_match, raw_mask)
            tpl_edges_f = (tpl_edges > 0).astype(np.float32)

        return _TemplateContext(
            gray=tpl_gray,
            mask=raw_mask,
            match=tpl_match,
            grad=tpl_grad,
            edge_mask=tpl_edges,
            edges=tpl_edges,
            edges_f=tpl_edges_f,
            distinctiveness=distinctiveness,
            low_texture_mode=distinctiveness < 0.35,
        )

    @staticmethod
    def _point_template_score(
        bg_gray: GrayImage,
        tpl_gray: GrayImage,
        loc: Point,
        mask: MaskImage | None = None,
        match_mask: MaskImage | None = None,
    ) -> float:
        th, tw = tpl_gray.shape[:2]
        x, y = int(loc[0]), int(loc[1])
        if x < 0 or y < 0 or x + tw > bg_gray.shape[1] or y + th > bg_gray.shape[0]:
            return -1.0

        roi = bg_gray[y : y + th, x : x + tw]
        if match_mask is None:
            match_mask = build_match_mask(mask, erode_iterations=1)

        if match_mask is not None:
            try:
                corr = float(
                    cv2.matchTemplate(
                        roi, tpl_gray, cv2.TM_CCORR_NORMED, mask=match_mask
                    )[0, 0]
                )
                sqdiff = float(
                    1.0
                    - cv2.matchTemplate(
                        roi, tpl_gray, cv2.TM_SQDIFF_NORMED, mask=match_mask
                    )[0, 0]
                )
                return 0.60 * corr + 0.40 * sqdiff
            except cv2.error:
                pass

        return float(cv2.matchTemplate(roi, tpl_gray, cv2.TM_CCOEFF_NORMED)[0, 0])
