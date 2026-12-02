"""Read-only checks for the standalone, authenticated server demo candidate."""

from __future__ import annotations

import argparse
import json
import re
import ssl
import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = PROJECT_ROOT / "compose.server.yaml"
DOMAIN_PATTERN = re.compile(
    r"(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\Z"
)


def read_server_config(env_file: Path) -> dict:
    """Resolve Compose's effective settings without printing private values."""
    if not env_file.is_file():
        raise ValueError("The selected private env file does not exist.")
    try:
        result = subprocess.run(
            ["docker", "compose", "--env-file", str(env_file.resolve()),
             "--file", str(COMPOSE_FILE), "config", "--format", "json"],
            capture_output=True, text=True, check=False, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError("Docker Compose could not resolve the server configuration.") from error
    if result.returncode:
        # Compose output can include interpolated configuration. Do not echo it.
        raise ValueError("Compose rejected the configuration; check required server settings.")
    try:
        config = json.loads(result.stdout)
    except (TypeError, ValueError) as error:
        raise ValueError("Docker Compose returned an invalid configuration.") from error
    if not isinstance(config, dict):
        raise ValueError("Docker Compose returned an invalid configuration.")
    return config


def validate_server_config(
    config: dict, *, check_files: bool = False, allow_public_bind: bool = False,
) -> list[str]:
    """Check the resolved topology, credentials policy and optional local files."""
    errors: list[str] = []
    services = config.get("services", {})
    if set(services) != {"postgres", "backend", "frontend"}:
        return ["Expected exactly postgres, backend and frontend services."]
    postgres, backend, frontend = (services[name] for name in ("postgres", "backend", "frontend"))
    database_env = postgres.get("environment", {})
    backend_env = backend.get("environment", {})
    frontend_env = frontend.get("environment", {})
    password = database_env.get("POSTGRES_PASSWORD", "")
    if not isinstance(password, str) or not re.fullmatch(r"[a-f0-9]{64}", password):
        errors.append("Use a randomly generated 64-character lowercase hex database password.")
    expected_url = f"postgresql+psycopg://entropy_server:{password}@postgres:5432/entropy_server"
    if backend_env.get("ENTROPY_DATABASE_URL") != expected_url:
        errors.append("The backend database URL must match the dedicated server database.")
    required = {
        "ENTROPY_MODE": "demo", "ENTROPY_AUTH_ENABLED": "1",
        "ENTROPY_AUTH_COOKIE_SECURE": "1", "ENTROPY_MINIAPP_PREVIEW": "0",
        "ENTROPY_TELEGRAM_POLLING": "0",
    }
    for key, expected in required.items():
        if backend_env.get(key) != expected:
            errors.append(f"The server candidate requires {key}={expected}.")
    disabled = (
        "OPENAI_API_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_MINIAPP_URL",
        "ENTROPY_N8N_WEBHOOK_URL", "ENTROPY_N8N_EVENT_TOKEN",
        "ENTROPY_RAG_SEARCH_WEBHOOK_URL", "ENTROPY_RAG_WEBHOOK_TOKEN",
        "ENTROPY_WORKSPACE_AGENT_EVENT_TOKEN",
    )
    if any(backend_env.get(key) for key in disabled):
        errors.append("External integrations must remain disabled in this demo candidate.")
    if postgres.get("ports") or backend.get("ports"):
        errors.append("PostgreSQL and backend must not publish host ports.")
    ports = frontend.get("ports", [])
    if len(ports) != 1 or ports[0].get("target") != 8443:
        errors.append("Frontend must publish only its TLS listener on port 8443.")
    elif ports[0].get("host_ip") not in {"127.0.0.1", "::1"} and not allow_public_bind:
        errors.append("Public binding requires the explicit --allow-public-bind check option.")
    domain = frontend_env.get("ENTROPY_SERVER_DOMAIN", "")
    if not isinstance(domain, str) or not DOMAIN_PATTERN.fullmatch(domain):
        errors.append("Set a lowercase DNS hostname without a scheme, port or path.")
    # Compose's serialized config escapes literal dollars for round-trip use.
    filter_value = frontend_env.get("NGINX_ENVSUBST_FILTER", "")
    if filter_value.replace("$$", "$") != "^ENTROPY_SERVER_DOMAIN$":
        errors.append("Nginx template substitution must be restricted to the domain variable.")

    mounts = {
        item.get("target"): item
        for service in (backend, frontend) for item in service.get("volumes", [])
        if isinstance(item, dict)
    }
    for target in ("/app/data/entropy_memory.md", "/app/data/career_profile.md", "/etc/nginx/entropy-tls"):
        mount = mounts.get(target, {})
        if mount.get("type") != "bind" or mount.get("bind", {}).get("create_host_path") is not False:
            errors.append(f"A pre-existing private bind mount is required for {target}.")
            continue
        source = Path(mount["source"]).resolve()
        if source.is_relative_to(PROJECT_ROOT):
            errors.append("Private context and TLS files must be stored outside the source tree.")
        if target == "/etc/nginx/entropy-tls" and not mount.get("read_only"):
            errors.append("The TLS directory must be mounted read-only.")
        if check_files:
            if target.startswith("/app/data/") and not source.is_file():
                errors.append(f"The private context file for {target} is missing.")
            elif target == "/etc/nginx/entropy-tls":
                try:
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    context.load_cert_chain(
                        source / "fullchain.pem", source / "privkey.pem", password=lambda: "",
                    )
                except (OSError, ValueError, ssl.SSLError):
                    errors.append("TLS files must be a readable, matching unencrypted certificate/key pair.")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True, type=Path)
    parser.add_argument("--check-files", action="store_true")
    parser.add_argument("--allow-public-bind", action="store_true")
    args = parser.parse_args()
    try:
        config = read_server_config(args.env_file)
        errors = validate_server_config(
            config, check_files=args.check_files, allow_public_bind=args.allow_public_bind,
        )
    except ValueError as error:
        errors = [str(error)]
    for error in errors:
        print(f"FAIL: {error}", file=sys.stderr)
    if errors:
        return 1
    print("PASS: authenticated demo topology and configuration; values were not printed.")
    if args.check_files:
        print("PASS: context files and matching TLS key pair are present locally.")
    print("Not checked: admin bootstrap, DNS, certificate trust/renewal, runtime or recovery.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
