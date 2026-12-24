"""HTTP transport for the terminal API client (parity P1, G01): `ApiClient`.

The client talks only to the operator API on this machine. `parse_origin` accepts a
literal loopback address (`127.0.0.1` or `[::1]`) with an explicit port and nothing else,
so a typo or a hostile hosts file cannot send the bearer token elsewhere.
`UrllibTransport` ignores proxy variables and refuses every redirect for the same reason.

Idempotent writes carry an `Idempotency-Key`. `ReplayStore` keeps, per key, only a
SHA-256 of the method, path and body (never the body text) under
`%LOCALAPPDATA%\\TaskBot\\api-client`, so a resend after an uncertain reply can prove it
repeats the same request.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import secrets
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from email.message import Message
from pathlib import Path
from typing import IO, Any, NoReturn, Protocol

LITERAL_LOOPBACK = frozenset({"127.0.0.1", "::1"})
REPLAY_FILE = "replay-keys.json"
REPLAY_LIMIT = 500


class OriginError(ValueError):
    """The origin is not a literal loopback HTTP origin."""


class TransportError(Exception):
    """No usable HTTP reply."""


class UnavailableError(TransportError):
    """The API could not be reached; the request was not delivered."""


class NoReplyError(TransportError):
    """The request may have been delivered, but no reply arrived."""


class InvalidRequestError(TransportError):
    """The request could not be built (for example an invalid header); nothing was sent."""


class RedirectRefusedError(TransportError):
    """The API answered with a redirect, which the client never follows."""


def parse_origin(text: str) -> str:
    """Return `http://127.0.0.1:<port>` or `http://[::1]:<port>`, or raise OriginError."""
    if any(ord(character) < 0x20 or ord(character) == 0x7F for character in text):
        raise OriginError("The origin must not contain control characters.")
    try:
        parts = urllib.parse.urlsplit(text.strip())
        port = parts.port
    except ValueError as exc:
        raise OriginError("The origin is not a valid URL.") from exc
    if parts.scheme != "http":
        raise OriginError("The origin must start with http://.")
    if parts.username is not None or parts.password is not None:
        raise OriginError("The origin must not contain a user name or password.")
    if parts.path not in {"", "/"} or parts.query or parts.fragment:
        raise OriginError("The origin must not contain a path or query.")
    host = parts.hostname
    if host not in LITERAL_LOOPBACK:
        raise OriginError(
            "The origin must be a literal loopback address: 127.0.0.1 or [::1]."
        )
    if port is None or port == 0:
        raise OriginError("The origin needs an explicit port from 1 to 65535.")
    netloc = f"[{host}]:{port}" if host == "::1" else f"{host}:{port}"
    return f"http://{netloc}"


@dataclass(frozen=True, slots=True)
class Reply:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""

    def header(self, name: str) -> str | None:
        return self.headers.get(name.lower())

    def json(self) -> Any:
        return json.loads(self.body) if self.body else None


class Transport(Protocol):
    def send(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes | None
    ) -> Reply: ...


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Message,
        newurl: str,
    ) -> NoReturn:
        raise RedirectRefusedError(f"The API answered {code} with a redirect.")


def _headers(message: Message | None) -> dict[str, str]:
    if message is None:
        return {}
    return {key.lower(): value for key, value in message.items()}


class UrllibTransport:
    """Standard-library HTTP with no proxy and no redirects."""

    def __init__(self, origin: str, *, timeout: float = 30.0) -> None:
        self.origin = parse_origin(origin)
        self.timeout = timeout
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _RefuseRedirects()
        )

    def send(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes | None
    ) -> Reply:
        if not path.startswith("/"):
            raise ValueError("The request path must start with '/'.")
        request = urllib.request.Request(
            self.origin + path, data=body, method=method, headers=dict(headers)
        )
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return Reply(
                    response.status, _headers(response.headers), response.read()
                )
        except urllib.error.HTTPError as exc:
            with exc:
                return Reply(exc.code, _headers(exc.headers), exc.read())
        except urllib.error.URLError as exc:
            # urllib wraps failures while connecting and sending; a refused or timed
            # out connection on loopback means nothing was delivered.
            if isinstance(exc.reason, ConnectionRefusedError | TimeoutError):
                raise UnavailableError("The API is not reachable.") from None
            raise NoReplyError("The connection failed while sending.") from None
        except http.client.HTTPException, OSError:
            raise NoReplyError("The API sent no complete reply.") from None
        except ValueError:
            # http.client refuses a header with a control character and quotes the
            # whole header (the bearer token) in its message; drop that message.
            raise InvalidRequestError("The request could not be built.") from None


TokenSource = Callable[[], str]


class ApiClient:
    """Builds `/v1` requests. Only `/v1/health` goes without the bearer token."""

    def __init__(self, transport: Transport, token: TokenSource) -> None:
        self._transport = transport
        self._token_source = token
        self._token: str | None = None

    def _bearer(self) -> str:
        if self._token is None:
            self._token = self._token_source()
        return f"Bearer {self._token}"

    def call(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, object] | None = None,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Reply:
        sent: dict[str, str] = {"Accept": "application/json"}
        if path != "/v1/health":
            sent["Authorization"] = self._bearer()
        if body is not None:
            sent["Content-Type"] = "application/json"
        sent.update(headers or {})
        return self._transport.send(method, path + encode_query(query), sent, body)


def segment(value: str) -> str:
    """One path segment, quoted so it cannot add path levels."""
    return urllib.parse.quote(value, safe="")


def encode_query(query: Mapping[str, object] | None) -> str:
    pairs: list[tuple[str, str]] = []
    for name, value in (query or {}).items():
        if value is None:
            continue
        values = value if isinstance(value, list | tuple) else [value]
        for item in values:
            text = (
                ("true" if item else "false") if isinstance(item, bool) else str(item)
            )
            pairs.append((name, text))
    return "?" + urllib.parse.urlencode(pairs) if pairs else ""


def encode_body(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def request_digest(method: str, path: str, body: bytes) -> str:
    """SHA-256 of one request; the replay record holds this instead of the body."""
    digest = hashlib.sha256()
    digest.update(method.upper().encode("ascii") + b" " + path.encode("utf-8") + b"\n")
    digest.update(body)
    return digest.hexdigest()


def new_idempotency_key(today: date | None = None) -> str:
    """A fresh key that the output masking leaves whole, so it can be resent as printed.

    The fixed letter splits the random part. Without it a draw of 16 digits is masked
    like a customer number (F772).
    """
    day = today or date.today()
    return f"cli-{day.isoformat()}-{secrets.token_hex(4)}k{secrets.token_hex(4)}"


def default_state_directory(
    environ: Mapping[str, str], *, windows: bool | None = None
) -> Path:
    on_windows = os.name == "nt" if windows is None else windows
    if on_windows:
        base = environ.get("LOCALAPPDATA", "").strip()
        if not base:
            raise OSError("LOCALAPPDATA is not set.")
        return Path(base) / "TaskBot" / "api-client"
    state = environ.get("XDG_STATE_HOME", "").strip()
    root = Path(state) if state else Path.home() / ".local" / "state"
    return root / "taskbot" / "api-client"


class ReplayStore:
    """Idempotency keys and request digests, newest last, at most `REPLAY_LIMIT`."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.path = directory / REPLAY_FILE

    def _load(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return {}
        records = data.get("records") if isinstance(data, dict) else None
        if not isinstance(records, dict):
            return {}
        return {
            key: value
            for key, value in records.items()
            if isinstance(key, str) and isinstance(value, str)
        }

    def lookup(self, key: str) -> str | None:
        return self._load().get(key)

    def remember(self, key: str, digest: str) -> None:
        records = self._load()
        records.pop(key, None)
        records[key] = digest
        kept = dict(list(records.items())[-REPLAY_LIMIT:])
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        payload = json.dumps({"version": 1, "records": kept}, indent=1)
        handle, temporary = tempfile.mkstemp(dir=self.directory, prefix=".replay-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(payload)
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
