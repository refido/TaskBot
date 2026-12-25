"""How much memory a group of processes really uses, one look at all of them at a time.

One question to Windows (`NtQuerySystemInformation`) answers for every process of the PC at
the same moment, so the parts of a sum belong together. Three numbers, because no single one
is right for a tree of processes:

- `working_set`: everything in RAM. DLLs that several processes share count once in each.
- `private`: the part of it that no other process can share. The best number for a sum.
- `commit`: what the processes asked for, in RAM or not.

A `Watch` samples, so its highest sum is a lower bound: something shorter than one look can
be missed. For a single process Windows keeps the exact `peak_working_set` itself.
"""

import ctypes as C
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from ctypes import wintypes as W
from dataclasses import dataclass, field

_PROCESSES = 5  # SystemProcessInformation
_TOO_SMALL = 0xC0000004
_query = C.WinDLL("ntdll").NtQuerySystemInformation
_query.argtypes = [C.c_int, C.c_void_p, W.ULONG, C.POINTER(W.ULONG)]
_query.restype = W.ULONG


class _Process(C.Structure):
    """SYSTEM_PROCESS_INFORMATION of 64-bit Windows, up to the last field used here."""

    _fields_ = [
        ("next", W.ULONG),
        ("threads", W.ULONG),
        ("private_working_set", C.c_longlong),
        ("hard_faults", W.ULONG),
        ("most_threads", W.ULONG),
        ("cycles", C.c_ulonglong),
        ("created", C.c_longlong),
        ("user_time", C.c_longlong),
        ("kernel_time", C.c_longlong),
        ("name_bytes", W.USHORT),
        ("name_room", W.USHORT),
        ("name", C.c_void_p),
        ("priority", W.LONG),
        ("process", C.c_size_t),
        ("parent", C.c_size_t),
        ("handles", W.ULONG),
        ("session", W.ULONG),
        ("key", C.c_size_t),
        ("peak_virtual", C.c_size_t),
        ("virtual", C.c_size_t),
        ("faults", W.ULONG),
        ("peak_working_set", C.c_size_t),
        ("working_set", C.c_size_t),
        ("pools", C.c_size_t * 4),
        ("commit", C.c_size_t),
        ("peak_commit", C.c_size_t),
    ]


@dataclass(frozen=True)
class Usage:
    name: str
    working_set: int
    private: int
    commit: int
    peak_working_set: int
    hard_faults: int  # Pages that had to come from the disk.


def usages() -> dict[int, Usage]:
    """Every process of this PC, all at the same moment."""
    room = 1 << 20
    while True:
        buffer = C.create_string_buffer(room)
        needed = W.ULONG()
        status = _query(_PROCESSES, buffer, room, C.byref(needed))
        if status == 0:
            break
        if status != _TOO_SMALL:
            raise OSError(f"NtQuerySystemInformation answered {status:#x}")
        room = needed.value + (1 << 16)
    found = {}
    offset = 0
    while True:
        entry = _Process.from_buffer(buffer, offset)
        name = C.wstring_at(entry.name, entry.name_bytes // 2) if entry.name else ""
        found[entry.process] = Usage(
            name,
            entry.working_set,
            entry.private_working_set,
            entry.commit,
            entry.peak_working_set,
            entry.hard_faults,
        )
        if not entry.next:
            return found
        offset += entry.next


def total(found: Iterable[Usage]) -> dict[str, int]:
    listed = list(found)
    return {
        "processes": len(listed),
        "working_set": sum(usage.working_set for usage in listed),
        "private": sum(usage.private for usage in listed),
        "commit": sum(usage.commit for usage in listed),
    }


def mebibytes(size: float) -> float:
    return round(size / 1024**2, 1)


def readable(sums: dict[str, int]) -> dict[str, float]:
    """The same sums, in MiB and named so."""
    return {
        name if name == "processes" else f"{name}_mib": (
            value if name == "processes" else mebibytes(value)
        )
        for name, value in sums.items()
    }


@dataclass
class Group:
    """The highest sum of each number, and which programs made it up at that moment."""

    peak: dict[str, int] = field(default_factory=dict)
    programs: dict[str, dict[str, float]] = field(default_factory=dict)
    # About once per second: seconds since the start, and the private memory then.
    course: list[tuple[float, float]] = field(default_factory=list)

    def look(self, found: dict[int, Usage], at: float) -> None:
        sums = total(found.values())
        for number, value in sums.items():
            if value > self.peak.get(number, -1):
                self.peak[number] = value
                if number == "private":
                    self.programs = _by_program(found.values())
        if not self.course or at - self.course[-1][0] >= 1:
            self.course.append((round(at, 1), mebibytes(sums["private"])))

    def result(self) -> dict[str, object]:
        return {
            **readable(self.peak),
            "private_by_program_at_its_peak": self.programs,
        }


def _by_program(found: Iterable[Usage]) -> dict[str, dict[str, float]]:
    programs: dict[str, dict[str, float]] = {}
    for use in found:
        entry = programs.setdefault(use.name, {"processes": 0, "private_mib": 0})
        entry["processes"] += 1
        entry["private_mib"] = round(entry["private_mib"] + use.private / 1024**2, 1)
    return dict(sorted(programs.items()))


@dataclass
class Watch:
    """`pick` sorts the processes of this PC into named groups, and leaves out the rest."""

    pick: Callable[[dict[int, Usage]], dict[str, dict[int, Usage]]]
    groups: dict[str, Group] = field(default_factory=dict)
    looks: int = 0
    longest_gap: float = 0
    _began: float = field(default_factory=time.perf_counter)

    def look(self) -> None:
        at = time.perf_counter() - self._began
        for name, found in self.pick(usages()).items():
            self.groups.setdefault(name, Group()).look(found, at)
        self.looks += 1


@contextmanager
def watching(
    pick: Callable[[dict[int, Usage]], dict[str, dict[int, Usage]]],
    pause: float = 0.025,
) -> Iterator[Watch]:
    """Look again and again until the block ends."""
    watch = Watch(pick)
    stop = threading.Event()
    trouble: list[BaseException] = []

    def repeat() -> None:
        last = time.perf_counter()
        try:
            while not stop.wait(pause):
                watch.look()
                now = time.perf_counter()
                watch.longest_gap = max(watch.longest_gap, now - last)
                last = now
        except BaseException as error:  # noqa: BLE001 - raised again below.
            trouble.append(error)

    watch.look()
    thread = threading.Thread(target=repeat)
    thread.start()
    try:
        yield watch
    finally:
        stop.set()
        thread.join()
    if trouble:
        raise trouble[0]
