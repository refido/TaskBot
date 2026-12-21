"""The prepared background and puzzle-piece images that one match search reuses.

`_BackgroundContext` and `_TemplateContext` hold the grey, gradient, edge and distance images
`PuzzleSolver` computes once per search. Moved word for word out of `puzzle_solver.py` in
Phase R8; the solver and its mixins use them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.puzzle_solving.image_matching.puzzle.types import (
        FloatMap,
        GrayImage,
        MaskImage,
    )


@dataclass(slots=True)
class _BackgroundContext:
    gray: GrayImage
    match: GrayImage
    grad: GrayImage
    edges: MaskImage
    distance_transform: FloatMap


@dataclass(slots=True)
class _TemplateContext:
    gray: GrayImage
    mask: MaskImage | None
    match: GrayImage
    grad: GrayImage
    edge_mask: MaskImage
    edges: MaskImage
    edges_f: FloatMap
    distinctiveness: float
    low_texture_mode: bool
