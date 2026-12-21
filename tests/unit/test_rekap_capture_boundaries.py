"""Test the capture's privacy and callback boundaries without a browser."""

import json
import os
import sys
from unittest.mock import Mock, PropertyMock

import pytest

from scripts import rekap_capture
from scripts.rekap_capture_browser import Capture
from scripts.rekap_capture_privacy import LeakScan, sanitized_path
from src.business_workflow.operator_run.rekap_reader import API_ORIGIN_SETTING
from src.shared import settings

API_ORIGIN = "https://api.shop-api.test"
API_HOST = "api.shop-api.test"


def test_main_removes_debug_environment_after_settings_load(
    monkeypatch, tmp_path
) -> None:
    debug = {"DEBUG": "pw:protocol", "DEBUG_FILE": "synthetic.log", "PWDEBUG": "1"}
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv(API_ORIGIN_SETTING, API_ORIGIN)
    for key in debug:
        monkeypatch.delenv(key, raising=False)

    def load_synthetic_environment(environ, *, load_env_file):
        assert environ is None and load_env_file
        for key, value in debug.items():
            monkeypatch.setenv(key, value)
        return {
            "URL_APPLICATION": "https://shop.example.id",
            "EMAIL": "synthetic@example.id",
            "PIN": "123456",
        }

    def open_capture(*args, **kwargs):
        assert debug.keys().isdisjoint(os.environ)
        assert kwargs["api_host"] == API_HOST
        return Mock(
            stopped=False, publish=Mock(return_value={}), summary=Mock(return_value={})
        )

    monkeypatch.setattr(settings, "load_environment", load_synthetic_environment)
    monkeypatch.setattr(rekap_capture, "capture_operator", open_capture)
    monkeypatch.setattr(rekap_capture, "logger", Mock())
    monkeypatch.setattr(sys, "argv", ["rekap_capture", "--operator", "operator_01"])
    assert rekap_capture.main() == 0
    assert debug.keys().isdisjoint(os.environ)


def test_allowlisted_words_remain_blocked_when_observed_as_private() -> None:
    scan = LeakScan()
    scan.remember("Pelanggan", source="dom_text")
    payload = json.dumps({"pages": ["Jenis Pelanggan"]})
    assert not any(scan.hits(payload, "").values())
    scan.remember("Pelanggan", private=True, source="storage")
    hits = scan.hits(payload, "")
    assert (
        hits["private_values"] == hits["source_dom_text"] == hits["source_storage"] == 1
    )
    assert hits["section_pages"] == 1


def test_main_prints_only_structural_leak_diagnostics(
    monkeypatch, tmp_path, capsys
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv(API_ORIGIN_SETTING, API_ORIGIN)
    monkeypatch.setattr(
        settings,
        "load_environment",
        lambda *args, **kwargs: {
            "URL_APPLICATION": "https://127.0.0.1",
            "EMAIL": "synthetic@example.invalid",
            "PIN": "123456",
        },
    )
    capture = Capture(Mock(), "https://127.0.0.1")
    marker = "synthetic-host.invalid"
    capture.count_other_request(f"https://{marker}/api", "GET")
    capture.requests.append({"host": marker, "query_keys": [marker]})
    capture.header_names({"X-Request-ID": marker, "X-Synthetic-Unknown": marker})
    monkeypatch.setattr(
        rekap_capture, "capture_operator", lambda *args, **kwargs: capture
    )
    monkeypatch.setattr(rekap_capture, "logger", Mock())
    monkeypatch.setattr(sys, "argv", ["rekap_capture", "--operator", "operator_01"])

    assert rekap_capture.main() == 3
    output = capsys.readouterr()
    assert output.out == ""
    counts, *details = output.err.splitlines()
    assert "private_values=1 raw_values=0" in counts
    assert "source_header_value=1" in counts
    assert details == [
        f"leak_match category=private_values source=header_value header={header} path={path}"
        for header in ("<other-header>", "x-request-id")
        for path in (
            "network[].host",
            "network[].query_keys[]",
            "other_hosts.third_party.<host>",
        )
    ]
    assert not (tmp_path / "TaskBot").exists()


def test_header_classification_keeps_credentials_and_unknown_values() -> None:
    capture = Capture(Mock(), "https://127.0.0.1")
    capture.header_names(
        {
            "Access-Control-Expose-Headers": "synthetic-cors",
            "Cross-Origin-Resource-Policy": "synthetic-policy",
            "Sec-Fetch-Site": "synthetic-site",
            "CF-Cache-Status": "synthetic-cache",
            "Server-Timing": "synthetic-timing",
            "Authorization": "Bearer synthetic-auth",
            "Set-Cookie": "session=synthetic-cookie; HttpOnly",
            "Sec-WebSocket-Key": "synthetic-key",
            "X-Custom-Secret": "synthetic-secret",
            "X-CSRF": "synthetic-csrf",
            "X-Unclassified": "synthetic-unclassified",
        }
    )
    assert capture.scan.sources["header_value"] == capture.scan.private | {
        "synthetic-unclassified"
    }
    assert capture.scan.private == {
        "bearer synthetic-auth",
        "synthetic-auth",
        "session=synthetic-cookie; httponly",
        "synthetic-cookie",
        "synthetic-key",
        "synthetic-secret",
        "synthetic-csrf",
    }
    diagnostics: list[str] = []
    hits = capture.scan.hits(
        json.dumps({"pages": [{"synthetic-unclassified": 0}]}),
        "",
        diagnostics=diagnostics,
    )
    assert hits["raw_values"] == hits["source_header_value"] == 1
    assert diagnostics == [
        "category=raw_values source=header_value header=<other-header> path=pages[].<key>"
    ]


def test_capture_fails_closed_for_user_id_header_matching_network_host(
    tmp_path,
) -> None:
    capture = Capture(Mock(), "https://127.0.0.1")
    capture.header_names({"X-User-Id": "localhost"})
    capture.requests.append({"host": "localhost"})
    capture.count_other_request("http://localhost/api/profile", "GET")
    capture.blocked.append({"host": "localhost", "method": "POST"})
    target = tmp_path / "must-not-exist" / "capture"
    diagnostics: list[str] = []

    hits = capture.publish(target, diagnostics=diagnostics)

    assert hits["raw_values"] == 0
    assert hits["private_values"] == hits["source_header_value"] == 1
    assert hits["section_network"] == hits["section_blocked"] == 1
    assert not target.parent.exists()
    assert diagnostics == [
        "category=private_values source=header_value header=<other-header> path=blocked_third_party[].host",
        "category=private_values source=header_value header=<other-header> path=network[].host",
        "category=private_values source=header_value header=<other-header> path=other_hosts.third_party.<host>",
    ]


@pytest.mark.parametrize(
    "key", ["pages", "method", "scrolls", "indices", "header_names"]
)
def test_api_json_keys_matching_capture_vocabulary_publish(key: str, tmp_path) -> None:
    capture = Capture(Mock(), "https://127.0.0.1")
    capture.requests.append(
        {
            "method": "GET",
            "body_schema": capture.body_schema(json.dumps({key: 1}).encode(), set()),
        }
    )
    capture.scrolls.append({"request_indices": []})
    capture.requests[-1]["response_header_names"] = []

    target = tmp_path / "capture"
    hits = capture.publish(target)

    assert not any(hits.values())
    assert (target / "capture.json").is_file()
    capture.scan.remember(key, private=True, source="configuration")
    assert capture.publish(tmp_path / "private")["private_values"] == 1
    assert not (tmp_path / "private").exists()


@pytest.mark.parametrize(
    "source,observe",
    [
        (
            "json_key",
            lambda c, marker: c.body_schema(json.dumps({marker: 1}).encode(), set()),
        ),
        (
            "query_key",
            lambda c, marker: c.record_request_schema(Mock(), {}, f"{marker}=1"),
        ),
        (
            "query_value",
            lambda c, marker: c.record_request_schema(Mock(), {}, f"page={marker}"),
        ),
        ("header_name", lambda c, marker: c.header_names({marker: ""})),
        ("path_segment", lambda c, marker: sanitized_path(f"/{marker}", c.scan)),
        ("body_text", lambda c, marker: c.body_schema(marker.encode(), set())),
    ],
)
def test_raw_diagnostics_include_observation_source(source, observe, tmp_path) -> None:
    capture = Capture(Mock(), "https://127.0.0.1")
    marker = "synthetic-source-marker"
    observe(capture, marker)
    capture.requests.append({"host": marker})
    target = tmp_path / "capture"
    diagnostics: list[str] = []

    hits = capture.publish(target, diagnostics=diagnostics)

    assert hits["raw_values"] == hits[f"source_{source}"] == 1
    assert diagnostics == [f"category=raw_values source={source} path=network[].host"]
    assert not target.exists()


@pytest.mark.parametrize(
    ("header", "value"), [("X-Auth-Type", "text"), ("X-Token-Kind", "digits")]
)
def test_short_marker_header_can_publish(header: str, value: str, tmp_path) -> None:
    capture = Capture(Mock(), "https://127.0.0.1")
    capture.requests.append(
        {"body_schema": capture.body_schema(b'{"data":["demo",1234]}', set())}
    )
    capture.header_names({header: value})

    target = tmp_path / "capture"
    assert value in capture.scan.observed
    assert not any(capture.publish(target).values())
    assert (target / "capture.json").is_file()


@pytest.mark.parametrize(
    ("header", "value"),
    [
        ("X-Custom-Token", "token-8x"),
        ("X-Access-Token", "tiny"),
        ("Cookie", "sid=tiny"),
    ],
)
def test_marker_length_and_explicit_short_credentials_stay_private(
    header: str, value: str, tmp_path
) -> None:
    capture = Capture(Mock(), "https://127.0.0.1")
    capture.requests.append({"host": f"{value.split('=')[-1]}.invalid"})
    capture.header_names({header: value})

    target = tmp_path / "capture"
    hits = capture.publish(target)
    assert hits["private_values"] == hits["source_header_value"] == 1
    assert hits["raw_values"] == 0
    assert not target.exists()


def test_pattern_only_diagnostics_hide_values_and_host_keys() -> None:
    scan = LeakScan()
    diagnostics: list[str] = []
    hits = scan.hits(
        json.dumps(
            {
                "pages": [{"rows": 1234567890}],
                "other_hosts": {"shop_domain": {"321xxxxxxxxxx456": []}},
            }
        ),
        "",
        diagnostics=diagnostics,
    )
    assert hits["private_values"] == hits["raw_values"] == 0
    assert hits["long_digit_runs"] == hits["masked_nik_patterns"] == 1
    assert diagnostics == [
        "category=long_digit_runs source=output_pattern path=pages[].rows",
        "category=masked_nik_patterns source=output_pattern path=other_hosts.shop_domain.<host>",
    ]


def test_other_host_reports_name_third_parties_and_shop_siblings() -> None:
    capture = Capture(Mock(), "https://shop.example.invalid")
    for host in (
        "api.example.invalid",
        "cdn.billing.invalid",
        "tracking.other.invalid",
    ):
        capture.count_other_request(f"https://{host}/api", "GET")
        capture.count_other_request(f"https://{host}/api", "POST")
        capture.count_other_request(f"https://{host}/api", "POST", aborted=True)
    assert capture.other_hosts() == {
        "shop_domain": {
            "api.example.invalid": [
                {"method": "GET", "requests": 1, "aborted": 0},
                {"method": "POST", "requests": 1, "aborted": 1},
            ],
        },
        "third_party": {
            host: [
                {"method": "GET", "requests": 1, "aborted": 0},
                {"method": "POST", "requests": 1, "aborted": 1},
            ]
            for host in ("cdn.billing.invalid", "tracking.other.invalid")
        },
        "third_party_host_count": 2,
        "third_party_request_count": 4,
        "third_party_aborted_count": 2,
    }
    assert "cdn.billing.invalid" in capture.serialize()[0]
    assert "tracking.other.invalid" in capture.serialize()[0]


@pytest.mark.parametrize(
    ("shop", "shop_sibling_owned"),
    [("https://app.shop.test", True), ("https://shop.synthetic.invalid", False)],
)
def test_configured_api_host_is_shop_owned_across_registrable_domains(
    shop: str, shop_sibling_owned: bool
) -> None:
    """Only the exact configured API host joins the shop's own domain."""
    capture = Capture(Mock(), shop, API_HOST)
    capture.enable_read_only()
    capture.stage = "recap"

    hosts = (
        API_HOST,
        "cdn.shop.test",
        "other.shop-api.test",
        "api.shop-api.test.",
        "other-shop.test",
        "api.shop-api.test.example.invalid",
        "tracking.other.invalid",
    )
    for host in hosts:
        request = Mock(
            url=f"https://{host}/general/v1/users/profile",
            method="POST",
            resource_type="image",
            is_navigation_request=Mock(return_value=False),
        )
        route = Mock(request=request)
        capture.on_request(request)
        capture.route(route)
        route.abort.assert_called_once()

    assert capture.note_dependency(0, "recap_list")
    payload, hits = capture.serialize()
    assert not any(hits.values())
    document = json.loads(payload)
    shop_hosts = {API_HOST} | ({"cdn.shop.test"} if shop_sibling_owned else set())
    third_party_hosts = set(hosts) - shop_hosts
    assert set(document["other_hosts"]["shop_domain"]) == shop_hosts
    assert set(document["other_hosts"]["third_party"]) == third_party_hosts
    assert {entry["host"] for entry in document["blocked_non_get"]} == shop_hosts
    assert {
        entry["host"] for entry in document["blocked_third_party"]
    } == third_party_hosts
    assert all(entry["next_stage_failed"] for entry in document["blocked_non_get"])
    assert not any(
        entry["next_stage_failed"] for entry in document["blocked_third_party"]
    )


def test_unconfigured_api_host_is_third_party() -> None:
    capture = Capture(Mock(), "https://app.shop.test")
    capture.count_other_request(f"https://{API_HOST}/api", "GET")
    capture.count_other_request("https://cdn.shop.test/api", "GET")
    assert capture.other_hosts() == {
        "shop_domain": {
            "cdn.shop.test": [{"method": "GET", "requests": 1, "aborted": 0}]
        },
        "third_party": {API_HOST: [{"method": "GET", "requests": 1, "aborted": 0}]},
        "third_party_host_count": 1,
        "third_party_request_count": 1,
        "third_party_aborted_count": 0,
    }


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "http://api.shop-api.test",
        "https://api.shop-api.test/",
        "https://api.your-app.example",
        "https://user@api.shop-api.test",
    ],
)
def test_main_refuses_without_an_exact_api_origin_before_the_browser(
    value: str | None, monkeypatch, tmp_path, capsys
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    if value is None:
        monkeypatch.delenv(API_ORIGIN_SETTING, raising=False)
    else:
        monkeypatch.setenv(API_ORIGIN_SETTING, value)
    monkeypatch.setattr(
        settings,
        "load_environment",
        lambda *args, **kwargs: {
            "URL_APPLICATION": "https://app.shop.test",
            "EMAIL": "synthetic@example.invalid",
            "PIN": "123456",
        },
    )
    opened = Mock()
    monkeypatch.setattr(rekap_capture, "capture_operator", opened)
    monkeypatch.setattr(rekap_capture, "logger", Mock())
    monkeypatch.setattr(sys, "argv", ["rekap_capture", "--operator", "operator_01"])

    assert rekap_capture.main() == 2
    opened.assert_not_called()
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        f"Capture requires {API_ORIGIN_SETTING}, the shop's exact HTTPS API origin.\n"
    )
    assert not (tmp_path / "TaskBot").exists()


def test_path_preserves_lowercase_words_and_versions_but_redacts_private_values() -> (
    None
):
    scan = LeakScan()
    scan.remember("Private-Slug", private=True)
    assert sanitized_path("/general/v1/users/profile/transaction-status/v12", scan) == (
        "/general/v1/users/profile/transaction-status/v12"
    )
    safe = sanitized_path(
        "/private-slug/General/v123/over-twenty-four-characters/has_underscore/%75sers",
        scan,
    )
    assert safe == "/<text:12>/<text:7>/<text:4>/<text:27>/<text:14>/<text:5>"
    assert not any(scan.hits(json.dumps({"network": [safe]}), "").values())
    assert (
        scan.hits(json.dumps({"network": ["/private-slug"]}), "")["private_values"] == 1
    )


@pytest.mark.parametrize(
    ("path", "private", "expected"),
    [
        ("/customers/budi-santoso", "", "/customers/<text:12>"),
        (
            "/merchants/pangkalan-budi-jaya",
            "Pangkalan Budi Jaya",
            "/merchants/<text:19>",
        ),
        ("/general/v1/users/profile", "", "/general/v1/users/profile"),
        ("/merchant-profile", "Merchant Profile", "/<text:16>"),
        ("/merchant_profile", "Merchant Profile", "/<text:16>"),
        ("/merchant.profile", "Merchant Profile", "/<text:16>"),
        (
            "/merchant_profile/transaction-status",
            "",
            "/merchant_profile/transaction-status",
        ),
    ],
)
def test_path_discloses_only_structural_words_and_checks_private_names(
    path: str, private: str, expected: str
) -> None:
    scan = LeakScan()
    scan.remember(private, private=True)
    assert sanitized_path(path, scan) == expected


@pytest.mark.parametrize("separator", ["-", "_", ".", " "])
def test_capture_fails_closed_for_alternate_separators_in_private_names(
    tmp_path, separator: str
) -> None:
    capture = Capture(Mock(), "https://shop.example.invalid")
    capture.scan.remember("Budi Santoso", private=True, source="dom_text")
    capture.visited.append({"text": f"Owner: BUDI{separator}SANTOSO"})
    target = tmp_path / "capture"
    hits = capture.publish(target)
    assert (
        hits["private_values"] == hits["source_dom_text"] == hits["section_pages"] == 1
    )
    assert not target.exists()


@pytest.mark.parametrize(
    ("value", "source", "path"),
    [
        ("Sale Recap", "dom_text", "/general/v1/sale-recap"),
        ("daily summary", "json_string", "/general/v1/daily-summary"),
        ("merchant products", "json_string", "/api/v2/merchant-products/stock"),
        ("Transaction Status", "dom_text", "/general/v1/transaction-status"),
    ],
)
def test_capture_publishes_structural_paths_with_matching_observed_words(
    tmp_path, value: str, source: str, path: str
) -> None:
    capture = Capture(Mock(), "https://shop.example.invalid")
    capture.scan.remember(value, source=source)
    capture.requests.append({"path": sanitized_path(path, capture.scan)})
    target = tmp_path / "capture"
    hits = capture.publish(target)
    assert not any(hits.values())
    assert json.loads((target / "capture.json").read_text(encoding="utf-8"))[
        "network"
    ] == [{"path": path}]


def test_capture_fails_closed_when_structural_phrase_is_remembered_as_private(
    tmp_path,
) -> None:
    capture = Capture(Mock(), "https://shop.example.invalid")
    capture.scan.remember("Sale Recap", source="dom_text")
    capture.requests.append({"path": sanitized_path("/sale-recap", capture.scan)})
    capture.scan.remember("Sale Recap", private=True, source="storage")
    target = tmp_path / "capture"
    hits = capture.publish(target)
    assert (
        hits["private_values"] == hits["source_storage"] == hits["section_network"] == 1
    )
    assert hits["raw_values"] == 0
    assert not target.exists()


def test_capture_fails_closed_when_observed_phrase_contains_a_nonstructural_word(
    tmp_path,
) -> None:
    capture = Capture(Mock(), "https://shop.example.invalid")
    capture.scan.remember("Sale Myna", source="dom_text")
    capture.visited.append({"text": "Sale-Myna"})
    target = tmp_path / "capture"
    hits = capture.publish(target)
    assert hits["raw_values"] == hits["source_dom_text"] == hits["section_pages"] == 1
    assert not target.exists()


def test_default_port_shop_api_host_header_allows_publication(tmp_path) -> None:
    shop = "https://app.shop.test"
    api = API_HOST
    capture = Capture(Mock(url=shop), shop, api)
    capture.enable_read_only()
    capture.stage = "recap"
    request = Mock(
        url=f"https://{api}/general/v1/users/profile",
        method="GET",
        resource_type="fetch",
        is_navigation_request=Mock(return_value=False),
        all_headers=Mock(return_value={"host": api}),
        response=Mock(
            return_value=Mock(
                status=200,
                all_headers=Mock(return_value={}),
                body=Mock(return_value=b'{"data":{"name":"Synthetic Example"}}'),
            )
        ),
    )
    route = Mock(
        request=request, fetch=Mock(return_value=request.response.return_value)
    )
    capture.on_request(request)
    capture.route(route)
    route.fulfill.assert_called_once_with(response=request.response.return_value)
    capture.on_finished(request)

    target = tmp_path / "capture"
    assert not any(capture.publish(target).values())
    document = json.loads((target / "capture.json").read_text(encoding="utf-8"))
    assert document["network"][0]["request_header_names"] == ["host"]
    assert document["network"][0]["path"] == "/general/v1/users/profile"
    assert document["network"][0]["body_schema"]["type"] == "object"
    assert "Synthetic Example" not in (target / "capture.json").read_text(
        encoding="utf-8"
    )
    assert document["other_hosts"]["shop_domain"] == {
        api: [{"method": "GET", "requests": 1, "aborted": 0}]
    }


def test_two_level_id_suffix_classifies_named_unrelated_domains_as_third_party() -> (
    None
):
    capture = Capture(Mock(), "https://toko.example.co.id")
    capture.count_other_request("https://api.example.co.id/api", "GET")
    capture.count_other_request("https://pay.vendor.co.id/api", "GET")

    assert capture.other_hosts() == {
        "shop_domain": {
            "api.example.co.id": [{"method": "GET", "requests": 1, "aborted": 0}]
        },
        "third_party": {
            "pay.vendor.co.id": [{"method": "GET", "requests": 1, "aborted": 0}]
        },
        "third_party_host_count": 1,
        "third_party_request_count": 1,
        "third_party_aborted_count": 0,
    }
    assert "pay.vendor.co.id" in capture.serialize()[0]


@pytest.mark.parametrize(
    ("raw", "safe"),
    [
        ("nik3201-1234-5678-9012", "<testid:22>"),
        ("cust123456789", "<testid:13>"),
        ("btnDetail" + "a1b2c3d4e5f6789", "btnDetail<opaque:15>"),
        ("row-" + "a1b2" * 8 + "-x", "row<opaque:35>"),
        ("customerBudiSantoso", "customer<opaque:11>"),
        ("btnDetailQwErTyUiOpAsDfGhJkLz", "btnDetail<opaque:20>"),
        ("customer-budi", "customer<opaque:5>"),
        ("btn1-row2-view3-item4", "btn<opaque:18>"),
    ],
)
def test_test_id_redacts_and_remembers_unapproved_values(raw: str, safe: str) -> None:
    capture = Capture(Mock(), "https://shop.example.invalid")
    capture.visited.append(
        capture.dom(
            {"tag": "div", "attributes": [("data-testid", raw)], "children": []}
        )
    )
    payload, hits = capture.serialize()
    assert raw not in payload and safe in payload
    assert not any(hits.values())
    capture.visited.append({"injected": raw})
    assert capture.serialize()[1]["private_values"] >= 1


def test_test_id_requires_the_41_character_cap() -> None:
    maximum = "customer-transaction-history-summary-view"
    assert len(maximum) == 41
    capture = Capture(Mock(), "https://shop.example.invalid")
    dom = capture.dom(
        {
            "tag": "div",
            "attributes": [("data-testid", maximum), ("data-testid", maximum + "2")],
            "children": [],
        }
    )
    assert dom["attributes"] == [
        {"name": "data-testid", "value": maximum},
        {"name": "data-testid", "value": maximum + "<opaque:1>"},
    ]


def test_login_network_only_records_envelope_even_if_response_arrives_later() -> None:
    capture = Capture(Mock(), "https://shop.example.invalid")
    response = Mock(status=200)
    request = Mock(
        url="https://auth.example.invalid/api/login?search=synthetic",
        method="POST",
        resource_type="fetch",
        response=Mock(return_value=response),
    )
    body = PropertyMock(side_effect=AssertionError("login request body was read"))
    type(request).post_data_buffer = body
    capture.on_request(request)
    capture.stage = "recap"
    capture.on_finished(request)
    assert capture.requests == [
        {
            "stage": "login",
            "host": "auth.example.invalid",
            "method": "POST",
            "path": "/api/login",
            "status": 200,
        }
    ]
    assert not capture.capture_error and not capture.pending
    body.assert_not_called()
    request.all_headers.assert_not_called()
    response.all_headers.assert_not_called()
    response.body.assert_not_called()


def test_read_only_closes_login_sockets_and_blocks_new_ones() -> None:
    page = Mock(url="https://shop.example.invalid/merchant/app")
    capture = Capture(page, page.url)
    early = Mock(url="wss://shop.example.invalid/api")
    capture.on_websocket(early)
    early.connect_to_server.assert_called_once_with()
    capture.enable_read_only()
    early.close.assert_called_once_with()
    early.connect_to_server.return_value.close.assert_called_once_with()

    late = Mock(url="wss://cdn.other.invalid/api")
    capture.on_websocket(late)
    late.close.assert_not_called()
    late.connect_to_server.assert_not_called()
    assert capture.blocked_websockets == 1
    assert capture.other_hosts()["third_party_aborted_count"] == 1


def test_read_only_websocket_handler_returns_without_close_or_connect() -> None:
    # close() inside a route_web_socket handler on an unconnected socket blocks
    # sync Playwright indefinitely. The read-only handler must only count it.
    page = Mock(url="https://shop.example.invalid/merchant/app")
    capture = Capture(page, page.url)
    capture.enable_read_only()
    for url in ("wss://shop.example.invalid/api", "wss://cdn.other.invalid/api"):
        late = Mock(url=url)
        capture.on_websocket(late)
        assert late.mock_calls == []
    assert capture.blocked_websockets == 2
    assert not capture.capture_error


@pytest.mark.parametrize("document_navigation", [False, True])
def test_unexpected_dashboard_query_enables_read_only_during_login(
    document_navigation: bool,
) -> None:
    origin = "https://shop.example.invalid"
    destination = origin + "/merchant/app?unexpected=private"
    page = Mock(url=destination)
    page.main_frame.url = destination
    capture = Capture(page, origin + "/merchant-login")
    capture.signing_in = True
    if document_navigation:
        request = Mock(url=destination, method="GET", frame=page.main_frame)
        route = Mock(request=request)
        capture.route(route)
        route.abort.assert_called_once_with()
        route.fetch.assert_not_called()
        assert capture.rejected_documents == 1
    else:
        capture.on_navigation(page.main_frame)

    assert capture.read_only
    assert capture.stage == "dashboard"
    assert capture.unexpected_path == "/merchant/app"
    post = Mock(request=Mock(url=origin + "/api/login", method="POST"))
    capture.route(post)
    post.abort.assert_called_once_with()
    post.continue_.assert_not_called()


def test_route_exception_aborts_without_printing(capsys) -> None:
    capture = Capture(Mock(), "https://shop.example.invalid")
    intercepted = Mock()
    intercepted.request.url = "https://shop.example.invalid/api"
    intercepted.request.method = "GET"
    intercepted.continue_.side_effect = RuntimeError("synthetic event secret")
    capture.route(intercepted)
    intercepted.abort.assert_called_once_with()
    assert capture.capture_error
    assert capsys.readouterr() == ("", "")
