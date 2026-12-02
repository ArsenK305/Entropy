"""Regression checks for the document-specific Nginx CSP headers."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
NGINX_CONFIG = (ROOT / "deploy" / "nginx.conf").read_text(encoding="utf-8")
DEMO_CHECK = (ROOT / "scripts" / "check_demo.ps1").read_text(encoding="utf-8")
CI_WORKFLOW = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

MAIN_POLICY = (
    "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'self'; "
    "form-action 'self'; script-src 'self' https://telegram.org; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob:; "
    "connect-src 'self'; frame-src 'self'; worker-src 'self' blob:; media-src 'self' blob:"
)
PAINT_POLICY = (
    "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'self'; "
    "form-action 'self'; script-src 'self' 'wasm-unsafe-eval'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob:; "
    "connect-src 'self' https://fonts.googleapis.com https://huggingface.co "
    "https://*.huggingface.co https://*.cdn.hf.co https://cas-bridge.xethub.hf.co "
    "https://cas-server.xethub.hf.co; frame-src 'self'; worker-src 'self' blob:; "
    "media-src 'self' blob:"
)


def configured_policy(location: str, config: str = NGINX_CONFIG) -> str:
    match = re.search(
        rf"location = {re.escape(location)} \{{(?P<body>.*?)\n    \}}",
        config,
        re.DOTALL,
    )
    if match is None:
        raise AssertionError(f"missing Nginx location for {location}")
    headers = re.findall(
        r'^\s*add_header Content-Security-Policy "([^"]+)" always;$',
        match.group("body"),
        re.MULTILINE,
    )
    if len(headers) != 1:
        raise AssertionError(f"expected one CSP header in {location}, found {len(headers)}")
    return headers[0]


class NginxSecurityPolicyTests(unittest.TestCase):
    def test_server_candidate_preserves_the_document_specific_policies(self) -> None:
        server_config = (ROOT / "deploy" / "server-nginx.conf.template").read_text(encoding="utf-8")
        self.assertEqual(configured_policy("/index.html", server_config), MAIN_POLICY)
        self.assertEqual(configured_policy("/angel-paint/app/index.html", server_config), PAINT_POLICY)

    def test_main_shell_has_only_its_required_external_sources(self) -> None:
        policy = configured_policy("/index.html")
        self.assertEqual(policy, MAIN_POLICY)
        self.assertIn("https://telegram.org", policy)
        self.assertNotIn("huggingface", policy)
        self.assertNotIn("'unsafe-eval'", policy)

    def test_angel_paint_allows_wasm_and_model_downloads(self) -> None:
        policy = configured_policy("/angel-paint/app/index.html")
        self.assertEqual(policy, PAINT_POLICY)
        self.assertIn("'wasm-unsafe-eval'", policy)
        self.assertIn("https://*.cdn.hf.co", policy)
        self.assertNotIn("cdn.jsdelivr.net", policy)
        self.assertNotIn("'unsafe-eval'", policy)

    def test_live_demo_checker_requires_both_policies(self) -> None:
        self.assertIn(f'"{MAIN_POLICY}"', DEMO_CHECK)
        self.assertIn(f'"{PAINT_POLICY}"', DEMO_CHECK)

    def test_container_smoke_checks_both_document_headers(self) -> None:
        self.assertIn(f'main_csp="{MAIN_POLICY}"', CI_WORKFLOW)
        self.assertIn(f'paint_csp="{PAINT_POLICY}"', CI_WORKFLOW)
        self.assertIn("nginx -t", CI_WORKFLOW)


if __name__ == "__main__":
    unittest.main()
