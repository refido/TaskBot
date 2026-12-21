"""Explicit, offline regression checks for reserved-port and bind isolation."""

import socket
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import MagicMock, patch

import loopback
from api_http import request
from entry import run
from shop import DummyShop
from worker_shop import WorkerShop

LIVE_ORIGIN = "http://127.0.0.1:8765"


class LoopbackTests(TestCase):
    def test_reserved_port_rejected_before_network_io(self) -> None:
        with (
            patch("socket.socket") as socket,
            patch("api_http.HTTPConnection") as http,
            patch.dict("os.environ", {"HARNESS_SHOP_ORIGIN": LIVE_ORIGIN}),
        ):
            for role in ("cli", "supervisor", "worker"):
                with (
                    self.subTest(role=role),
                    self.assertRaisesRegex(RuntimeError, "loopback origin"),
                ):
                    run(Path.cwd(), Path.cwd(), role)
            with self.assertRaisesRegex(RuntimeError, "loopback origin"):
                request(LIVE_ORIGIN, "synthetic-token", "GET", "/v1/health")
            for server in (DummyShop, WorkerShop):
                with self.assertRaisesRegex(ValueError, "reserved"):
                    server(8765)
            # TCPServer may instantiate its initial socket, but never binds it.
            socket.return_value.bind.assert_not_called()
            http.assert_not_called()

    def test_fixture_origin_cannot_hide_a_reserved_configured_origin(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "HARNESS_SHOP_ORIGIN": "http://127.0.0.1:49152",
                "URL_APPLICATION": LIVE_ORIGIN,
            },
        ):
            for role in ("cli", "supervisor", "worker"):
                with (
                    self.subTest(role=role),
                    self.assertRaisesRegex(RuntimeError, "Configured shop differs"),
                ):
                    run(Path.cwd(), Path.cwd(), role)

    def test_ephemeral_reserved_port_discarded_before_listen(self) -> None:
        first, second = MagicMock(), MagicMock()
        first.getsockname.return_value = (loopback.HOST, 8765)
        second.getsockname.return_value = (loopback.HOST, 49152)
        with patch("socket.socket", side_effect=(first, second)):
            self.assertIs(loopback.bind_loopback(0), second)
        first.close.assert_called_once()
        first.listen.assert_not_called()
        second.bind.assert_called_once_with((loopback.HOST, 0))

    def test_ephemeral_port_blocked_by_firefox_discarded_before_listen(self) -> None:
        for blocked in (1719, 6000, 6665, 6669, 10080):
            with self.subTest(port=blocked):
                first, second = MagicMock(), MagicMock()
                first.getsockname.return_value = (loopback.HOST, blocked)
                second.getsockname.return_value = (loopback.HOST, 49152)
                with patch("socket.socket", side_effect=(first, second)):
                    self.assertIs(loopback.bind_loopback(0), second)
                first.close.assert_called_once()
                first.listen.assert_not_called()

    def test_requested_port_blocked_by_firefox_rejected_before_bind(self) -> None:
        for server in (DummyShop, WorkerShop):
            with (
                self.subTest(server=server),
                patch("socket.socket") as socket,
                self.assertRaisesRegex(ValueError, "Firefox"),
            ):
                server(6000)
            socket.return_value.bind.assert_not_called()

    def test_other_hosts_rejected_before_a_listener_exists(self) -> None:
        for host in ("0.0.0.0", "::", "", "localhost", "example.invalid"):
            with (
                self.subTest(host=host),
                patch("socket.socket") as socket,
            ):
                with self.assertRaisesRegex(ValueError, "loopback address"):
                    loopback.bind_loopback(0, host)
                socket.assert_not_called()
                with self.assertRaisesRegex(ValueError, "loopback address"):
                    loopback.LoopbackHTTPServer((host, 0), BaseHTTPRequestHandler)
                # TCPServer creates its first socket itself, but never binds it.
                socket.return_value.bind.assert_not_called()

    def test_ipv6_server_listens_on_its_own_loopback_address(self) -> None:
        class IPv6Server(loopback.LoopbackHTTPServer):
            address_family = socket.AF_INET6

        with IPv6Server(("::1", 0), BaseHTTPRequestHandler) as server:
            self.assertEqual(server.socket.getsockname()[0], "::1")
            self.assertEqual(server.server_port, server.socket.getsockname()[1])

    def test_shop_cannot_bind_over_existing_listener(self) -> None:
        with loopback.bind_loopback(0) as listener:
            listener.listen()
            port = listener.getsockname()[1]
            self.assertNotEqual(port, loopback.LIVE_PORT)
            for server in (DummyShop, WorkerShop):
                with self.subTest(server=server), self.assertRaises(OSError):
                    server(port)

    def test_shop_socket_disables_reuse(self) -> None:
        for server in (DummyShop, WorkerShop):
            with self.subTest(server=server), server(0) as shop:
                self.assertEqual(
                    shop.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR), 0
                )
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    self.assertTrue(
                        shop.socket.getsockopt(
                            socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE
                        )
                    )


if __name__ == "__main__":
    main()
