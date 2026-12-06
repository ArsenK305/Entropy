"""The server candidate must fail closed when resolved settings drift."""

from __future__ import annotations

import copy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.check_server import read_server_config, validate_server_config


def server_config(private_root: Path) -> dict:
    password = "a1" * 32
    return {"services": {
        "postgres": {"environment": {"POSTGRES_PASSWORD": password}},
        "backend": {
            "environment": {
                "ENTROPY_DATABASE_URL": f"postgresql+psycopg://entropy_server:{password}@postgres:5432/entropy_server",
                "ENTROPY_MODE": "demo", "ENTROPY_AUTH_ENABLED": "1",
                "ENTROPY_AUTH_COOKIE_SECURE": "1", "ENTROPY_MINIAPP_PREVIEW": "0",
                "ENTROPY_TELEGRAM_POLLING": "0",
            },
            "volumes": [{
                "type": "bind", "source": str(private_root / name),
                "target": f"/app/data/{name}", "bind": {"create_host_path": False},
            } for name in ("entropy_memory.md", "career_profile.md")],
        },
        "frontend": {
            "environment": {"ENTROPY_SERVER_DOMAIN": "entropy.test", "NGINX_ENVSUBST_FILTER": "^ENTROPY_SERVER_DOMAIN$"},
            "ports": [{"host_ip": "127.0.0.1", "target": 8443, "published": "443"}],
            "volumes": [{
                "type": "bind", "source": str(private_root / "tls"),
                "target": "/etc/nginx/entropy-tls", "read_only": True,
                "bind": {"create_host_path": False},
            }],
        },
    }}


class ServerConfigTests(unittest.TestCase):
    def live_config(self) -> dict:
        config = copy.deepcopy(self.config)
        config["services"]["backend"]["environment"].update({
            "ENTROPY_MODE": "live", "OPENAI_API_KEY": "synthetic-fixture-key",
            "ENTROPY_MODEL": "gpt-6.1-terra", "VELTRICS_MODEL": "gpt-6.1-terra",
            "ENTROPY_MAX_OUTPUT_TOKENS": "1600", "VELTRICS_MAX_OUTPUT_TOKENS": "1200",
            "PSYCHE_MAX_OUTPUT_TOKENS": "800",
        })
        return config

    def test_live_configuration_requires_explicit_mode_and_a_private_key(self):
        config = self.live_config()
        self.assertTrue(validate_server_config(config))
        self.assertEqual(validate_server_config(config, allow_live=True), [])
        for key in ("", "disabled"):
            with self.subTest(key_configured=bool(key)):
                config["services"]["backend"]["environment"]["OPENAI_API_KEY"] = key
                self.assertIn("Live mode requires", " ".join(validate_server_config(config, allow_live=True)))

    def test_live_configuration_retains_auth_and_validates_integrations_and_caps(self):
        cases = (
            {"ENTROPY_AUTH_ENABLED": "0"}, {"ENTROPY_AUTH_COOKIE_SECURE": "0"},
            {"ENTROPY_MAX_OUTPUT_TOKENS": "100000"},
            {"PSYCHE_MAX_OUTPUT_TOKENS": "-1"}, {"VELTRICS_MODEL": "bad model"},
            {"ENTROPY_REASONING_EFFORT": "invalid"},
            {"ENTROPY_WORKSPACE_AGENT_EVENT_TOKEN": "synthetic-secret"},
            {"ENTROPY_RAG_SEARCH_WEBHOOK_URL": "https://synthetic.example/rag"},
            {"ENTROPY_N8N_WEBHOOK_URL": "http://synthetic.example", "ENTROPY_N8N_EVENT_TOKEN": "synthetic-secret"},
            {"ENTROPY_TELEGRAM_POLLING": "1"},
        )
        for values in cases:
            with self.subTest(fields=list(values)):
                config = self.live_config()
                config["services"]["backend"]["environment"].update(values)
                errors = validate_server_config(config, allow_live=True)
                self.assertTrue(errors)
                self.assertNotIn("synthetic-secret", " ".join(errors))

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory(prefix="entropy-server-config-")
        self.root = Path(self.directory.name)
        self.config = server_config(self.root / "private")
        self.source_patch = patch("scripts.check_server.PROJECT_ROOT", self.root / "source")
        self.source_patch.start()

    def tearDown(self) -> None:
        self.source_patch.stop()
        self.directory.cleanup()

    def test_loopback_candidate_is_valid_but_public_bind_requires_explicit_check(self):
        self.assertEqual(validate_server_config(self.config), [])
        self.config["services"]["frontend"]["ports"][0]["host_ip"] = "0.0.0.0"
        self.assertTrue(validate_server_config(self.config))
        self.assertEqual(validate_server_config(self.config, allow_public_bind=True), [])

    def test_disabled_auth_live_mode_and_exposed_private_services_are_rejected(self):
        cases = (
            ("ENTROPY_AUTH_ENABLED", "0"), ("ENTROPY_AUTH_COOKIE_SECURE", "0"),
            ("ENTROPY_MODE", "live"), ("ENTROPY_MINIAPP_PREVIEW", "1"),
            ("OPENAI_API_KEY", "synthetic-secret-never-print"),
        )
        for key, value in cases:
            with self.subTest(key=key):
                config = copy.deepcopy(self.config)
                config["services"]["backend"]["environment"][key] = value
                errors = validate_server_config(config)
                self.assertTrue(errors)
                self.assertNotIn("synthetic-secret-never-print", " ".join(errors))
        for name in ("postgres", "backend"):
            with self.subTest(service=name):
                config = copy.deepcopy(self.config)
                config["services"][name]["ports"] = [{"target": 5432}]
                self.assertTrue(validate_server_config(config))

    def test_domain_injection_insecure_password_and_database_mismatch_are_rejected(self):
        for domain in ("https://entropy.test", "entropy.test; include /tmp/x;", "Entropy.Test", "entropy.test:443"):
            with self.subTest(domain=domain):
                config = copy.deepcopy(self.config)
                config["services"]["frontend"]["environment"]["ENTROPY_SERVER_DOMAIN"] = domain
                self.assertTrue(validate_server_config(config))
        self.config["services"]["postgres"]["environment"]["POSTGRES_PASSWORD"] = "entropy-local-demo-only"
        errors = validate_server_config(self.config)
        self.assertEqual(len(errors), 2)
        self.assertNotIn("entropy-local-demo-only", " ".join(errors))

    def test_missing_files_writable_tls_and_source_tree_secrets_are_rejected(self):
        self.assertEqual(len(validate_server_config(self.config, check_files=True)), 3)
        mount = self.config["services"]["frontend"]["volumes"][0]
        mount["read_only"] = False
        mount["source"] = str(self.root / "source" / "secrets")
        self.assertEqual(len(validate_server_config(self.config)), 2)
        mount["bind"]["create_host_path"] = True
        self.assertTrue(validate_server_config(self.config))

    def test_compose_failure_does_not_echo_private_output(self):
        env_file = self.root / ".env.server"
        env_file.write_text("# synthetic test\n", encoding="utf-8")
        result = subprocess.CompletedProcess([], 1, "secret-value", "private-config")
        with patch("scripts.check_server.subprocess.run", return_value=result) as run:
            with self.assertRaises(ValueError) as caught:
                read_server_config(env_file)
        self.assertNotIn("secret-value", str(caught.exception))
        self.assertNotIn("private-config", str(caught.exception))
        self.assertTrue(run.call_args.kwargs["capture_output"])
        self.assertEqual(run.call_args.kwargs["timeout"], 30)


if __name__ == "__main__":
    unittest.main()
