"""Reserve test-only loopback listeners and validate browser and client origins."""

import socket
from http.server import ThreadingHTTPServer
from typing import cast
from urllib.parse import urlsplit

HOST = "127.0.0.1"
HOSTS = frozenset({HOST, "::1"})
LIVE_PORT = 8765
# Firefox refuses to open these. Windows can give them out from its dynamic range.
BROWSER_BLOCKED_PORTS = frozenset(
    {1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566}
    | set(range(6665, 6670))
    | {6679, 6697, 10080}
)


def check_test_port(port: int) -> None:
    if not 0 <= port <= 65535 or port == LIVE_PORT:
        raise ValueError("Invalid or reserved harness port")


def isolated_port(origin: str) -> int:
    port = urlsplit(origin).port
    if port is None or port in {0, LIVE_PORT} or origin != f"http://{HOST}:{port}":
        raise RuntimeError("Expected an isolated harness loopback origin")
    return port


def bind_loopback(port: int, host: str = HOST) -> socket.socket:
    if host not in HOSTS:
        raise ValueError("Expected a literal loopback address")
    check_test_port(port)
    if port in BROWSER_BLOCKED_PORTS:
        raise ValueError("Firefox refuses this harness port")
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    for _ in range(16):
        listener = socket.socket(family, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind((host, port))
            if listener.getsockname()[1] not in {LIVE_PORT, *BROWSER_BLOCKED_PORTS}:
                return listener
        except BaseException:
            listener.close()
            raise
        listener.close()
    raise RuntimeError("Could not allocate a non-reserved loopback port")


class LoopbackHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False
    allow_reuse_port = False

    def server_bind(self) -> None:
        host, port = cast("tuple[str, int]", self.server_address[:2])
        self.socket.close()
        self.socket = bind_loopback(port, host)
        self.server_address = self.socket.getsockname()
        # An IPv6 address has two more fields.
        self.server_name, self.server_port = cast(
            "tuple[str, int]", self.server_address[:2]
        )
