"""Keep the API compatibility version aligned across language boundaries."""

from __future__ import annotations

import re
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
API_VERSION_SOURCES = {
    "backend": ("app.py", r"^API_CONTRACT_VERSION\s*=\s*(\d+)\s*$"),
    "frontend": (
        "frontend/src/api-contract.ts",
        r"^export const API_CONTRACT_VERSION\s*=\s*(\d+)\s*;\s*$",
    ),
    "demo checker": (
        "scripts/check_demo.ps1",
        r"^\$ExpectedApiContractVersion\s*=\s*(\d+)\s*$",
    ),
    "service inspector": (
        "scripts/inspect_local_services.ps1",
        r"^\$expectedApiContractVersion\s*=\s*(\d+)\s*$",
    ),
    "auth checker": (
        "scripts/check_auth.ps1",
        r"^\$ExpectedApiContractVersion\s*=\s*(\d+)\s*$",
    ),
    "Docker smoke check": (
        ".github/workflows/ci.yml",
        r'''api_contract_version["']?\)\s*==\s*(\d+)''',
    ),
}
API_CONTRACT_HEADER_SOURCES = {
    "backend": ("app.py", r'^API_CONTRACT_HEADER\s*=\s*"([^\"]+)"\s*$'),
    "frontend": (
        "frontend/src/api-contract.ts",
        r'^export const API_CONTRACT_HEADER\s*=\s*"([^\"]+)"\s*;\s*$',
    ),
    "demo checker": (
        "scripts/check_demo.ps1",
        r"^\$ExpectedApiContractHeader\s*=\s*'([^']+)'\s*$",
    ),
    "service inspector": (
        "scripts/inspect_local_services.ps1",
        r"^\$expectedApiContractHeader\s*=\s*'([^']+)'\s*$",
    ),
    "auth checker": (
        "scripts/check_auth.ps1",
        r"^\$ExpectedApiContractHeader\s*=\s*'([^']+)'\s*$",
    ),
}
AUTH_REQUIRED_HEADER_SOURCES = {
    "backend": ("app.py", r'^AUTH_REQUIRED_HEADER\s*=\s*"([^\"]+)"\s*$'),
    "frontend": (
        "frontend/src/api-contract.ts",
        r'^export const AUTH_REQUIRED_HEADER\s*=\s*"([^\"]+)"\s*;\s*$',
    ),
}


class ApiContractVersionTests(unittest.TestCase):
    def test_backend_frontend_and_diagnostics_share_one_contract_version(self):
        versions: dict[str, int] = {}
        for name, (relative_path, pattern) in API_VERSION_SOURCES.items():
            source = (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")
            match = re.search(pattern, source, flags=re.IGNORECASE | re.MULTILINE)
            with self.subTest(source=name):
                self.assertIsNotNone(match, f"API contract version is missing in {relative_path}")
            if match:
                versions[name] = int(match.group(1))

        self.assertEqual(set(versions), set(API_VERSION_SOURCES))
        self.assertEqual(
            set(versions.values()),
            {versions["backend"]},
            f"API contract versions differ: {versions}",
        )

    def test_backend_frontend_and_diagnostics_share_the_api_contract_header(self):
        headers: dict[str, str] = {}
        for name, (relative_path, pattern) in API_CONTRACT_HEADER_SOURCES.items():
            source = (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")
            match = re.search(pattern, source, flags=re.MULTILINE)
            with self.subTest(source=name):
                self.assertIsNotNone(match, f"API contract header is missing in {relative_path}")
            if match:
                headers[name] = match.group(1)

        self.assertEqual(set(headers), set(API_CONTRACT_HEADER_SOURCES))
        self.assertEqual(
            len(set(headers.values())),
            1,
            f"API contract header names differ: {headers}",
        )

    def test_backend_and_frontend_share_the_session_required_header(self):
        headers: dict[str, str] = {}
        for name, (relative_path, pattern) in AUTH_REQUIRED_HEADER_SOURCES.items():
            source = (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")
            match = re.search(pattern, source, flags=re.MULTILINE)
            with self.subTest(source=name):
                self.assertIsNotNone(match, f"Session-required header is missing in {relative_path}")
            if match:
                headers[name] = match.group(1)

        self.assertEqual(set(headers), set(AUTH_REQUIRED_HEADER_SOURCES))
        self.assertEqual(
            len(set(headers.values())),
            1,
            f"Session-required header names differ: {headers}",
        )

    def test_demo_checker_validates_both_contract_header_and_json_version(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")
        self.assertRegex(
            source,
            r"\$headerVersion\s*=\s*\$response\.Headers\[\$ExpectedApiContractHeader\]",
        )
        self.assertIn("Assert-CurrentApiContract -Payload $payload -Endpoint $Endpoint", source)

    def test_demo_checker_rejects_a_legacy_backend_at_the_health_check(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")
        self.assertIn(
            'Invoke-BackendHealthWithStartupGrace -Uri "$BackendBaseUrl/health"',
            source,
        )

    def test_demo_checker_waits_briefly_for_backend_startup_but_fails_fast_on_stale_contract(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")
        self.assertIn("[int]$BackendStartupGraceSec = 15", source)
        self.assertIn("[System.Diagnostics.Stopwatch]::StartNew()", source)
        self.assertIn("-TimeoutSec $attemptTimeoutSec", source)
        self.assertIn('Write-Host "  WAIT  Backend is starting; retrying health check', source)
        self.assertIn("if ($lastError -match 'API contract|invalid JSON')", source)
        self.assertIn("-notin @(502, 503, 504)", source)
        self.assertIn('backend did not become healthy within ${GraceSec}s', source)

    def test_demo_checker_discovers_compose_ports_and_keeps_direct_run_defaults(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")
        self.assertIn("function Get-ComposePublishedPort", source)
        self.assertIn("-Service 'backend' -ContainerPort 8765", source)
        self.assertIn("-Service 'frontend' -ContainerPort 8080", source)
        self.assertIn("$BackendBaseUrl = 'http://127.0.0.1:8765'", source)
        self.assertIn("$FrontendBaseUrl = 'http://127.0.0.1:5174'", source)

    def test_demo_checker_discovers_each_compose_port_independently(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")
        self.assertIn(
            "if ([string]::IsNullOrWhiteSpace($BackendBaseUrl)) {\n"
            "    $composeBackendPort = Get-ComposePublishedPort",
            source,
        )
        self.assertIn(
            "if ([string]::IsNullOrWhiteSpace($FrontendBaseUrl)) {\n"
            "    $composeFrontendPort = Get-ComposePublishedPort",
            source,
        )

    def test_old_backend_diagnostic_points_to_the_read_only_service_inspector(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")
        self.assertIn("scripts/inspect_local_services.ps1", source.replace("\\", "/"))
        self.assertIn("The inspector is read-only", source)
        self.assertIn("owning PowerShell/PyCharm window", source)

    def test_demo_checker_reports_contextual_skip_reasons(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")

        self.assertIn("function Add-SkippedCheck", source)
        self.assertIn(
            "Add-SkippedCheck -Name 'Career application activity API' -Reason 'no saved applications'",
            source,
        )
        self.assertIn("memory configuration could not be read", source)
        self.assertNotIn("базовая проверка сервиса не прошла", source)

    def test_demo_checker_skips_private_api_probes_when_auth_is_enabled(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")

        self.assertIn('"$BackendBaseUrl/api/auth/session"', source)
        self.assertIn("$script:AuthenticationEnabled -and -not $script:Authenticated", source)
        self.assertIn("login required; checker does not submit credentials", source)
        self.assertIn("Private API requires authentication", source)

    def test_demo_checker_warns_when_authentication_is_disabled(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")

        self.assertIn("elseif (-not $script:AuthenticationEnabled)", source)
        self.assertIn("Authentication is disabled; local API requests need no session", source)
        self.assertIn("The Cloudflare private-API guard remains active", source)
        self.assertIn("verify proxy headers before using another public ingress", source)

    def test_demo_checker_skips_production_cache_rules_for_vite_development(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")

        self.assertIn("$response.Content -match '(?i)/@vite/client'", source)
        self.assertIn("$script:FrontendMode -eq 'production'", source)
        self.assertIn("Vite development server · production cache headers not applicable", source)

    def test_demo_checker_reads_headers_from_power_shell_7_http_error_responses(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")

        self.assertIn("function Get-HttpResponseHeaderValue", source)
        self.assertIn("$Headers.GetValues($Name)", source)
        self.assertIn(
            "$headerVersion = Get-HttpResponseHeaderValue `\n"
            "        -Headers $responseHeaders `\n"
            "        -Name $ExpectedApiContractHeader",
            source,
        )

    def test_compose_rebuild_hint_preserves_the_stack_env_file(self):
        source = (PROJECT_ROOT / "scripts/check_demo.ps1").read_text(encoding="utf-8")

        self.assertIn("function Write-ComposeRebuildHint", source)
        self.assertIn("[string]$ComposeEnvFile = ''", source)
        self.assertIn("[string]$ComposeProjectName = ''", source)
        self.assertIn("$composeArgs += @('--project-name', $script:ComposeProjectName)", source)
        self.assertIn("$composeArgs += @('--env-file', $script:ComposeEnvFilePath)", source)
        self.assertIn("$composeCommand += \" --env-file $quotedEnvFile\"", source)
        self.assertIn("if ($Services.Count -eq 1 -and $Services[0] -eq 'frontend')", source)
        self.assertIn("$composeCommand build frontend; $composeCommand up -d --no-deps frontend", source)
        self.assertIn("Could not resolve the backend port for the selected Compose project", source)
        self.assertIn("Could not resolve the frontend port for the selected Compose project", source)
        self.assertNotIn("For Docker Compose: docker compose up -d --build backend frontend", source)


if __name__ == "__main__":
    unittest.main()
