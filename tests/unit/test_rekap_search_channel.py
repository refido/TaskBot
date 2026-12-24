"""The private way of a searched customer number, with real pipes (parity P11, DEC-065).

Every number is synthetic. Each test has a pipe name of its own, so no worker on this PC is
ever asked.
"""

import ctypes
import subprocess
import sys
import threading
import time
import uuid
from datetime import timedelta
from multiprocessing.connection import Client

import pytest

from src.controllers import rekap_search_channel
from src.controllers.rekap_search_channel import (
    SearchChannel,
    SearchChannelError,
    SearchNumbers,
    channel_address,
)
from src.database.quota_delivery.recovery_reader import JournalLocation

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="named pipes")
FIRST, SECOND = "9900000000000001", "9900000000000002"
JOB, OTHER = uuid.uuid4(), uuid.uuid4()
LIFETIME = timedelta(minutes=5)


@pytest.fixture
def address(tmp_path):
    return channel_address(
        JournalLocation(tmp_path, "db.example.invalid", 1, str(uuid.uuid4()))
    )


@pytest.fixture
def numbers(address):
    kept = SearchNumbers(LIFETIME)
    with kept.receiving(address):
        yield kept


def test_a_number_reaches_its_own_job_once(address, numbers):
    channel = SearchChannel(address)
    channel.check()

    channel.send(JOB, FIRST)

    assert numbers.take(OTHER) is None
    assert numbers.take(JOB) == FIRST
    assert numbers.take(JOB) is None


def holds(numbers, number):
    """Whether the worker's memory still has the number anywhere in the object."""
    return number in repr(vars(numbers))


def raw(address):
    """Another program of the same account that knows the name of the pipe."""
    return Client(address, "AF_PIPE")


def test_without_a_worker_the_api_learns_so_at_once_and_says_no_number(address):
    channel = SearchChannel(address)

    with pytest.raises(SearchChannelError):
        channel.check()
    with pytest.raises(SearchChannelError) as refused:
        channel.send(JOB, FIRST)

    assert FIRST not in repr(refused.value.args)


def test_after_the_worker_stopped_listening_nobody_answers(address):
    numbers = SearchNumbers(LIFETIME)
    before = threading.active_count()
    with numbers.receiving(address):
        SearchChannel(address).check()

    assert threading.active_count() == before
    with pytest.raises(SearchChannelError):
        SearchChannel(address).check()
    with numbers.receiving(address):  # The name is free again.
        SearchChannel(address).check()


def test_the_first_number_of_a_job_is_never_replaced(address, numbers):
    channel = SearchChannel(address)
    channel.send(JOB, FIRST)

    with pytest.raises(SearchChannelError):
        channel.send(JOB, SECOND)

    assert not holds(numbers, SECOND)
    assert numbers.take(JOB) == FIRST


def test_a_new_job_ends_the_number_of_a_request_that_was_never_stored(address, numbers):
    channel = SearchChannel(address)
    channel.send(OTHER, FIRST)

    channel.send(JOB, SECOND)

    assert not holds(numbers, FIRST)
    assert numbers.take(OTHER) is None
    assert numbers.take(JOB) == SECOND


def test_a_number_that_nobody_takes_is_forgotten_when_its_job_can_no_longer_start(
    address,
):
    numbers = SearchNumbers(timedelta(seconds=1))
    with numbers.receiving(address):
        SearchChannel(address).send(JOB, FIRST)
        assert holds(numbers, FIRST)
        deadline = time.monotonic() + 10
        while holds(numbers, FIRST) and time.monotonic() < deadline:
            time.sleep(0.05)

        assert not holds(numbers, FIRST)
        assert numbers.take(JOB) is None


def test_a_worker_that_always_answers_somebody_forgets_an_old_number_too(address):
    numbers = SearchNumbers(timedelta(seconds=1))
    with numbers.receiving(address):
        channel = SearchChannel(address)
        channel.send(JOB, FIRST)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            channel.check()

        assert not holds(numbers, FIRST)


def test_a_worker_that_stops_forgets_the_number(address):
    numbers = SearchNumbers(LIFETIME)
    with numbers.receiving(address):
        SearchChannel(address).send(JOB, FIRST)

    assert not holds(numbers, FIRST)


def test_an_old_number_is_not_given_away_either(address):
    numbers = SearchNumbers(timedelta(0))
    with numbers.receiving(address):
        SearchChannel(address).send(JOB, FIRST)

        assert numbers.take(JOB) is None


@pytest.mark.parametrize(
    "message",
    [
        b"",
        b"1",
        JOB.bytes,
        JOB.bytes + b"990000000000001",
        JOB.bytes + b"99000000000000011",
        JOB.bytes + b"990000000000000a",
        JOB.bytes + "９900000000001".encode(),
        b"x" * 5000,
    ],
    ids=[
        "nothing",
        "answer",
        "no number",
        "15",
        "17",
        "letter",
        "other digits",
        "long",
    ],
)
def test_anything_else_is_not_kept_and_does_not_end_the_listening(
    address, numbers, message
):
    with raw(address) as other, pytest.raises((EOFError, OSError)):
        other.send_bytes(message)
        other.poll(10)
        pytest.fail(f"An answer came: {other.recv_bytes()!r}")

    assert numbers.take(JOB) is None
    SearchChannel(address).send(JOB, FIRST)
    assert numbers.take(JOB) == FIRST


def test_a_caller_that_leaves_or_says_nothing_only_costs_a_moment(address, numbers):
    for _ in range(20):
        raw(address).close()
    with raw(address):
        SearchChannel(address).send(JOB, FIRST)

    assert numbers.take(JOB) == FIRST


def test_many_requests_in_a_row_always_find_the_worker(address, numbers):
    channel = SearchChannel(address)
    for _ in range(100):
        job_id = uuid.uuid4()
        channel.check()
        channel.send(job_id, FIRST)
        assert numbers.take(job_id) == FIRST


# --- Who can use the pipe ----------------------------------------------------------------


def opens_for_a_stranger(address):
    """Open the pipe as Windows' anonymous account, which is not the owner's."""
    import _winapi

    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentThread.restype = ctypes.c_void_p
    assert security.ImpersonateAnonymousToken(
        ctypes.c_void_p(kernel.GetCurrentThread())
    )
    try:
        handle = _winapi.CreateFile(address, _winapi.GENERIC_READ, 0, 0, 3, 0, 0)
    except PermissionError:
        return False
    finally:
        assert security.RevertToSelf()
    _winapi.CloseHandle(handle)
    return True


def test_no_other_account_can_open_the_pipe(address, numbers):
    from multiprocessing.connection import Listener

    # Without rules of its own a pipe is open to everybody who knows its name.
    usual = address + "-usual"
    with Listener(usual, "AF_PIPE"):
        assert opens_for_a_stranger(usual)

    assert not opens_for_a_stranger(address)
    SearchChannel(address).check()


def rules_of(address):
    """Who may do what with the pipe, in the words of Windows (SDDL)."""
    import _winapi

    security = ctypes.WinDLL("advapi32", use_last_error=True)
    handle = _winapi.CreateFile(address, 0x20000, 0, 0, 3, 0, 0)  # READ_CONTROL
    descriptor, text = ctypes.c_void_p(), ctypes.c_wchar_p()
    try:
        assert not security.GetSecurityInfo(
            ctypes.c_void_p(handle),
            6,  # SE_KERNEL_OBJECT
            4,  # DACL_SECURITY_INFORMATION
            None,
            None,
            None,
            None,
            ctypes.byref(descriptor),
        )
        convert = security.ConvertSecurityDescriptorToStringSecurityDescriptorW
        assert convert(descriptor, 1, 4, ctypes.byref(text), None)
        return text.value
    finally:
        _winapi.CloseHandle(handle)


def test_only_the_owners_account_has_a_right_to_the_pipe(address, numbers):
    answer = subprocess.run(
        ["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, check=True
    )
    owner = answer.stdout.decode(errors="replace").strip().rsplit('"', 2)[1]
    assert owner.startswith("S-1-5-21-")

    # Protected, so nothing is inherited, and one rule: full access for the owner.
    assert rules_of(address) == f"D:P(A;;FA;;;{owner})"


def test_the_number_is_not_sent_into_a_pipe_of_another_account(address, monkeypatch):
    """Whoever takes the name first cannot also be the owner's account."""
    from multiprocessing.connection import Listener

    got = []

    def listen(listener):
        with listener.accept() as connection:
            try:
                got.append(connection.recv_bytes())
                connection.send_bytes(b"1")
            except EOFError:
                got.append(None)

    # Windows' own files belong to another account, and the pipe of a test never does.
    with open(r"C:\Windows\System32\kernel32.dll", "rb") as foreign:
        import msvcrt

        handle = msvcrt.get_osfhandle(foreign.fileno())
        assert not rekap_search_channel._is_mine(handle)
        mine = rekap_search_channel._is_mine
        monkeypatch.setattr(rekap_search_channel, "_is_mine", lambda _: mine(handle))
        with Listener(address, "AF_PIPE") as listener:
            thread = threading.Thread(target=listen, args=(listener,))
            thread.start()
            with pytest.raises(SearchChannelError):
                SearchChannel(address).send(JOB, FIRST)
            thread.join(10)

    assert got == [None]


def test_a_taken_name_turns_the_search_off_and_nothing_else(address, capsys):
    from multiprocessing.connection import Listener

    numbers = SearchNumbers(LIFETIME)
    with Listener(address, "AF_PIPE"), numbers.receiving(address):
        assert numbers.take(JOB) is None

    said = capsys.readouterr().err
    assert "search" in said and address not in said


def test_a_fault_while_it_listens_ends_the_search_and_not_the_worker(
    address, monkeypatch, capsys
):
    numbers = SearchNumbers(LIFETIME)
    made = rekap_search_channel._instance

    def fails_later(address, *, first):
        if not first:
            raise PermissionError(5, "sentinel")
        return made(address, first=first)

    monkeypatch.setattr(rekap_search_channel, "_instance", fails_later)
    with numbers.receiving(address):
        for _ in range(2):
            with pytest.raises(SearchChannelError):
                SearchChannel(address).check()

    said = capsys.readouterr().err
    assert "PermissionError" in said and "sentinel" not in said


def test_when_the_listening_fails_nobody_keeps_the_number_any_longer(
    address, monkeypatch, capsys
):
    """Only the listener throws an old number away, so it goes when the listener does."""
    numbers = SearchNumbers(LIFETIME)
    made = rekap_search_channel._instance
    calls = []

    def fails_for_the_second_caller(address, *, first):
        calls.append(first)
        if len(calls) == 3:
            raise PermissionError(5, "sentinel")
        return made(address, first=first)

    monkeypatch.setattr(rekap_search_channel, "_instance", fails_for_the_second_caller)
    with numbers.receiving(address):
        SearchChannel(address).send(JOB, FIRST)
        assert holds(numbers, FIRST)
        with pytest.raises(SearchChannelError):
            SearchChannel(address).check()
        deadline = time.monotonic() + 10
        while holds(numbers, FIRST) and time.monotonic() < deadline:
            time.sleep(0.05)

        assert not holds(numbers, FIRST)
        assert numbers.take(JOB) is None

    assert FIRST not in capsys.readouterr().err


def test_two_databases_never_share_a_pipe_and_one_database_always_does(tmp_path):
    def named(host="db.example.invalid", port=1, database="one"):
        return channel_address(JournalLocation(tmp_path, host, port, database))

    assert named() == named(host="DB.example.invalid")
    others = {named(host="other.invalid"), named(port=2), named(database="two")}
    assert len(others | {named()}) == 4
    assert "one" not in named()
