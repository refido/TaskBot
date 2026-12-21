"""Exercise DOM tag handling with a synthetic browser page and capture output."""

import json
from pathlib import Path
from typing import cast

import pytest
from playwright.sync_api import Page

from scripts.rekap_capture_browser import DOM_SCRIPT, Capture, RawDOM


@pytest.mark.parametrize(
    ("tag", "svg"),
    [
        ("data", False),
        ("code", False),
        ("search", False),
        ("text", True),
        ("image", True),
        ("filter", True),
        ("output", False),
        ("stop", True),
        ("mask", True),
        ("clipPath", True),
        ("linearGradient", True),
        ("radialGradient", True),
        ("feGaussianBlur", True),
    ],
)
def test_standard_tag_matching_a_retained_key_publishes(
    synthetic_page: Page, tmp_path: Path, tag: str, svg: bool
) -> None:
    element = f"<{tag}></{tag}>"
    synthetic_page.set_content(f"<svg>{element}</svg>" if svg else element)
    capture = Capture(synthetic_page, "https://127.0.0.1")
    capture.visited.append(
        {"dom": capture.dom(cast("RawDOM", synthetic_page.evaluate(DOM_SCRIPT)))}
    )
    # Supply the retained schema at the publish boundary, including keys that
    # today's response schema would shape. This isolates the DOM observation.
    capture.requests.append({"body_schema": {tag: {"type": "number"}}})
    target = tmp_path / "capture"
    diagnostics: list[str] = []

    assert not any(capture.publish(target, diagnostics=diagnostics).values())
    assert diagnostics == []
    assert tag.casefold() not in capture.scan.sources.get("dom_tag", set())
    document = json.loads((target / "capture.json").read_text(encoding="utf-8"))
    assert f'"tag": "{tag}"' in json.dumps(document["pages"])
    assert tag in document["network"][0]["body_schema"]

    capture.scan.remember(tag, private=True, source="configuration")
    assert capture.publish(tmp_path / "private")["private_values"] == 1
    assert not (tmp_path / "private").exists()


@pytest.mark.parametrize("tag", ["synthetic-widget", "syntheticwidget"])
def test_unrecognized_tag_is_shaped_and_blocks_a_raw_collision(
    synthetic_page: Page, tmp_path: Path, tag: str
) -> None:
    synthetic_page.set_content(f"<{tag}></{tag}>")
    capture = Capture(synthetic_page, "https://127.0.0.1")
    capture.visited.append(
        {"dom": capture.dom(cast("RawDOM", synthetic_page.evaluate(DOM_SCRIPT)))}
    )
    payload, hits = capture.serialize()
    assert f'"tag": "<text:{len(tag)}>"' in payload
    assert tag not in payload
    assert not any(hits.values())

    capture.requests.append({"body_schema": {tag: {"type": "number"}}})
    diagnostics: list[str] = []
    target = tmp_path / "refused" / "capture"
    hits = capture.publish(target, diagnostics=diagnostics)

    assert hits["raw_values"] == hits["source_dom_tag"] == 1
    assert diagnostics == [
        "category=raw_values source=dom_tag path=network[].body_schema.<key>"
    ]
    assert not target.parent.exists()
