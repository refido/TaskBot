"""The owner's passphrase: its verifier and the command that makes one (parity I2)."""

import subprocess
import sys
import warnings
from getpass import GetPassWarning
from pathlib import Path

import pytest

from src.api import owner_action_setup
from src.shared.environment import load_environment
from src.shared.owner_passphrase import VARIABLE, Verifier, create
from src.shared.privacy import sanitize_text

ROOT = Path(__file__).resolve().parents[2]
PASSPHRASE = "synthetic owner phrase"
SALT = "000102030405060708090a0b0c0d0e0f"
# Made with another program: openssl kdf ... SCRYPT, n=32768, r=8, p=1, 32 bytes.
HASH = "5bbe9368e295ac2d7dfee461424bcf6f71ed04e39fb45c9b171a307526b2990b"
ACCENTED = "dddc976313269033073ef55d2adc58477dc314280c59427e6089300239022e84"
KNOWN = f"scrypt$32768$8$1${SALT}${HASH}"


# --- Verifier ----------------------------------------------------------------------------


def test_verifier_of_another_program_accepts_only_its_passphrase():
    verifier = Verifier.parse(KNOWN)

    assert verifier.accepts(PASSPHRASE)
    for other in ("", PASSPHRASE + " ", PASSPHRASE.upper(), "synthetic owner phrasf"):
        assert not verifier.accepts(other)
    # Who can read `.env` still does not know the passphrase.
    assert not verifier.accepts(KNOWN)
    assert not verifier.accepts(HASH)


def test_two_ways_to_type_the_same_accent_are_one_passphrase():
    verifier = Verifier.parse(f"scrypt$32768$8$1${SALT}${ACCENTED}")

    assert verifier.accepts("sandi rahasia k\u00e9las")
    assert verifier.accepts("sandi rahasia ke\u0301las")


def test_text_that_is_no_unicode_is_a_wrong_passphrase_and_no_error():
    assert not Verifier.parse(KNOWN).accepts("\ud800" * 12)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "1",
        PASSPHRASE,
        f"scrypt$16384$8$1${SALT}${HASH}",  # Weaker.
        f"scrypt$32768$4$1${SALT}${HASH}",
        f"scrypt$1073741824$8$1${SALT}${HASH}",  # Needs a terabyte.
        f"scrypt$32768$8$1${SALT[:-2]}${HASH}",  # Short salt.
        f"scrypt$32768$8$1${SALT}${HASH[:-2]}",  # Short hash.
        f"scrypt$32768$8$1${SALT}${HASH}\n",
        f"scrypt$32768$8$1${SALT}${HASH}$",
        f"scrypt$32768$8$1$${HASH}",
        f"scrypt$32768$8$1${SALT}${'g' * 64}",
        f"pbkdf2$32768$8$1${SALT}${HASH}",
    ],
)
def test_weak_or_malformed_verifier_is_refused_without_showing_it(value):
    with pytest.raises(ValueError, match=VARIABLE) as refused:
        Verifier.parse(value)

    text = str(refused.value)
    assert refused.value.__cause__ is None
    for secret in (SALT, HASH, PASSPHRASE):
        assert secret not in text


def test_verifier_does_not_show_its_hash():
    text = repr(Verifier.parse(KNOWN))

    assert SALT not in text
    assert HASH not in text
    # Not even a log of the whole environment shows it.
    assert KNOWN not in sanitize_text(f"started with {KNOWN}")


def test_every_new_verifier_has_its_own_salt():
    first, second = create(PASSPHRASE), create(PASSPHRASE)

    assert first != second
    assert Verifier.parse(first).accepts(PASSPHRASE)
    assert Verifier.parse(second).accepts(PASSPHRASE)
    assert not Verifier.parse(first).accepts("another synthetic phrase")


# --- Setup command -----------------------------------------------------------------------


def _answers(monkeypatch, *typed):
    prompts, answers = [], iter(typed)

    def ask(prompt):
        prompts.append(prompt)
        return next(answers)

    monkeypatch.setattr(owner_action_setup, "getpass", ask)
    return prompts


def test_setup_prints_one_line_that_the_api_can_read_from_a_dotenv_file(
    monkeypatch, capsys, tmp_path
):
    prompts = _answers(monkeypatch, PASSPHRASE, PASSPHRASE)

    assert owner_action_setup.main() == 0

    out, err = capsys.readouterr()
    assert len(prompts) == 2
    assert out.count("\n") == 1
    assert out.startswith(f"{VARIABLE}=scrypt$32768$8$1$")
    assert PASSPHRASE not in out + err + "".join(prompts)
    dotenv = tmp_path / "synthetic.env"
    dotenv.write_text(f"BEFORE=1\n{out}AFTER=2\n", encoding="utf-8")
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    for name in ("BEFORE", "AFTER", VARIABLE):
        monkeypatch.delenv(name, raising=False)
    # The loader also exports what it reads. `setenv` makes pytest take it back.
    with monkeypatch.context() as patch:
        for name in ("BEFORE", "AFTER", VARIABLE):
            patch.setenv(name, "")
            patch.delenv(name)
        read = load_environment(dotenv_path=dotenv)
    assert (read["BEFORE"], read["AFTER"]) == ("1", "2")
    assert Verifier.parse(read[VARIABLE]).accepts(PASSPHRASE)


@pytest.mark.parametrize(
    ("typed", "reason"),
    [
        (("elevenchars", "elevenchars"), "at least 12"),
        ((PASSPHRASE, "synthetic owner phrasf"), "not the same"),
        ((" " * 14, " " * 14), "space"),
        ((f"{PASSPHRASE} ", f"{PASSPHRASE} "), "space"),
        (("synthetic\towner phrase",) * 2, "cannot be typed"),
        (("synthetic owner \x16phrase",) * 2, "cannot be typed"),
        (("x" * 1025,) * 2, "at most 1024"),
    ],
)
def test_setup_refuses_an_unusable_passphrase_and_prints_no_verifier(
    monkeypatch, capsys, typed, reason
):
    _answers(monkeypatch, *typed)

    assert owner_action_setup.main() != 0

    out, err = capsys.readouterr()
    assert out == ""
    assert reason in err
    assert "scrypt$" not in err
    for secret in typed:
        assert secret.strip() == "" or secret not in err


def test_setup_stops_when_the_terminal_would_show_the_passphrase(monkeypatch, capsys):
    def visible(_prompt):
        warnings.warn("Can not control echo on the terminal.", GetPassWarning)
        return PASSPHRASE

    monkeypatch.setattr(owner_action_setup, "getpass", visible)

    assert owner_action_setup.main() != 0

    out, err = capsys.readouterr()
    assert out == ""
    assert "hide" in err


@pytest.mark.parametrize("stop", [KeyboardInterrupt, EOFError])
def test_setup_can_be_left_without_an_error_report(monkeypatch, capsys, stop):
    def leave(_prompt):
        raise stop

    monkeypatch.setattr(owner_action_setup, "getpass", leave)

    assert owner_action_setup.main() != 0
    assert capsys.readouterr().out == ""


def test_setup_command_takes_no_passphrase_from_its_arguments():
    result = subprocess.run(
        [sys.executable, "-m", "src.api.owner_action_setup", PASSPHRASE],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        stdin=subprocess.DEVNULL,
        timeout=60,
    )

    assert result.returncode == 2
    assert result.stdout == ""
    assert PASSPHRASE not in result.stderr
