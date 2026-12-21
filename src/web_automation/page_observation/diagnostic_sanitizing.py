"""Scrub text and URLs before interaction diagnostics write them.

The sanitizers remove NIKs, long numbers, tokens, secrets and URL query values even when
normal NIK masking is off. Moved word for word out of `interaction_diagnostics.py` in
Phase R8; that module still provides the three public functions.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

from src.shared.privacy import sanitize_text

_DIAGNOSTIC_NIK_PATTERN = re.compile(r"(?<!\d)(?:\d[\s.-]?){15}\d(?!\d)")

_DIAGNOSTIC_LONG_NUMBER_PATTERN = re.compile(r"(?<!\d)\d{17,}(?!\d)")

_DIAGNOSTIC_JWT_PATTERN = re.compile(
    r"\b[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"
)

_DIAGNOSTIC_SECRET_PATTERN = re.compile(
    r"(?i)\b(pin|password|token|cookie|authorization|secret|session)\b"
    r"\s*[:=]\s*([^\s,;]+)"
)

_DIAGNOSTIC_SECRET_PATH_PATTERN = re.compile(
    r"(?i)(/(?:pin|password|token|cookie|authorization|auth|bearer|secret|"
    r"session|nik|access[_-]?key|api[_-]?key)"
    r"(?:/|=))([^/?#]+)"
)

_DIAGNOSTIC_OPAQUE_PATH_PATTERN = re.compile(r"(?<=/)[A-Za-z0-9_.-]{24,}(?=/|$)")

_URL_IN_TEXT_PATTERN = re.compile(r"https?://[^\s)\]}]+", re.IGNORECASE)


def sanitize_diagnostic_text(value: object) -> str:
    """Scrub diagnostic text even when normal NIK masking is disabled."""
    text = _DIAGNOSTIC_NIK_PATTERN.sub("<redacted-nik>", str(value))
    text = _DIAGNOSTIC_LONG_NUMBER_PATTERN.sub("<redacted-number>", text)
    text = sanitize_text(text)
    text = _DIAGNOSTIC_SECRET_PATTERN.sub(r"\1=<redacted>", text)
    text = _DIAGNOSTIC_JWT_PATTERN.sub("<redacted-token>", text)
    return text


def sanitize_diagnostic_message(value: object) -> str:
    """Scrub free-form errors, including query strings embedded in URLs."""
    text = str(value)
    text = _URL_IN_TEXT_PATTERN.sub(
        lambda match: sanitize_diagnostic_url(match.group(0)),
        text,
    )
    return sanitize_diagnostic_text(text)


def sanitize_diagnostic_url(value: object) -> str:
    """Keep an endpoint useful while removing credentials, query values, and fragments."""
    raw_url = str(value)
    try:
        parsed = urlsplit(raw_url)
    except ValueError:
        return sanitize_diagnostic_text(raw_url.split("?", 1)[0].split("#", 1)[0])

    if parsed.scheme.casefold() not in {"http", "https"}:
        scheme = sanitize_diagnostic_text(parsed.scheme or "unknown")
        return f"{scheme}:<redacted>"

    try:
        hostname = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        hostname = "<invalid-host>"
        port = None
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    netloc = hostname
    if port is not None:
        netloc = f"{netloc}:{port}"

    path = _DIAGNOSTIC_SECRET_PATH_PATTERN.sub(r"\1<redacted>", parsed.path)
    path = _DIAGNOSTIC_OPAQUE_PATH_PATTERN.sub("<redacted-segment>", path)
    path = sanitize_diagnostic_text(path)
    query = "<redacted>" if parsed.query else ""
    return urlunsplit((parsed.scheme, netloc, path, query, ""))
