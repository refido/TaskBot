"""A dummy shop for two operators in which every sale asks for a made-up slider puzzle.

The other harness shops have no puzzle, and the harness replaces TaskBot's solver. With this
one an unchanged backend reads both pictures, looks for the gap and drags the slider, so a
measured sale contains that work.

It accepts every drag. The pictures are invented, so nothing here tells how well TaskBot
solves the puzzles of the real shop.
"""

import json
from base64 import b64encode
from collections.abc import Mapping, Sequence
from http import HTTPStatus
from io import BytesIO
from typing import cast
from urllib.parse import parse_qs

import cv2
import numpy as np
from PIL import Image
from shop import CARD, SALE_RECEIPT_PATH, TRANSACTION, button
from worker_shop import QUOTA, WorkerHandler, WorkerShop

WIDTH, HEIGHT, PIECE = 360, 200, 60
# TaskBot's solver ends with an error on the picture of seed 18 (F846), so it stops before.
PICTURES = 18
# TaskBot looks for this exact label. In capitals it does not find the way to the next
# customer, and loses 23 seconds with every customer who is over the quota.
OVER_QUOTA = QUOTA.replace("GANTI PELANGGAN", "Ganti Pelanggan")
CONSENT = "<h2>Pernyataan Persetujuan</h2>" + button("step-consent", "SELANJUTNYA")
SCRIPT = """
const root = document.querySelector('.rc-slider-captcha');
const knob = root.querySelector('span'), piece = root.querySelector('.rc-slider-captcha-jigsaw-puzzle');
let from = null;
knob.addEventListener('mousedown', event => { from = event.clientX; });
addEventListener('mousemove', event => {
    if (from !== null) knob.style.left = piece.style.left = Math.max(0, event.clientX - from) + 'px';
});
addEventListener('mouseup', async () => {
    if (from === null) return;
    from = null;
    root.style.display = 'none';
    const { receipt } = await (await fetch('/puzzle', { method: 'POST' })).json();
    setTimeout(() => location.assign(receipt), 300);
});
"""


def _data_uri(picture: np.ndarray) -> str:
    stream = BytesIO()
    Image.fromarray(picture).save(stream, "PNG")
    return "data:image/png;base64," + b64encode(stream.getvalue()).decode()


def pictures(seed: int) -> tuple[str, str]:
    """A background with a darker gap, and the piece that was cut out of it."""
    random = np.random.default_rng(seed)
    noise = random.integers(0, 256, (HEIGHT // 8, WIDTH // 8, 3), dtype=np.uint8)
    picture = np.asarray(
        Image.fromarray(noise).resize((WIDTH, HEIGHT), Image.Resampling.BICUBIC)
    ).copy()
    x = int(random.integers(2 * PIECE, WIDTH - PIECE))
    y = int(random.integers(0, HEIGHT - PIECE))
    shape = np.zeros((PIECE, PIECE), np.uint8)
    cv2.rectangle(shape, (4, 16), (43, 55), (255,), -1)
    cv2.circle(shape, (24, 14), 9, (255,), -1)
    around = np.s_[y : y + PIECE, x : x + PIECE]
    cut = np.zeros((HEIGHT, PIECE, 4), np.uint8)
    cut[y : y + PIECE] = np.dstack([picture[around], shape])
    picture[around][shape > 0] //= 2
    return _data_uri(picture), _data_uri(cut)


class PuzzleShop(WorkerShop):
    """`queues` names each operator's customers. Those in `over_quota` get no sale."""

    def __init__(
        self,
        port: int,
        queues: Mapping[str, Sequence[str]],
        over_quota: frozenset[str] = frozenset(),
    ) -> None:
        super().__init__(port)
        self.RequestHandlerClass = PuzzleHandler
        self.queues = queues
        self.over_quota = over_quota
        self.puzzles = [pictures(seed) for seed in range(PICTURES)]

    def forget(self) -> None:
        """Before the next run: nobody signed in, nothing sold."""
        self.current.clear()
        self.events.clear()
        self.receipts.clear()
        self.receipt_ids.clear()


class PuzzleHandler(WorkerHandler):
    @property
    def shop(self) -> PuzzleShop:
        return cast(PuzzleShop, self.server)

    def send_header(self, keyword: str, value: str) -> None:
        if keyword == "Content-Security-Policy":
            value += "; img-src data:; style-src 'unsafe-inline'"
        super().send_header(keyword, value)

    def do_GET(self) -> None:
        if self.path == "/puzzle.js":
            self.reply(SCRIPT, "text/javascript; charset=utf-8")
        else:
            super().do_GET()

    def do_POST(self) -> None:
        operator, shop = self.operator(), self.shop
        steps = {"/lookup", "/step-consent", "/review", "/submit", "/puzzle"}
        if not operator or self.path not in steps:
            super().do_POST()
            return
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if self.path == "/lookup":
            number = form.get("key", [""])[0]
            if number not in shop.queues[operator]:
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            shop.current[operator] = number
            shop.events.append([operator, "lookup", number])
            self.page(OVER_QUOTA if number in shop.over_quota else CONSENT)
        elif not (number := shop.current.get(operator, "")) or (
            number in shop.over_quota
        ):
            self.send_error(HTTPStatus.CONFLICT)
        elif self.path == "/step-consent":
            self.page(TRANSACTION)
        elif self.path == "/review":
            self.page(CARD + button("submit", "PROSES PENJUALAN"))
        elif self.path == "/submit":
            shop.events.append([operator, "submit", number])
            self.page(self.puzzle(len(shop.events)))
        else:
            shop.receipts.append([operator, number])
            receipt = f"fixture-sale-{len(shop.receipts)}"
            shop.receipt_ids[operator] = receipt
            target = f"{SALE_RECEIPT_PATH}?transactionId={receipt}"
            self.reply(json.dumps({"receipt": target}), "application/json")

    def puzzle(self, turn: int) -> str:
        background, piece = self.shop.puzzles[turn % len(self.shop.puzzles)]
        name = "rc-slider-captcha"
        return (
            f'<div class="{name}" style="width: {WIDTH}px">'
            '<div style="position: relative">'
            f'<img class="{name}-jigsaw-bg" src="{background}" width="{WIDTH}" height="{HEIGHT}">'
            f'<img class="{name}-jigsaw-puzzle" src="{piece}" width="{PIECE}" height="{HEIGHT}"'
            ' style="position: absolute; left: 0; top: 0"></div>'
            f'<div class="{name}-control" style="position: relative; height: 42px; background: #eee">'
            f'<span class="{name}-button {name}-control-button" style="position: absolute; left: 0;'
            ' width: 42px; height: 42px; background: #08c"></span></div></div>'
            '<script src="/puzzle.js"></script>'
        )
