"""The API process's bootstrap settings from `.env`: `ApiSettings`.

`TASKBOT_API_HOST` must be a loopback address: the API serves the owner's GUI on this
machine only (Structure Q7). `TASKBOT_API_TOKEN` is the GUI's bearer token.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from src.shared.environment import load_environment
from src.shared.privacy import register_private_values

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MIN_TOKEN_LENGTH = 32


@dataclass(frozen=True, slots=True)
class ApiSettings:
    host: str
    port: int
    token: str
    docs_enabled: bool

    @classmethod
    def from_env(
        cls, environ: Mapping[str, str] | None = None, *, load_env_file: bool = True
    ) -> ApiSettings:
        source = load_environment(environ, load_env_file=load_env_file)
        host = source.get("TASKBOT_API_HOST", "").strip() or "127.0.0.1"
        if host not in LOOPBACK_HOSTS:
            raise ValueError(
                "TASKBOT_API_HOST must be a loopback address (127.0.0.1, localhost or ::1)."
            )
        raw_port = source.get("TASKBOT_API_PORT", "").strip() or "8765"
        if not raw_port.isdigit() or not 1 <= int(raw_port) <= 65535:
            raise ValueError("TASKBOT_API_PORT must be a port number.")
        token = source.get("TASKBOT_API_TOKEN", "").strip()
        if len(token) < MIN_TOKEN_LENGTH:
            state = "is empty" if not token else f"has only {len(token)} characters"
            raise ValueError(
                f"TASKBOT_API_TOKEN in .env {state}; it needs at least "
                f"{MIN_TOKEN_LENGTH}. Create one with: uv run --locked python -c "
                '"import secrets; print(secrets.token_urlsafe(32))"'
            )
        register_private_values(token)
        docs = source.get("TASKBOT_API_DOCS", "").strip().casefold() or "1"
        if docs not in {"0", "1", "true", "false"}:
            raise ValueError("TASKBOT_API_DOCS must be 1, 0, TRUE or FALSE.")
        return cls(host, int(raw_port), token, docs in {"1", "true"})
