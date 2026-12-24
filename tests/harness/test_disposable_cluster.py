"""What the private server refuses, without starting PostgreSQL."""

from __future__ import annotations

import socket
from collections import Counter
from contextlib import closing
from pathlib import Path

import pytest
from adoption_rehearsal import differences, read_paper
from disposable_cluster import (
    HOST,
    Cluster,
    Refused,
    disposable_cluster,
    require_free_port,
)

DATABASE = "taskbot_quota_test_db3_0123abcd_source"


@pytest.mark.parametrize("port", [5432, 0, 80, 65536])
def test_a_port_that_is_not_for_a_disposable_server_is_refused(port: int) -> None:
    with pytest.raises(Refused):
        require_free_port(port)


def test_a_port_in_use_is_refused_and_a_free_one_is_not() -> None:
    with closing(socket.create_server((HOST, 0))) as other:
        port = other.getsockname()[1]
        with pytest.raises(Refused):
            require_free_port(port)
    require_free_port(port)


@pytest.mark.parametrize("name", ["postgres", "taskbot", DATABASE + "_2", "", "x" * 60])
def test_only_a_listed_test_database_can_be_used(name: str) -> None:
    # `postgres` and `taskbot` are refused although somebody put them on the list.
    listed = frozenset({DATABASE, "postgres", "taskbot"})
    cluster = Cluster(Path("unused"), Path("unused"), 55432, "label", listed, "")
    assert cluster.require_listed(DATABASE) == DATABASE
    with pytest.raises(Refused):
        cluster.require_listed(name)
    with pytest.raises(Refused):
        cluster.connect(name)
    with pytest.raises(Refused):
        cluster.run("psql", name)


def _serve(root: Path, log: Path) -> None:
    with disposable_cluster(
        root,
        Path("no-programs"),
        port=55439,
        label="label",
        databases=frozenset({DATABASE}),
        password="unused",
        log=log,
    ):
        raise AssertionError("A server started")


def test_an_existing_folder_is_never_used_or_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("PGHOST", "PGUSER", "PGPASSWORD", "PGPASSFILE"):
        monkeypatch.delenv(name, raising=False)
    keep = tmp_path / "keep.txt"
    keep.write_text("somebody else's", encoding="utf-8")
    with pytest.raises(FileExistsError):
        _serve(tmp_path, tmp_path / "log")
    assert keep.read_text(encoding="utf-8") == "somebody else's"


@pytest.mark.parametrize("name", ["PGHOSTADDR", "PGSERVICE", "PGOPTIONS"])
def test_an_inherited_postgresql_setting_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(name, "anything")
    with pytest.raises(Refused):
        _serve(tmp_path / "new", tmp_path / "log")
    assert not (tmp_path / "new").exists()


def test_the_comparison_counts_every_row_on_one_side() -> None:
    left = {"a": Counter({"x": 2, "y": 1}), "b": Counter({"z": 1})}
    assert differences(left, {"a": Counter({"y": 1, "x": 2}), "b": Counter("z")}) == {}
    assert differences(left, {"a": Counter({"x": 1, "y": 1}), "b": Counter("w")}) == {
        "a": 1,
        "b": 2,
    }
    assert differences(left, {"a": left["a"], "c": Counter()}) == {"b": -1, "c": -1}


def test_the_tracked_example_gives_the_six_queues() -> None:
    paper = read_paper()
    assert {name: "".join(queue) for name, queue in paper.queues.items()} == {
        "same day": "CEF",
        "ordinary": "CABEF",
        "month start": "CABDEF",
        "later in the month": "CABEFD",
        "restart after C": "ABDEF",
        "outside eligible": "G",
    }
    assert sorted(paper.numbers, key=paper.numbers.__getitem__) == list("ABCDEFG")
