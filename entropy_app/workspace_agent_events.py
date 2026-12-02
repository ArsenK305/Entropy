"""Metadata-only Argus reporting for the host-local workspace agent."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import re
from collections.abc import Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request

from entropy_app.http_client import open_loopback_without_redirects

LOGGER = logging.getLogger(__name__)
EVENT_URL_ENV = "ENTROPY_WORKSPACE_AGENT_EVENT_URL"
EVENT_TOKEN_ENV = "ENTROPY_WORKSPACE_AGENT_EVENT_TOKEN"
EVENT_PATH = "/api/workspace-agent/events"
EVENT_DESCRIPTIONS = {
    "workspace_agent.task.started": ("running", "Локальная задача запущена."),
    "workspace_agent.proposal.prepared": (
        "waiting",
        "Diff подготовлен и ждёт проверки; файлы не изменены.",
    ),
    "workspace_agent.proposal.applied": (
        "completed",
        "Проверенный diff записан в файл.",
    ),
    "workspace_agent.proposal.discarded": (
        "skipped",
        "Предложение отменено; файлы не изменены.",
    ),
    "workspace_agent.task.failed": (
        "failed",
        "Локальная задача не завершилась.",
    ),
    "workspace_agent.task.cancelled": (
        "skipped",
        "Локальная задача отменена.",
    ),
}
_COMMANDS = frozenset({"task", "edit", "create"})
_CORRELATION_PATTERN = re.compile(r"^[a-f0-9]{32}$")
_EVENT_ID_PATTERN = re.compile(r"^[a-f0-9]{64}$")
_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,512}$")
_OTHER_SECRET_ENV_NAMES = (
    "ENTROPY_N8N_EVENT_TOKEN",
    "ENTROPY_RAG_WEBHOOK_TOKEN",
    "TELEGRAM_BOT_TOKEN",
    "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN",
)


class WorkspaceAgentEventError(ValueError):
    """A local Argus event reporter setting is invalid."""


def event_reporter_from_environment(
    environment: Mapping[str, str],
) -> WorkspaceAgentEventReporter | None:
    """Build a reporter only when the URL and its separate secret are configured."""
    target = environment.get(EVENT_URL_ENV, "").strip()
    token = environment.get(EVENT_TOKEN_ENV, "").strip()
    if not target and not token:
        return None
    if not target or not token:
        raise WorkspaceAgentEventError(
            f"{EVENT_URL_ENV} and {EVENT_TOKEN_ENV} must be configured together."
        )
    validate_unique_event_token(token, environment)
    return WorkspaceAgentEventReporter(target, token)


def _validate_target(value: str) -> str:
    if not isinstance(value, str) or value != value.strip() or any(
        ord(character) <= 32 or ord(character) == 127 for character in value
    ):
        raise WorkspaceAgentEventError("The workspace-agent event URL is invalid.")
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise WorkspaceAgentEventError("The workspace-agent event URL is invalid.") from None
    loopback = hostname is not None and hostname.casefold() == "localhost"
    if not loopback and hostname is not None:
        try:
            loopback = ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            loopback = False
    if (
        parsed.scheme.casefold() != "http"
        or not loopback
        or parsed.path != EVENT_PATH
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
        or port == 0
    ):
        raise WorkspaceAgentEventError(
            "The workspace-agent event URL must target the exact local Argus endpoint."
        )
    return value


class WorkspaceAgentEventReporter:
    """Send fixed, prompt-free event metadata to a loopback Entropy backend."""

    def __init__(self, target_url: str, token: str, *, timeout: float = 0.75) -> None:
        self._target_url = _validate_target(target_url)
        if not _TOKEN_PATTERN.fullmatch(token):
            raise WorkspaceAgentEventError(
                f"{EVENT_TOKEN_ENV} must contain 32–512 URL-safe characters."
            )
        if not 0.1 <= timeout <= 3:
            raise ValueError("Workspace-agent event timeout must be 0.1–3 seconds.")
        self._token = token
        self._timeout = timeout

    def __call__(self, correlation_id: str, event_type: str, command: str) -> bool:
        """Post a strict event contract; delivery failures never change file operations."""
        if (
            not _CORRELATION_PATTERN.fullmatch(correlation_id)
            or event_type not in EVENT_DESCRIPTIONS
            or command not in _COMMANDS
        ):
            LOGGER.warning("Workspace-agent Argus event rejected before sending.")
            return False
        event_id = hashlib.sha256(
            f"{correlation_id}\0{event_type}".encode("ascii")
        ).hexdigest()
        body = json.dumps(
            {
                "correlation_id": correlation_id,
                "event_id": event_id,
                "event_type": event_type,
                "command": command,
            },
            separators=(",", ":"),
        ).encode("ascii")
        request = Request(
            self._target_url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-Entropy-Workspace-Agent-Token": self._token,
            },
            method="POST",
        )
        try:
            with open_loopback_without_redirects(request, timeout=self._timeout) as response:
                accepted = response.status in {200, 201}
        except (HTTPError, URLError, OSError, TimeoutError, ValueError) as exc:
            LOGGER.info(
                "Workspace-agent Argus event was not delivered (%s).",
                type(exc).__name__,
            )
            return False
        if not accepted:
            LOGGER.info("Workspace-agent Argus event was not accepted.")
        return accepted


def validate_unique_event_token(
    token: str, environment: Mapping[str, str]
) -> None:
    """Require a dedicated event key, separate from every configured integration key."""
    if not isinstance(token, str) or not _TOKEN_PATTERN.fullmatch(token):
        raise WorkspaceAgentEventError(
            f"{EVENT_TOKEN_ENV} must contain 32–512 URL-safe characters."
        )
    encoded_token = token.encode("utf-8")
    for key in _OTHER_SECRET_ENV_NAMES:
        other_token = environment.get(key, "").strip()
        if other_token and hmac.compare_digest(
            encoded_token, other_token.encode("utf-8")
        ):
            raise WorkspaceAgentEventError(
                f"{EVENT_TOKEN_ENV} must be different from {key}."
            )
