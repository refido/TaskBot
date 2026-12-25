"""The arithmetic behind the reported numbers. The measurements themselves run by hand."""

import subprocess
import sys

from deployment_measurements import DAY, customers, summarize
from limited_logins import OPERATORS
from memory_watch import Group, Usage, watching

BLOCK = 64 * 1024**2


def usage(name: str, private: int, working_set: int = 0) -> Usage:
    return Usage(name, working_set, private, private, working_set, 0)


def test_summary_has_median_and_range_of_shared_numbers_only() -> None:
    rows = [
        {"ms": 30, "memory": {"mib": 5.0}, "note": "a", "only_here": 1},
        {"ms": 10, "memory": {"mib": 7.0}, "note": "b"},
        {"ms": 20, "memory": {"mib": 9.0}, "note": "c"},
    ]
    assert summarize(rows) == {
        "ms": {"median": 20, "lowest": 10, "highest": 30, "runs": 3},
        "memory": {"mib": {"median": 7, "lowest": 5, "highest": 9, "runs": 3}},
    }


def test_group_keeps_the_highest_sum_of_one_moment() -> None:
    group = Group()
    group.look({1: usage("a", 10 * 1024**2), 2: usage("a", 0)}, 0.0)
    group.look({1: usage("a", 0), 2: usage("b", 12 * 1024**2)}, 0.1)
    group.look({1: usage("a", 4 * 1024**2)}, 1.2)
    # Not 22: the two peaks were never there at the same time.
    assert group.result()["private_mib"] == 12.0
    assert group.result()["processes"] == 2
    assert group.result()["private_by_program_at_its_peak"] == {
        "a": {"processes": 1, "private_mib": 0.0},
        "b": {"processes": 1, "private_mib": 12.0},
    }
    assert group.course == [(0.0, 10.0), (1.2, 4.0)]


def test_watch_sees_memory_that_a_child_soon_gives_back() -> None:
    code = (
        "import os, sys, time\n"
        "print(os.getpid(), flush=True); sys.stdin.readline()\n"
        f"block = bytearray({BLOCK}); time.sleep(0.5); del block\n"
        "print('done', flush=True); sys.stdin.readline()\n"
    )
    with subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as child:
        assert child.stdin and child.stdout
        # Not `child.pid`: in a virtual environment that is only a launcher.
        python = int(child.stdout.readline())
        with watching(lambda found: {"python": {python: found[python]}}) as watch:
            child.stdin.write("\n")
            child.stdin.flush()
            assert child.stdout.readline() == "done\n"
        child.communicate("\n")
    group = watch.groups["python"]
    assert group.peak["private"] - group.course[0][1] * 1024**2 >= 0.95 * BLOCK


def test_measured_customers_are_never_used_twice() -> None:
    groups = [
        number
        for operator in OPERATORS
        for first, count in ((0, 40), (1000, DAY), (2000, 4))
        for number in customers(operator, first, count)
    ]
    assert len(set(groups)) == len(groups)
    assert {len(number) for number in groups} == {16}
