"""Opt-in TLS, access-boundary and full application restore rehearsal."""

from __future__ import annotations

import http.client
import json
import os
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from scripts.check_server import read_server_config, validate_server_config


ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "compose.server.yaml"


@unittest.skipUnless(os.environ.get("ENTROPY_TEST_SERVER_DEPLOYMENT") == "1", "Server deployment rehearsal is opt-in.")
class ServerDeploymentIntegrationTests(unittest.TestCase):
    """Create only uniquely named synthetic stacks, then remove only those stacks."""

    def setUp(self) -> None:
        if not shutil.which("docker") or not shutil.which("openssl"):
            self.skipTest("Docker Compose and OpenSSL are required.")
        directory = tempfile.TemporaryDirectory(
            prefix="entropy-server-rehearsal-", dir=os.environ.get("ENTROPY_TEST_SERVER_DIRECTORY"),
        )
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name).resolve()
        if self.directory.is_relative_to(ROOT):
            self.fail("Set ENTROPY_TEST_SERVER_DIRECTORY to a private directory outside the repository.")
        self.tls = self.directory / "tls"
        self.tls.mkdir()
        self.execute([
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=entropy.test", "-addext", "subjectAltName=DNS:entropy.test,IP:127.0.0.1",
            "-keyout", str(self.tls / "privkey.pem"), "-out", str(self.tls / "fullchain.pem"),
        ])
        # Synthetic, one-day fixture only: UID 101 must read the bind mount on
        # Linux too. The containing TemporaryDirectory stays private (0700).
        self.tls.chmod(0o755)
        (self.tls / "privkey.pem").chmod(0o644)
        self.context = ssl.create_default_context(cafile=str(self.tls / "fullchain.pem"))
        self.password = secrets.token_urlsafe(24)
        self.cookie: str | None = None

    def execute(self, command: list[str], *, data: bytes | None = None, timeout: int = 120) -> bytes:
        result = subprocess.run(command, input=data, capture_output=True, timeout=timeout, check=False)
        if result.returncode:
            # Credentials travel through stdin/private env files, never command arguments.
            self.fail(f"Command failed ({command[0]} {command[1]}): {result.stderr.decode('utf-8', 'replace')[-1500:]}")
        return result.stdout

    def stack(self, label: str, *, copy_context_from: Path | None = None) -> tuple[list[str], Path]:
        project = f"entropy-server-test-{label}-{uuid4().hex[:10]}"
        directory = self.directory / label
        context = directory / "context"
        context.mkdir(parents=True)
        for name in ("entropy_memory.md", "career_profile.md"):
            if copy_context_from:
                shutil.copyfile(copy_context_from / name, context / name)
            else:
                (context / name).write_text(f"Synthetic recovery marker: {name}", encoding="utf-8")
            # UID 10001 needs read/write access to these synthetic fixture files.
            (context / name).chmod(0o666)
        env_file = directory / ".env.server"
        values = {
            "ENTROPY_SERVER_DB_PASSWORD": secrets.token_hex(32),
            "ENTROPY_SERVER_DOMAIN": "entropy.test",
            "ENTROPY_SERVER_CONTEXT_DIR": context.as_posix(),
            "ENTROPY_SERVER_TLS_DIR": self.tls.as_posix(),
            "ENTROPY_SERVER_BIND_ADDRESS": "127.0.0.1", "ENTROPY_SERVER_HTTPS_PORT": "0",
            "ENTROPY_SERVER_BACKEND_IMAGE": os.environ.get("ENTROPY_TEST_SERVER_BACKEND_IMAGE", "entropy/backend:ci"),
            "ENTROPY_SERVER_FRONTEND_IMAGE": os.environ.get("ENTROPY_TEST_SERVER_FRONTEND_IMAGE", "entropy/frontend:ci"),
        }
        env_file.write_text("\n".join(f"{key}={value}" for key, value in values.items()) + "\n", encoding="utf-8")
        self.assertEqual(validate_server_config(read_server_config(env_file), check_files=True), [])
        compose = ["docker", "compose", "--project-name", project, "--env-file", str(env_file), "--file", str(COMPOSE)]
        # Register cleanup before any create/start command, including failed starts.
        self.addCleanup(self.execute, [*compose, "down", "--volumes", "--timeout", "10"])
        return compose, context

    def start(self, compose: list[str], *services: str) -> None:
        self.execute([*compose, "up", "--detach", "--no-build", "--wait", "--wait-timeout", "90", *services])

    def endpoint(self, compose: list[str]) -> int:
        return int(self.execute([*compose, "port", "frontend", "8443"]).decode().strip().rsplit(":", 1)[1])

    def request(
        self, port: int, method: str, path: str, payload: dict | None = None,
        *, cookie: str | None = None, headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        # Validate the local test certificate against its 127.0.0.1 SAN. The
        # browser-visible Host/Origin still exercise the real domain proxy path.
        connection = http.client.HTTPSConnection("127.0.0.1", port, context=self.context, timeout=10)
        request_headers = {"Host": f"entropy.test:{port}", "Origin": f"https://entropy.test:{port}"}
        if cookie:
            request_headers["Cookie"] = cookie
        if headers:
            request_headers.update(headers)
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        try:
            connection.request(method, path, body=body, headers=request_headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def login(self, port: int, username: str = "rehearsal-admin") -> str:
        status, headers, body = self.request(port, "POST", "/api/auth/login", {"username": username, "password": self.password})
        self.assertEqual(status, 200, body)
        cookie = headers["Set-Cookie"]
        for attribute in ("Secure", "HttpOnly", "SameSite=Strict"):
            self.assertIn(attribute, cookie)
        return cookie.split(";", 1)[0]

    def test_tls_auth_private_boundaries_and_application_restore(self) -> None:
        source, context_dir = self.stack("source")
        self.start(source, "postgres", "backend")
        bootstrap = (
            "import json,sys; from entropy_app.auth import AuthService; "
            "from entropy_app.database import create_database_engine; "
            "p=json.load(sys.stdin); e=create_database_engine(); a=AuthService(e); "
            "a.create_user('rehearsal-admin',p['password'],(),is_admin=True); "
            "a.create_user('rehearsal-paint',p['password'],('angel_paint',)); e.dispose()"
        )
        self.execute([*source, "exec", "-T", "backend", "python", "-c", bootstrap], data=json.dumps({"password": self.password}).encode())
        self.start(source, "frontend")
        self.execute([*source, "exec", "-T", "frontend", "nginx", "-t"])
        port = self.endpoint(source)
        status, _, body = self.request(port, "GET", "/api/auth/session")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["authenticated"])
        self.assertEqual(self.request(port, "GET", "/api/career/applications")[0], 401)
        for path in ("/demo/", "/demo/argus", "/demo/miniapp", "/demo/angel-paint/app/"):
            with self.subTest(public_demo=path):
                status, headers, body = self.request(port, "GET", path)
                self.assertEqual(status, 200, body)
                self.assertEqual(headers.get("X-Entropy-Demo"), "browser-only")
                self.assertIn("no-store", headers.get("Cache-Control", ""))
                if "angel-paint" in path:
                    self.assertIn("/angel-paint/app/", headers["Content-Security-Policy"])
                    self.assertNotIn("connect-src 'self'", headers["Content-Security-Policy"])
                else:
                    self.assertIn("connect-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.request(port, "GET", "/api/state?demo=1", headers={"X-Entropy-Demo": "browser-only"})[0], 401)
        cookie = self.login(port)
        anonymous_demo = self.request(port, "GET", "/demo/")
        authenticated_demo = self.request(port, "GET", "/demo/", cookie=cookie)
        self.assertEqual(authenticated_demo[2], anonymous_demo[2])
        self.assertNotIn("Set-Cookie", authenticated_demo[1])
        paint_cookie = self.login(port, "rehearsal-paint")
        self.assertEqual(self.request(port, "GET", "/api/career/applications", cookie=paint_cookie)[0], 403)
        self.assertEqual(self.request(port, "GET", "/api/state", cookie=paint_cookie)[0], 403)
        self.assertEqual(self.request(port, "GET", "/api/memory", cookie=paint_cookie)[0], 403)
        self.assertEqual(self.request(port, "GET", "/api/state", cookie=cookie, headers={"CF-Ray": "synthetic-test"})[0], 403)
        self.assertEqual(self.request(port, "POST", "/api/auth/login", {}, headers={"Origin": "https://other.test"})[0], 403)
        self.assertEqual(self.request(port, "GET", "/api/auth/session", headers={"Host": "other.test"})[0], 421)
        status, _, body = self.request(port, "POST", "/api/career/applications", {
            "company": "Synthetic recovery company", "job_title": "Python engineer",
            "notes": "Synthetic database recovery marker",
        }, cookie=cookie)
        self.assertEqual(status, 201, body)
        application = json.loads(body)["application"]
        for path, expected in (("/index.html", "https://telegram.org"), ("/angel-paint/app/index.html", "'wasm-unsafe-eval'")):
            status, headers, _ = self.request(port, "GET", path)
            self.assertEqual(status, 200)
            self.assertIn(expected, headers["Content-Security-Policy"])
        self.request(port, "GET", "/api/auth/session?private-query-marker=do-not-log", cookie=cookie)
        logs = self.execute([*source, "logs", "--no-color", "frontend"])
        self.assertNotIn(b"private-query-marker", logs)
        self.assertNotIn(self.password.encode(), logs)
        self.assertNotIn(cookie.encode(), logs)

        backups = self.directory / "backups"
        env_file = context_dir.parent / ".env.server"
        self.execute([
            sys.executable, str(ROOT / "scripts" / "backup_postgres.py"),
            "--env-file", str(env_file), "--compose-file", str(COMPOSE),
            "--project-name", source[3], "--backup-directory", str(backups),
        ])
        archive, = backups.glob("*.dump")
        restored, _ = self.stack("restored", copy_context_from=context_dir)
        self.start(restored, "postgres")
        self.execute([
            *restored, "exec", "-T", "postgres", "pg_restore", "--exit-on-error", "--no-owner", "--no-acl",
            "--username", "entropy_server", "--dbname", "entropy_server",
        ], data=archive.read_bytes())
        self.start(restored, "backend", "frontend")
        restored_port = self.endpoint(restored)
        restored_cookie = self.login(restored_port)
        status, _, body = self.request(restored_port, "GET", "/api/career/applications", cookie=restored_cookie)
        self.assertEqual(status, 200, body)
        self.assertIn(application["id"].encode(), body)
        self.assertIn(b"Synthetic database recovery marker", body)
        status, _, body = self.request(restored_port, "GET", "/api/memory?workspace=career", cookie=restored_cookie)
        self.assertEqual(status, 200)
        for name in ("entropy_memory.md", "career_profile.md"):
            self.assertIn(f"Synthetic recovery marker: {name}".encode(), body)
        self.assertEqual(self.request(restored_port, "POST", "/api/auth/logout", {}, cookie=restored_cookie)[0], 200)
        self.assertEqual(self.request(restored_port, "GET", "/api/career/applications", cookie=restored_cookie)[0], 401)

    def test_live_overlay_keeps_auth_and_starts_without_making_model_requests(self) -> None:
        compose, context_dir = self.stack("live")
        env_file = context_dir.parent / ".env.server"
        with env_file.open("a", encoding="utf-8") as file:
            file.write("ENTROPY_SERVER_OPENAI_API_KEY=synthetic-fixture-key-not-a-real-credential\n")
        config = read_server_config(env_file, live=True)
        self.assertEqual(validate_server_config(config, check_files=True, allow_live=True), [])
        compose = [*compose, "--file", str(ROOT / "compose.live.yaml")]
        self.start(compose, "postgres", "backend")
        bootstrap = (
            "import json,sys; from entropy_app.auth import AuthService; "
            "from entropy_app.database import create_database_engine; "
            "p=json.load(sys.stdin); e=create_database_engine(); "
            "AuthService(e).create_user('rehearsal-admin',p['password'],(),is_admin=True); e.dispose()"
        )
        self.execute([*compose, "exec", "-T", "backend", "python", "-c", bootstrap], data=json.dumps({"password": self.password}).encode())
        self.start(compose, "frontend")
        port = self.endpoint(compose)
        self.assertEqual(self.request(port, "GET", "/api/state")[0], 401)
        cookie = self.login(port)
        status, _, body = self.request(port, "GET", "/api/state", cookie=cookie)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["mode"], "openai-live")
        self.assertEqual(json.loads(body)["model"], "gpt-6.1-terra")
        status, headers, _ = self.request(port, "GET", "/demo/")
        self.assertEqual(status, 200)
        self.assertIn("connect-src 'none'", headers["Content-Security-Policy"])


if __name__ == "__main__":
    unittest.main()
