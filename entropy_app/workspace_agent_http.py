"""Private HTTP receiver for local workspace-agent Argus metadata."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from typing import Protocol

from sqlalchemy.exc import SQLAlchemyError

from entropy_app.http_errors import RequestBodyError
from entropy_app.workspace_agent_events import (
    EVENT_DESCRIPTIONS,
    EVENT_TOKEN_ENV,
    WorkspaceAgentEventError,
    validate_unique_event_token,
)

_CORRELATION_PATTERN = re.compile(r"^[a-f0-9]{32}$")
_EVENT_ID_PATTERN = re.compile(r"^[a-f0-9]{64}$")
_COMMAND_LABELS = {
    "task": "Задача",
    "edit": "Правка файла",
    "create": "Создание файла",
}
_ALLOWED_EVENT_TYPES = frozenset(EVENT_DESCRIPTIONS)


class WorkspaceAgentEventHandler(Protocol):
    """Small handler interface used by the local event endpoint."""

    headers: object

    def _read_json(self) -> object: ...

    def _discard_rejected_request_body(self) -> None: ...

    def _json(self, payload: dict, status: int = 200) -> None: ...

    def _get_store(self): ...


def handle_workspace_agent_event(handler: WorkspaceAgentEventHandler) -> None:
    """Authenticate and persist a fixed, prompt-free local-agent event."""
    expected_token = os.environ.get(EVENT_TOKEN_ENV, "").strip()
    try:
        validate_unique_event_token(expected_token, os.environ)
    except WorkspaceAgentEventError:
        handler._discard_rejected_request_body()
        handler._json({"error": "Локальный агент Argus не настроен."}, 503)
        return
    received_token = handler.headers.get("X-Entropy-Workspace-Agent-Token", "") or ""
    if not hmac.compare_digest(
        str(received_token).encode("utf-8"), expected_token.encode("utf-8")
    ):
        handler._discard_rejected_request_body()
        handler._json({"error": "Недействительный токен локального агента."}, 401)
        return

    try:
        payload = handler._read_json()
    except RequestBodyError as error:
        handler._json(
            {"error": "Событие слишком большое." if error.status == 413 else "Не удалось прочитать событие."},
            error.status,
        )
        return
    except (UnicodeDecodeError, ValueError):
        handler._json({"error": "Не удалось разобрать событие."}, 400)
        return
    if not isinstance(payload, dict) or set(payload) != {
        "correlation_id",
        "event_id",
        "event_type",
        "command",
    }:
        handler._json({"error": "Событие не соответствует контракту."}, 400)
        return

    correlation_id = payload["correlation_id"]
    event_id = payload["event_id"]
    event_type = payload["event_type"]
    command = payload["command"]
    if (
        not isinstance(correlation_id, str)
        or not _CORRELATION_PATTERN.fullmatch(correlation_id)
        or not isinstance(event_id, str)
        or not _EVENT_ID_PATTERN.fullmatch(event_id)
        or not isinstance(event_type, str)
        or event_type not in _ALLOWED_EVENT_TYPES
        or not isinstance(command, str)
        or command not in _COMMAND_LABELS
    ):
        handler._json({"error": "Событие не соответствует контракту."}, 400)
        return

    expected_event_id = hashlib.sha256(
        f"{correlation_id}\0{event_type}".encode("ascii")
    ).hexdigest()
    if not hmac.compare_digest(event_id, expected_event_id):
        handler._json({"error": "Событие не соответствует контракту."}, 400)
        return

    status, description = EVENT_DESCRIPTIONS[event_type]
    detail = f"{_COMMAND_LABELS[command]} · {description}"
    try:
        inserted = handler._get_store().add_observability_event(
            correlation_id,
            "workspace_agent",
            event_type,
            status,
            detail,
            idempotency_key=f"workspace_agent:{event_id}",
        )
    except SQLAlchemyError:
        handler._json({"error": "Не удалось сохранить событие локального агента."}, 503)
        return
    if not inserted:
        handler._json({"accepted": True, "duplicate": True}, 200)
        return
    handler._json({"accepted": True}, 201)
