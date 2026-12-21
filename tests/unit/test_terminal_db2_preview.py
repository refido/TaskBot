"""Terminal client commands for the DB2 preview (parity P9, Parity Q21), with a fake transport.

Every value is synthetic; no server or database is contacted.
"""

from __future__ import annotations

import io
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from src.api.terminal_client import Reply
from src.api.terminal_commands import Console, run

TOKEN = "unit-token-" + "t" * 40
OPERATOR = "/v1/operators/operator_01"
COMPARISON = "3fa85f64-5717-4562-b3fc-2c963f66afa6"
FULL = "9999000000000042"


@dataclass
class Sent:
    method: str
    path: str
    body: bytes | None


@dataclass
class Fake:
    reply: Reply = field(default_factory=lambda: Reply(200, {}, b"{}"))
    sent: list[Sent] = field(default_factory=list)

    def send(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes | None
    ) -> Reply:
        assert headers["Authorization"] == f"Bearer {TOKEN}"
        self.sent.append(Sent(method, path, body))
        return self.reply


def invoke(
    tmp_path: Path, fake: Fake, *argv: str, stdin: str = ""
) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    console = Console(
        stdout=out,
        stderr=err,
        stdin=io.StringIO(stdin),
        prompt_secret=lambda _: pytest.fail("no prompt expected"),
        confirm=lambda _: pytest.fail("no confirmation expected"),
    )
    code = run(
        ["--origin", "http://127.0.0.1:9", *argv],
        environ={"TASKBOT_API_TOKEN": TOKEN},
        console=console,
        transport_factory=lambda _origin: fake,
        state_directory=tmp_path / "state",
    )
    return code, out.getvalue(), err.getvalue()


def test_inside_list_sends_the_documented_query(tmp_path: Path) -> None:
    fake = Fake()
    code, _, _ = invoke(
        tmp_path,
        fake,
        "customers",
        "db2",
        "operator_01",
        "--first-processing-day",
        "--limit",
        "200",
        "--offset",
        "400",
    )
    assert code == 0
    (sent,) = fake.sent
    assert sent.method == "GET"
    path, _, query = sent.path.partition("?")
    assert path == f"{OPERATOR}/db2-preview"
    assert sorted(query.split("&")) == [
        "area=inside",
        "first_processing_day=true",
        "limit=200",
        "offset=400",
    ]


def test_outside_list_sends_the_gate_inputs(tmp_path: Path) -> None:
    fake = Fake()
    code, _, _ = invoke(
        tmp_path,
        fake,
        "customers",
        "db2",
        "operator_01",
        "--area",
        "outside",
        "--inside-sales",
        "20",
        "--outside-sales",
        "3",
        "--outside-state",
        "open",
    )
    assert code == 0
    query = fake.sent[0].path.partition("?")[2].split("&")
    assert {
        "area=outside",
        "inside_sales=20",
        "outside_sales=3",
        "outside_state=open",
    } <= set(query)


@pytest.mark.parametrize(
    "arguments",
    [
        ["--area", "outside"],
        ["--area", "outside", "--inside-sales", "1", "--outside-sales", "2"],
        ["--inside-sales", "1"],
        ["--outside-state", "open"],
    ],
)
def test_outside_inputs_are_required_outside_and_refused_inside(
    tmp_path: Path, arguments: list[str]
) -> None:
    fake = Fake()
    code, _, err = invoke(tmp_path, fake, "customers", "db2", "operator_01", *arguments)
    assert code == 2
    assert fake.sent == []
    assert "outside" in err


def test_manual_list_comes_from_stdin_into_the_body_only(tmp_path: Path) -> None:
    fake = Fake(Reply(200, {}, json.dumps({"manual_entries": 2}).encode()))
    code, out, err = invoke(
        tmp_path,
        fake,
        "customers",
        "db2-manual",
        "operator_01",
        "--numbers",
        "-",
        stdin=f"{FULL}\n9999000000000043\n",
    )
    assert code == 0
    (sent,) = fake.sent
    assert (sent.method, sent.path) == (
        "POST",
        f"{OPERATOR}/db2-preview/manual-comparison",
    )
    assert json.loads(sent.body or b"") == {
        "area": "inside",
        "customer_numbers": f"{FULL},9999000000000043",
    }
    assert FULL not in out + err
    assert FULL not in sent.path


def test_manual_list_is_never_an_argument(tmp_path: Path) -> None:
    fake = Fake()
    code, _, err = invoke(
        tmp_path,
        fake,
        "customers",
        "db2-manual",
        "operator_01",
        "--numbers",
        "-",
        "--customer-numbers",
        FULL,
    )
    assert code == 2
    assert fake.sent == []
    assert FULL not in err


def test_day_comparison_open_close_and_discard(tmp_path: Path) -> None:
    fake = Fake()
    assert invoke(tmp_path, fake, "customers", "db2-day-open", "operator_01")[0] == 0
    assert (
        invoke(
            tmp_path,
            fake,
            "customers",
            "db2-day-close",
            COMPARISON,
            "--inside-sales",
            "9",
            "--outside-sales",
            "1",
            "--outside-state",
            "closed",
        )[0]
        == 0
    )
    assert invoke(tmp_path, fake, "customers", "db2-day-close", COMPARISON)[0] == 0
    fake.reply = Reply(204, {}, b"")
    assert invoke(tmp_path, fake, "customers", "db2-day-discard", COMPARISON)[0] == 0
    assert [(s.method, s.path) for s in fake.sent] == [
        ("POST", f"{OPERATOR}/db2-preview/day-comparisons"),
        ("POST", f"/v1/db2-preview/day-comparisons/{COMPARISON}/close"),
        ("POST", f"/v1/db2-preview/day-comparisons/{COMPARISON}/close"),
        ("DELETE", f"/v1/db2-preview/day-comparisons/{COMPARISON}"),
    ]
    assert json.loads(fake.sent[1].body or b"") == {
        "inside_sales": 9,
        "outside_sales": 1,
        "outside_state": "closed",
    }
    assert json.loads(fake.sent[2].body or b"") == {}


def test_a_closed_switch_shows_the_api_refusal(tmp_path: Path) -> None:
    body = {"error": {"code": "not_found", "message": "Not Found", "items": []}}
    fake = Fake(Reply(404, {}, json.dumps(body).encode()))
    code, _, err = invoke(tmp_path, fake, "customers", "db2", "operator_01")
    assert code == 3
    assert "404 not_found" in err


@pytest.mark.parametrize(
    "arguments",
    [
        ["db2", "operator_01"],
        ["db2-manual", "operator_01", "--numbers", "-"],
        ["db2-day-open", "operator_01"],
        ["db2-day-close", COMPARISON],
        ["db2-day-discard", COMPARISON],
    ],
)
def test_a_closed_switch_names_the_switch(tmp_path: Path, arguments: list[str]) -> None:
    body = {"error": {"code": "not_found", "message": "Not Found", "items": []}}
    fake = Fake(Reply(404, {}, json.dumps(body).encode()))
    code, _, err = invoke(tmp_path, fake, "customers", *arguments, stdin=FULL)
    assert code == 3
    assert "TASKBOT_API_DB2_PREVIEW=1" in err


@pytest.mark.parametrize(
    ("status", "code"),
    [(404, "operator_not_found"), (404, "comparison_not_found"), (503, "not_found")],
)
def test_other_refusals_do_not_blame_the_switch(
    tmp_path: Path, status: int, code: str
) -> None:
    body = {"error": {"code": code, "message": "Synthetic.", "items": []}}
    fake = Fake(Reply(status, {}, json.dumps(body).encode()))
    _, _, err = invoke(tmp_path, fake, "customers", "db2", "operator_01")
    assert "TASKBOT_API_DB2_PREVIEW" not in err


def test_list_output_masks_full_numbers_by_default(tmp_path: Path) -> None:
    body = {"rows": [{"nik": FULL, "position": 1}]}
    fake = Fake(Reply(200, {}, json.dumps(body).encode()))
    _, out, _ = invoke(tmp_path, fake, "customers", "db2", "operator_01")
    assert FULL not in out
    assert "999900****000042" in out
