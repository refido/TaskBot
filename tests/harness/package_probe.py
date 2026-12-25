"""What a backend package's own Python can do: native libraries, puzzle images, Firefox.

`package_rehearsal.py` runs this file with the Python of the package and with the Python of
the checkout, and compares the answers. It prints one JSON object and writes nothing.
"""

import json
import sys
import time
from importlib.metadata import version
from typing import Any

import cv2
import numpy as np
import psycopg2
from cryptography.fernet import Fernet
from PIL import Image
from playwright.sync_api import sync_playwright

from scripts import rekap_capture
from src.puzzle_solving.image_matching import puzzle_solver

PIECE = 60
LOCKED = (
    "cryptography",
    "fastapi",
    "greenlet",
    "loguru",
    "numpy",
    "opencv-python",
    "pillow",
    "playwright",
    "psycopg2-binary",
    "pydantic-core",
    "uvicorn",
)


def puzzle(seed: int) -> str:
    """TaskBot's answer for a made-up picture. The answer matters only for comparing.

    The solver is tuned to the shop's pictures, so here it may be wrong or an error.
    """
    random = np.random.default_rng(seed)
    noise = random.integers(0, 256, (14, 24, 3), dtype=np.uint8)
    smooth = Image.fromarray(noise).resize((360, 200), Image.Resampling.BICUBIC)
    picture = np.asarray(smooth).copy()
    for _ in range(12):
        left, top = random.integers(0, (300, 150)).tolist()
        colour = random.integers(0, 256, 3).tolist()
        cv2.rectangle(picture, (left, top), (left + 50, top + 40), colour, 2)
    x, y = int(random.integers(80, 290)), int(random.integers(5, 135))
    shape = np.zeros((PIECE, PIECE), np.uint8)
    cv2.rectangle(shape, (8, 16), (43, 51), 255, -1)
    cv2.circle(shape, (26, 14), 7, (255,), -1)
    around = np.s_[y : y + PIECE, x : x + PIECE]
    piece = np.dstack([picture[around], shape])
    picture[around][shape > 0] //= 2
    solver = puzzle_solver.PuzzleSolver("", "", None, gap_image=piece, bg_image=picture)
    try:
        return repr(solver.discern_xy())
    except ValueError as error:
        return repr(error)


def firefox(starts: int) -> dict[str, Any]:
    """Seconds from asking Playwright for a browser until a page has rendered."""
    seconds = []
    with sync_playwright() as playwright:
        path = playwright.firefox.executable_path
        for _ in range(starts):
            began = time.perf_counter()
            browser = playwright.firefox.launch(headless=True)
            page = browser.new_page()
            page.set_content("<h1>ready</h1>")
            if page.inner_text("h1") != "ready":
                raise AssertionError("Firefox did not render the page")
            seconds.append(round(time.perf_counter() - began, 3))
            found = browser.version
            browser.close()
    return {"path": path, "version": found, "seconds": seconds}


def main() -> None:
    key = Fernet(Fernet.generate_key())
    print(
        json.dumps(
            {
                "python": sys.version.split()[0],
                "executable": sys.executable,
                "path": sys.path,
                "sources": [puzzle_solver.__file__, rekap_capture.__file__],
                "versions": {name: version(name) for name in LOCKED},
                "opencv": cv2.__version__,
                "libpq": psycopg2.__libpq_version__,
                "secret": key.decrypt(key.encrypt(b"kept")).decode(),
                "puzzles": [puzzle(seed) for seed in range(20)],
                "firefox": firefox(int(sys.argv[1])),
            }
        )
    )


if __name__ == "__main__":
    main()
