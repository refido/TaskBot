"""DEC-073 (K2b): the staged archive shop lands a sale on the receipt route.

The golden master stages each archive's own `shop.py` and `entry.py`. The patch
must apply to their exact text, send a completed sale to the receipt route with
a synthetic transaction ID, serve the receipt there and keep the unclear case on
`/submit`. Archives are only read, never written.
"""

import importlib
import importlib.util
import os
import shutil
from pathlib import Path
from threading import Thread
from types import ModuleType
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

import pytest

HARNESS = Path(__file__).resolve().parents[1] / "harness"
ARCHIVES = (
    Path(os.environ.get("USERPROFILE", "~")).expanduser()
    / "AppData/Local/TaskBot/phase1-pg18/verification"
)


@pytest.fixture
def replay(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(HARNESS))
    return importlib.import_module("replay_external")


def _synthetic_shop(replay: ModuleType) -> str:
    # The archive's handler shape around the two anchors, without the routes.
    return f"""from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
def button(action,label):
    return f'<form action="/{{action}}" method="post"><button>{{label}}</button></form>'
HOME="home"; LOGIN="login"
class DummyShop(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self):
        super().__init__(("127.0.0.1",0),Handler)
        self.receipts=[]
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*_): pass
    def page(self,html,op=None,status=200):
        body=html.encode()
        self.send_response(status)
        self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
    def who(self):
        return "operator_01"
{replay.ARCHIVE_SHOP_GET}
        self.page("",status=404)
    def do_POST(self):
        shop=self.server; op=self.who(); name=self.path.strip("/")
        if name in ("sale","unclear"):
            marker='<meta name="phase1-fixture" content="locally-submitted">'
            if name=="unclear": return self.page(marker+'<p>Pending review</p>'+button("home","KEMBALI"))
{replay.ARCHIVE_SHOP_SALE}
        self.page("unknown",status=404)
"""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _fetch(origin: str, method: str, path: str) -> tuple[int, str, str]:
    opener = build_opener(_NoRedirect)
    request = Request(
        origin + path, method=method, data=b"" if method == "POST" else None
    )
    try:
        with opener.open(request, timeout=5) as response:
            return (
                response.status,
                response.headers.get("Location", ""),
                (response.read().decode()),
            )
    except HTTPError as error:
        return error.code, error.headers.get("Location", ""), ""


def test_patched_archive_shop_lands_a_sale_on_the_receipt_route(
    replay: ModuleType, tmp_path: Path
) -> None:
    (tmp_path / "shop.py").write_text(_synthetic_shop(replay), encoding="utf-8")
    (tmp_path / "entry.py").write_text(
        replay.ARCHIVE_PUZZLE_ROUTE + "\n", encoding="utf-8"
    )
    replay.patch_sale_receipt_route(tmp_path)
    # Load under a private name: the tracked harness `shop` module must stay
    # the one that `worker_shop` imports later in the same session.
    spec = importlib.util.spec_from_file_location(
        "staged_archive_shop", tmp_path / "shop.py"
    )
    assert spec is not None and spec.loader is not None
    shop_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shop_module)
    shop = shop_module.DummyShop()
    thread = Thread(target=shop.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{shop.server_port}"
        status, location, _ = _fetch(origin, "POST", "/sale")
        assert status == 303
        assert location == "/merchant/app/sale/struk?transactionId=fixture-sale-1"
        status, _, body = _fetch(origin, "GET", location)
        assert status == 200
        assert "KEMBALI KE HALAMAN UTAMA" in body
        assert 'content="locally-submitted"' in body
        # Another transaction ID is not served.
        status, _, _ = _fetch(
            origin, "GET", "/merchant/app/sale/struk?transactionId=fixture-sale-9"
        )
        assert status == 404
        # The unclear case still answers on /submit's own response.
        status, location, body = _fetch(origin, "POST", "/unclear")
        assert (status, location) == (200, "")
        assert "Pending review" in body
        assert shop.receipts == [["operator_01", "sale"]]
    finally:
        shop.shutdown()
        shop.server_close()
        thread.join()
    entry = (tmp_path / "entry.py").read_text(encoding="utf-8")
    assert 'origin+"/submit" or self.page.url.startswith(' in entry
    assert "/merchant/app/sale/struk?transactionId=fixture-sale-" in entry


def test_patch_refuses_a_shop_without_the_anchor(
    replay: ModuleType, tmp_path: Path
) -> None:
    (tmp_path / "shop.py").write_text("class Handler: pass\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="anchor"):
        replay.patch_sale_receipt_route(tmp_path, entry=False)


@pytest.mark.parametrize(
    ("archive", "files"),
    [
        ("acceptedgold-c3305501", ("shop.py", "entry.py")),
        ("acceptedcrash-c3305501", ("shop.py", "entry.py")),
        ("workers-f54735a0", ("shop.py",)),
    ],
)
def test_patch_applies_to_each_archive_copy(
    replay: ModuleType, tmp_path: Path, archive: str, files: tuple[str, ...]
) -> None:
    source = ARCHIVES / archive
    if not source.is_dir():
        pytest.skip("Archived golden master is not on this host")
    for name in files:
        shutil.copyfile(source / name, tmp_path / name)
    replay.patch_sale_receipt_route(tmp_path, entry="entry.py" in files)
    for name in files:
        # Compile the bytes: the worker archive's shop starts with a UTF-8 BOM,
        # which Python's importer accepts.
        patched = (tmp_path / name).read_bytes()
        compile(patched, name, "exec")
        assert patched != (source / name).read_bytes()
    shop = (tmp_path / "shop.py").read_text(encoding="utf-8")
    assert "self.send_response(303)" in shop
    assert "Pending review" in shop
