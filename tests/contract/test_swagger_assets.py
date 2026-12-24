"""The docs page's files come from a locked local copy, never from the network.

The three page tests are in `test_api_http.py`. These check the lock itself: a file that
is missing, changed or of another version, and a page that asks for anything else.
"""

import hashlib
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest
from playwright.sync_api import BrowserContext

from src.api.http import app

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

import swagger_assets  # the harness folder is not a package
from swagger_assets import SOURCE, Asset, SwaggerAssetError

FILES = {"one.js": b"window.loaded = 'local copy'", "two.css": b"body { margin: 0 }"}


@pytest.fixture
def lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """A small lock of synthetic files in place of the real one."""
    monkeypatch.setattr(
        swagger_assets,
        "LOCK",
        {
            name: Asset(len(data), hashlib.sha256(data).hexdigest(), kind)
            for (name, data), kind in zip(
                FILES.items(), ("text/javascript", "text/css"), strict=True
            )
        },
    )


def store(folder: Path, files: Mapping[str, bytes]) -> Path:
    folder.mkdir()
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return folder


def test_the_page_asks_for_exactly_the_locked_files() -> None:
    page = bytes(app._swagger_page().body).decode()
    asked = re.findall(r"""(?:src|href)=["'](https?:[^"']+)""", page)
    assert sorted(asked) == sorted(SOURCE + name for name in swagger_assets.LOCK)
    assert f"@{app.SWAGGER_UI_VERSION}/" in SOURCE
    assert swagger_assets.PACKAGE.endswith(f"-{app.SWAGGER_UI_VERSION}")


@pytest.mark.usefixtures("lock")
def test_whole_files_are_read(tmp_path: Path) -> None:
    assert swagger_assets.read(store(tmp_path / "files", FILES)) == FILES


@pytest.mark.usefixtures("lock")
@pytest.mark.parametrize(
    ("files", "problem"),
    [
        ({"one.js": FILES["one.js"]}, "two.css is missing"),
        ({**FILES, "one.js": b"window.loaded = 'Local copy'"}, "one.js differs"),
        ({**FILES, "two.css": FILES["two.css"] + b"\n"}, "two.css differs"),
        ({}, "one.js is missing; two.css is missing"),
    ],
    ids=["missing", "one byte changed", "one byte longer", "empty folder"],
)
def test_a_wrong_copy_fails_and_names_the_command(
    tmp_path: Path, files: dict[str, bytes], problem: str
) -> None:
    folder = store(tmp_path / "files", files)
    with pytest.raises(SwaggerAssetError) as error:
        swagger_assets.read(folder)
    assert problem in str(error.value)
    assert swagger_assets.COMMAND in str(error.value)


def test_the_folder_is_outside_the_repository(tmp_path: Path) -> None:
    local = {"LOCALAPPDATA": str(tmp_path)}
    chosen = tmp_path / "chosen"
    assert swagger_assets.folder(local) == (
        tmp_path / "TaskBot" / "test-assets" / swagger_assets.PACKAGE
    )
    assert swagger_assets.folder({**local, swagger_assets.FOLDER: str(chosen)}) == (
        chosen
    )
    inside = swagger_assets.REPOSITORY / "tests" / "fixtures"
    for wrong in ({}, {swagger_assets.FOLDER: str(inside)}):
        with pytest.raises(SwaggerAssetError):
            swagger_assets.folder(wrong)
    with pytest.raises(SwaggerAssetError, match="full path"):
        swagger_assets.folder({swagger_assets.FOLDER: "files"})


@pytest.mark.usefixtures("lock")
def test_provisioning_fetches_only_what_is_missing_or_changed(tmp_path: Path) -> None:
    folder = store(tmp_path / "files", {**FILES, "two.css": b"old"})
    asked = []

    def fetch(address: str, limit: int) -> bytes:
        asked.append((address, limit))
        return FILES[address.removeprefix(SOURCE)]

    assert swagger_assets.provision(folder, fetch) == ["two.css"]
    assert swagger_assets.provision(folder, fetch) == []
    assert asked == [(f"{SOURCE}two.css", len(FILES["two.css"]) + 1)]
    assert swagger_assets.read(folder) == FILES
    assert sorted(path.name for path in folder.iterdir()) == sorted(FILES)


@pytest.mark.usefixtures("lock")
def test_provisioning_stores_nothing_when_one_file_is_wrong(tmp_path: Path) -> None:
    folder = tmp_path / "files"

    def fetch(address: str, _limit: int) -> bytes:
        return FILES["one.js"] if address.endswith("one.js") else b"another version"

    with pytest.raises(SwaggerAssetError, match=r"other bytes for two\.css"):
        swagger_assets.provision(folder, fetch)
    assert not folder.exists()


@pytest.mark.usefixtures("lock")
def test_every_other_address_is_refused_and_reported(
    new_context: Callable[..., BrowserContext],
) -> None:
    other_version = SOURCE.replace("5.17.14", "5.17.13") + "one.js"
    unknown = SOURCE + "swagger-ui-standalone-preset.js"
    elsewhere = "https://example.invalid/tracker.png"
    context = new_context(service_workers="block")
    refused = swagger_assets.answer(context, FILES)
    page = context.new_page()

    page.set_content(
        f'<script src="{SOURCE}one.js"></script>'
        f'<script src="{other_version}"></script>'
        f'<script src="{unknown}"></script><img src="{elsewhere}">'
    )

    assert page.evaluate("window.loaded") == "local copy"
    assert sorted(refused) == sorted([other_version, unknown, elsewhere])
