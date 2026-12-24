"""The three files behind the API's docs page, kept on this PC so its tests need no network.

The page itself still loads them from the CDN: only the tests answer those three addresses
from local copies. The copies stay outside the repository, and the hashes below are the
lock. A test never downloads anything and never falls back to the network. Fetch the files
once per PC with:

    .venv/Scripts/python.exe tests/harness/swagger_assets.py provision
"""

import argparse
import hashlib
import os
import sys
import tempfile
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import BrowserContext, Route

REPOSITORY = Path(__file__).resolve().parents[2]
PACKAGE = "swagger-ui-dist-5.17.14"
SOURCE = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14/"
FOLDER = "TASKBOT_TEST_SWAGGER_FOLDER"
COMMAND = "python tests/harness/swagger_assets.py provision"


@dataclass(frozen=True)
class Asset:
    size: int
    sha256: str
    kind: str


# Compared on 2026-12-25 with the npm package swagger-ui-dist 5.17.14 (Apache-2.0), whose
# published integrity value also matched: the CDN serves the same bytes.
LOCK: Mapping[str, Asset] = {
    "swagger-ui-bundle.js": Asset(
        1_452_753,
        "c2e4a9ef08144839ff47c14202063ecfe4e59e70a4e7154a26bd50d880c88ba1",
        "text/javascript; charset=utf-8",
    ),
    "swagger-ui.css": Asset(
        152_071,
        "40170f0ee859d17f92131ba707329a88a070e4f66874d11365e9a77d232f6117",
        "text/css; charset=utf-8",
    ),
    "favicon-32x32.png": Asset(
        628,
        "3ed612f41e050ca5e7000cad6f1cbe7e7da39f65fca99c02e99e6591056e5837",
        "image/png",
    ),
}


class SwaggerAssetError(RuntimeError):
    """The local copies are missing, changed or in the wrong place."""


def folder(environ: Mapping[str, str] = os.environ) -> Path:
    if chosen := environ.get(FOLDER):
        path = Path(chosen)
    elif local := environ.get("LOCALAPPDATA"):
        path = Path(local) / "TaskBot" / "test-assets" / PACKAGE
    else:
        raise SwaggerAssetError(f"Set {FOLDER} to the folder of the Swagger files")
    if not path.is_absolute():
        raise SwaggerAssetError(f"{FOLDER} must be a full path")
    if path.resolve().is_relative_to(REPOSITORY):
        raise SwaggerAssetError("Keep the Swagger files outside the repository")
    return path


def fits(name: str, data: bytes) -> bool:
    lock = LOCK[name]
    return len(data) == lock.size and hashlib.sha256(data).hexdigest() == lock.sha256


def read(path: Path) -> dict[str, bytes]:
    """The locked files. One that is missing or differs by a byte is an error."""
    files, wrong = {}, []
    for name in LOCK:
        file = path / name
        if not file.is_file():
            wrong.append(f"{name} is missing")
        elif not fits(name, data := file.read_bytes()):
            wrong.append(f"{name} differs from its lock")
        else:
            files[name] = data
    if wrong:
        raise SwaggerAssetError(f"{'; '.join(wrong)} in {path}. Run once: {COMMAND}")
    return files


def answer(context: BrowserContext, files: Mapping[str, bytes]) -> list[str]:
    """Answer the locked addresses from `files` and let only loopback pass.

    Every other address is aborted before a connection and lands in the returned list.
    """
    refused: list[str] = []

    def handle(route: Route) -> None:
        address = route.request.url
        name = address.removeprefix(SOURCE)
        if address.startswith(SOURCE) and name in files:
            route.fulfill(
                body=files[name], headers={"Content-Type": LOCK[name].kind}, status=200
            )
        elif urlsplit(address).hostname == "127.0.0.1":
            route.continue_()
        else:
            refused.append(address)
            route.abort()

    context.route("**/*", handle)
    return refused


def download(address: str, limit: int) -> bytes:
    with urllib.request.urlopen(address, timeout=60) as response:
        data: bytes = response.read(limit)
        return data


def provision(path: Path, fetch: Callable[[str, int], bytes] = download) -> list[str]:
    """Fetch what is missing or changed. Nothing is stored before all of it fits."""
    fetched = {}
    for name, lock in LOCK.items():
        file = path / name
        if file.is_file() and fits(name, file.read_bytes()):
            continue
        data = fetch(SOURCE + name, lock.size + 1)
        if not fits(name, data):
            raise SwaggerAssetError(f"The CDN sent other bytes for {name}")
        fetched[name] = data
    path.mkdir(parents=True, exist_ok=True)
    for name, data in fetched.items():
        with tempfile.NamedTemporaryFile(dir=path, delete=False) as part:
            part.write(data)
        os.replace(part.name, path / name)
    return list(fetched)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("provision", "verify"))
    action = parser.parse_args().action
    try:
        path = folder()
        fetched = provision(path) if action == "provision" else []
        read(path)
    except (SwaggerAssetError, OSError) as error:
        sys.exit(f"Swagger test files: {error}")
    print(f"OK: {len(LOCK)} files fit the lock, {len(fetched)} fetched now. {path}")


if __name__ == "__main__":
    main()
