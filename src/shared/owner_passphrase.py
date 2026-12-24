"""The owner's passphrase for actions that sign in to the shop (parity I2, Parity Q14).

`.env` holds only a verifier, a salted scrypt hash. `src/api/owner_action_setup.py` makes
it; the API process checks a passphrase against it. The passphrase itself is never stored,
logged or put in an error, and a message about a verifier never shows its value.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import unicodedata
from dataclasses import dataclass, field

from src.shared.privacy import register_private_values

VARIABLE = "TASKBOT_OWNER_ACTION_VERIFIER"
MIN_LENGTH = 12
MAX_LENGTH = 1024
# The only accepted cost. A weaker verifier is easier to guess, and a larger one could take
# the memory of the whole computer.
_N, _R, _P = 2**15, 8, 1
_MAX_MEMORY = 64 * 1024 * 1024
_FORM = re.compile(rf"scrypt\${_N}\${_R}\${_P}\$([0-9a-f]{{32}})\$([0-9a-f]{{64}})")


def _hash(passphrase: str, salt: bytes) -> bytes:
    # One accented letter can arrive in two forms, depending on the keyboard and program.
    text = unicodedata.normalize("NFC", passphrase)
    return hashlib.scrypt(
        text.encode("utf-8", errors="surrogatepass"),
        salt=salt,
        n=_N,
        r=_R,
        p=_P,
        maxmem=_MAX_MEMORY,
        dklen=32,
    )


@dataclass(frozen=True, slots=True)
class Verifier:
    _salt: bytes = field(repr=False)
    _digest: bytes = field(repr=False)

    @classmethod
    def parse(cls, value: str) -> Verifier:
        found = _FORM.fullmatch(value)
        if found is None:
            raise ValueError(
                f"{VARIABLE} is not a verifier that TaskBot made. Create one with: "
                "uv run --locked python -m src.api.owner_action_setup"
            )
        register_private_values(value)
        return cls(bytes.fromhex(found[1]), bytes.fromhex(found[2]))

    def accepts(self, passphrase: str) -> bool:
        """Whether this is the passphrase. Takes about 0.1 second and 32 MiB."""
        return hmac.compare_digest(_hash(passphrase, self._salt), self._digest)


def unusable(passphrase: str) -> str | None:
    """Why the owner cannot use this as a new passphrase, or None."""
    if len(passphrase) < MIN_LENGTH:
        return f"The passphrase needs at least {MIN_LENGTH} characters."
    if len(passphrase) > MAX_LENGTH:
        return f"The passphrase may have at most {MAX_LENGTH} characters."
    if passphrase != passphrase.strip():
        return "The passphrase may not start or end with a space."
    if any(unicodedata.category(character)[0] == "C" for character in passphrase):
        return "The passphrase has a character that cannot be typed in the GUI."
    return None


def create(passphrase: str) -> str:
    """A new verifier for `.env`, with a salt of its own."""
    salt = secrets.token_bytes(16)
    digest = _hash(passphrase, salt)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"
