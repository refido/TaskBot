"""Make the verifier of the owner's passphrase for `.env` (parity I2, Parity Q14).

Run it yourself in a terminal: `uv run --locked python -m src.api.owner_action_setup`. It
asks for the passphrase twice without showing it and prints one line for `.env`. It reads
and changes no file. Forgot the passphrase? Run it again and replace the line.
"""

from __future__ import annotations

import argparse
import sys
import warnings
from getpass import GetPassWarning, getpass
from typing import NoReturn

from src.shared.owner_passphrase import MIN_LENGTH, VARIABLE, create, unusable


class _Arguments(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse would repeat the argument, which may be the passphrase.
        self.exit(2, "This command takes no arguments. It asks for the passphrase.\n")


def _refuse(reason: str) -> int:
    print(f"{reason} Nothing was created.", file=sys.stderr)
    return 1


def main() -> int:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            passphrase = getpass(
                f"New owner passphrase, at least {MIN_LENGTH} characters (hidden): "
            )
            reason = unusable(passphrase)
            if reason is not None:
                return _refuse(reason)
            if getpass("The same passphrase again (hidden): ") != passphrase:
                return _refuse("The two passphrases are not the same.")
    except GetPassWarning:
        return _refuse("This terminal cannot hide the passphrase. Use another one.")
    except KeyboardInterrupt, EOFError:
        return _refuse("Stopped.")
    print(f"{VARIABLE}={create(passphrase)}")
    print(
        "Put this one line in .env, replace an older one, and restart the API.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    _Arguments(description=__doc__).parse_args()
    raise SystemExit(main())
