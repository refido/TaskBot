"""Encrypt operator credentials for the database: `CredentialCipher` (API Q11).

Emails and PINs are stored as Fernet tokens (AES-128-CBC with HMAC-SHA256, from the
`cryptography` package). The key comes from `TASKBOT_SECRET_KEY` in `.env` and is never
stored in the database. Without the key the stored credentials cannot be recovered, so it
must be backed up with `.env`. Generate one with `python -m src.shared.credential_cipher`.
"""

from __future__ import annotations

from collections.abc import Mapping

from cryptography.fernet import Fernet, InvalidToken

from src.shared.environment import load_environment
from src.shared.privacy import register_private_values

KEY_VERSION = 1


class CredentialCipher:
    def __init__(self, key: str) -> None:
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise ValueError(
                "TASKBOT_SECRET_KEY must be a Fernet key "
                "(python -m src.shared.credential_cipher prints a new one)."
            ) from exc
        register_private_values(key)
        self.key_version = KEY_VERSION

    @classmethod
    def from_env(
        cls, environ: Mapping[str, str] | None = None, *, load_env_file: bool = True
    ) -> CredentialCipher:
        source = load_environment(environ, load_env_file=load_env_file)
        key = source.get("TASKBOT_SECRET_KEY", "").strip()
        if not key:
            raise ValueError("Set TASKBOT_SECRET_KEY to store operator credentials.")
        return cls(key)

    def encrypt(self, value: str) -> bytes:
        return self._fernet.encrypt(value.encode("utf-8"))

    def decrypt(self, token: bytes) -> str:
        try:
            value = self._fernet.decrypt(token).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError(
                "A stored credential cannot be decrypted with TASKBOT_SECRET_KEY."
            ) from exc
        register_private_values(value)
        return value


def generate_key() -> str:
    return Fernet.generate_key().decode("ascii")


if __name__ == "__main__":
    print(generate_key())
