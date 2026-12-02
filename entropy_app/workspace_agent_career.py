"""Loopback bridge from the private host agent to Entropy's career chat."""

from __future__ import annotations

import ipaddress
import json
import time
import urllib.error
import urllib.request
import uuid
from http.client import HTTPException
from threading import Event
from urllib.parse import urlsplit

from entropy_app.http_client import open_loopback_without_redirects
from entropy_app.workspace_agent_errors import WorkspaceAgentError

CAREER_CONVERSATION_PREFIX = "entropy-career-"
MAX_CHAT_RESPONSE_BYTES = 512_000
MAX_CAREER_REPLY_CHARS = 20_000
TERMINAL_TURN_STATUSES = {"completed", "failed", "interrupted"}


class WorkspaceCareerWaitCancelled(WorkspaceAgentError):
    """The Telegram user stopped waiting; the backend turn may still finish."""


def _validate_local_api_url(value: str) -> str:
    candidate = value.strip()
    try:
        parsed = urlsplit(candidate)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise ValueError("Entropy career API must be a loopback HTTP URL.") from None

    is_loopback = hostname is not None and hostname.casefold() == "localhost"
    if hostname is not None and not is_loopback:
        try:
            is_loopback = ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            is_loopback = False
    if (
        parsed.scheme.casefold() != "http"
        or not is_loopback
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or port == 0
    ):
        raise ValueError("Entropy career API must be a loopback HTTP URL.")
    return candidate.rstrip("/")


class WorkspaceCareerChatBridge:
    """Submit Telegram text to the shared career conversation and await its reply."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8765",
        *,
        response_timeout_seconds: int = 300,
        poll_interval_seconds: float = 1.0,
    ) -> None:
        self._base_url = _validate_local_api_url(base_url)
        if not 30 <= response_timeout_seconds <= 900:
            raise ValueError("Career response timeout must be between 30 and 900 seconds.")
        if not 0.05 <= poll_interval_seconds <= 10:
            raise ValueError("Career polling interval must be between 0.05 and 10 seconds.")
        self._response_timeout_seconds = response_timeout_seconds
        self._poll_interval_seconds = poll_interval_seconds

    def ask(
        self,
        chat_id: int,
        update_id: int | None,
        command_text: str,
        cancel_event: Event,
    ) -> str:
        """Send `/career …` to the local backend and wait for this turn's reply."""
        message = _career_message_body(command_text)
        conversation_id = self._conversation_id(chat_id)
        request_id = self._request_id(chat_id, update_id)
        accepted = self._request_json(
            "/api/chat",
            {
                "message": message,
                "workspace": "career",
                "conversation_id": conversation_id,
                "request_id": request_id,
            },
        )
        if (
            not isinstance(accepted, dict)
            or accepted.get("conversation_id") != conversation_id
            or not isinstance(accepted.get("turn_id"), str)
        ):
            raise WorkspaceAgentError("Локальный Entropy вернул некорректный ID диалога.")
        turn_id = accepted["turn_id"]
        try:
            canonical_turn_id = str(uuid.UUID(turn_id))
        except ValueError:
            raise WorkspaceAgentError("Локальный Entropy вернул некорректный ID ответа.") from None
        if canonical_turn_id != turn_id:
            raise WorkspaceAgentError("Локальный Entropy вернул некорректный ID ответа.")

        deadline = time.monotonic() + self._response_timeout_seconds
        while True:
            if cancel_event.is_set():
                raise WorkspaceCareerWaitCancelled(
                    "Ожидание в Telegram остановлено. Запрос уже передан Entropy и "
                    "может завершиться в веб-диалоге; повторно отправлять его не нужно."
                )
            turn = self._request_json(f"/api/chat/turns/{turn_id}")
            if (
                not isinstance(turn, dict)
                or turn.get("turn_id") != turn_id
                or turn.get("conversation_id") != conversation_id
            ):
                raise WorkspaceAgentError("Локальный Entropy вернул некорректный статус ответа.")
            status = turn.get("status")
            if status in TERMINAL_TURN_STATUSES:
                reply = turn.get("reply")
                if isinstance(reply, str) and reply.strip():
                    return reply[:MAX_CAREER_REPLY_CHARS]
                if status == "completed":
                    raise WorkspaceAgentError("Ответ Entropy завершился без текста.")
                raise WorkspaceAgentError(
                    "Entropy не завершил ответ. Проверь карьерный диалог в веб-приложении."
                )
            if status not in {"thinking", "delegating"}:
                raise WorkspaceAgentError("Локальный Entropy вернул неизвестное состояние ответа.")

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WorkspaceAgentError(
                    "Entropy всё ещё обрабатывает запрос. Продолжение может появиться "
                    "в карьерном диалоге веб-приложения; не отправляй тот же текст повторно."
                )
            cancel_event.wait(min(self._poll_interval_seconds, remaining))

    @staticmethod
    def _conversation_id(chat_id: int) -> str:
        stable_id = uuid.uuid5(uuid.NAMESPACE_URL, f"entropy-career-telegram:{chat_id}")
        return f"{CAREER_CONVERSATION_PREFIX}{stable_id}"

    @staticmethod
    def _request_id(chat_id: int, update_id: int | None) -> str:
        if update_id is None:
            return str(uuid.uuid4())
        return str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"entropy-career-telegram-update:{chat_id}:{update_id}",
            )
        )

    def _request_json(self, path: str, payload: dict | None = None) -> object:
        request = urllib.request.Request(
            f"{self._base_url}{path}",
            data=(
                json.dumps(payload, ensure_ascii=False).encode("utf-8")
                if payload is not None
                else None
            ),
            headers={
                "Accept": "application/json",
                **({"Content-Type": "application/json"} if payload is not None else {}),
            },
            method="POST" if payload is not None else "GET",
        )
        try:
            with open_loopback_without_redirects(request, timeout=10) as response:
                raw = response.read(MAX_CHAT_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            raise WorkspaceAgentError(
                f"Локальный API Entropy вернул HTTP {status}. Проверь, что backend запущен."
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError, HTTPException, ValueError) as exc:
            raise WorkspaceAgentError(
                f"Не удалось связаться с локальным backend Entropy ({type(exc).__name__})."
            ) from None
        if len(raw) > MAX_CHAT_RESPONSE_BYTES:
            raise WorkspaceAgentError("Ответ локального backend Entropy слишком большой.")
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WorkspaceAgentError(
                f"Локальный Entropy вернул некорректный JSON ({type(exc).__name__})."
            ) from None


def _career_message_body(command_text: str) -> str:
    message = command_text.strip()
    if not message:
        raise WorkspaceAgentError("Напиши вопрос после /career.")
    command, separator, body = message.partition(" ")
    if not separator:
        command, separator, body = message.partition("\n")
    if not command.startswith("/"):
        return message
    if command.split("@", 1)[0].casefold() != "/career":
        raise WorkspaceAgentError("Используй формат /career и затем вопрос или текст вакансии.")
    if not body.strip():
        raise WorkspaceAgentError("Напиши вопрос или вставь текст вакансии после /career.")
    return body.strip()
