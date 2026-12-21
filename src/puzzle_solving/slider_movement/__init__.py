"""Slider movement: turn the image match into a drag on the page and check that the puzzle
stage completed. Exports `SliderSolver` and `solve_slider_with_puzzle`, which the customer
loop calls.
"""

from src.puzzle_solving.slider_movement.solver import (
    SliderSolver,
    solve_slider_with_puzzle,
)
from src.puzzle_solving.slider_movement.types import (
    BoundingBoxes,
    CoordinateMapping,
    SliderConfig,
    SliderElements,
)

__all__ = [
    "BoundingBoxes",
    "CoordinateMapping",
    "SliderConfig",
    "SliderElements",
    "SliderSolver",
    "solve_slider_with_puzzle",
]
