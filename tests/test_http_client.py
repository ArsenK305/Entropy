from __future__ import annotations

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from unittest.mock import Mock, patch
from urllib.request import ProxyHandler, Request

from entropy_app.http_client import (
    is_allowed_service_url,
    open_loopback_without_redirects,
    open_without_redirects,
)


class RedirectHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length:
            self.rfile.read(content_length)
        self.send_response(302)
        self.send_header("Location", self.server.redirect_location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


class CaptureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.server.received_headers.append(dict(self.headers.items()))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, format: str, *args: object) -> None:
        return


class NoRedirectHTTPClientTests(unittest.TestCase):
    def test_service_urls_require_https_except_for_loopback(self) -> None:
        allowed = (
            "https://n8n.example/webhook",
            "http://localhost:5678/webhook-test",
            "http://127.0.0.1:5678/webhook-test",
            "http://[::1]:5678/webhook-test",
        )
        rejected = (
            "",
            "http://n8n.example/webhook",
            "ftp://n8n.example/webhook",
            "https://user:password@n8n.example/webhook",
            "http://127.0.0.1:0/webhook",
            "https://n8n.example/webhook#fragment",
        )
        for url in allowed:
            with self.subTest(url=url):
                self.assertTrue(is_allowed_service_url(url))
        for url in rejected:
            with self.subTest(url=url):
                self.assertFalse(is_allowed_service_url(url))

    def test_loopback_client_disables_environment_proxies(self) -> None:
        request = Request("http://127.0.0.1:11434/api/chat", data=b"{}", method="POST")
        opener = Mock()
        with patch("entropy_app.http_client.build_opener", return_value=opener) as build:
            open_loopback_without_redirects(request, timeout=3)

        handlers = build.call_args.args
        proxy_handler = next(
            handler for handler in handlers if isinstance(handler, ProxyHandler)
        )
        self.assertEqual(proxy_handler.proxies, {})
        opener.open.assert_called_once_with(request, timeout=3)

    def test_loopback_client_rejects_non_loopback_before_opening(self) -> None:
        request = Request("http://example.com/api/chat", data=b"{}", method="POST")
        with patch("entropy_app.http_client.build_opener") as build:
            with self.assertRaisesRegex(ValueError, "loopback HTTP URL"):
                open_loopback_without_redirects(request, timeout=3)
        build.assert_not_called()

    def test_post_redirect_is_rejected_before_auth_header_reaches_target(self) -> None:
        target = ThreadingHTTPServer(("127.0.0.1", 0), CaptureHandler)
        target.received_headers = []
        source = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
        source.redirect_location = f"http://127.0.0.1:{target.server_port}/capture"
        servers = (source, target)
        threads = [
            threading.Thread(target=server.serve_forever, daemon=True)
            for server in servers
        ]
        for thread in threads:
            thread.start()

        try:
            request = Request(
                f"http://127.0.0.1:{source.server_port}/start",
                data=b"{}",
                headers={"Authorization": "Bearer test-secret"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as error:
                open_without_redirects(request, timeout=2)
            self.assertEqual(error.exception.code, 302)
            error.exception.close()
            self.assertEqual(target.received_headers, [])
        finally:
            for server in servers:
                server.shutdown()
                server.server_close()
            for thread in threads:
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
