"""Pure validation and normalization for new chat-turn requests."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from entropy_app.agent_limits import ChatAgentLimits, requested_output_limit


class ChatRequestValidationError(ValueError):
    """A request error safe to return to the caller with its HTTP status."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ChatRequest:
    """Validated values needed by the chat admission and persistence path."""

    message: str
    workspace: str
    conversation_id: str
    follow_up_task_id: str | None
    client_request_id: str | None
    entropy_output_tokens: int
    veltrics_output_tokens: int
    psyche_output_tokens: int
    timezone_offset_minutes: int | None = None

    @property
    def job_identity(self) -> dict[str, object]:
        """Stable client-visible settings used to validate idempotent retries."""
        return {
            "workspace": self.workspace,
            "output_token_limits": {
                "entropy": self.entropy_output_tokens,
                "veltrics": self.veltrics_output_tokens,
                "psyche": self.psyche_output_tokens,
            },
            "follow_up_task_id": self.follow_up_task_id,
            "timezone_offset_minutes": self.timezone_offset_minutes,
        }


def _invalid(message: str, status: int = 400) -> ChatRequestValidationError:
    return ChatRequestValidationError(message, status)


def validate_timezone_offset_minutes(value: object) -> int | None:
    """Accept the browser's UTC-minus-local offset, or the legacy fallback."""
    if value is None:
        return None
    if type(value) is not int or not -840 <= value <= 840:
        raise ValueError("Timezone offset must be an integer from -840 to 840.")
    return value


def parse_chat_request(
    payload: object,
    agents: ChatAgentLimits,
    career_conversation_id: str,
) -> ChatRequest:
    """Validate a decoded request and return its canonical chat-turn identity."""
    if not isinstance(payload, dict):
        raise _invalid("Запрос должен быть JSON-объектом.")
    try:
        timezone_offset_minutes = validate_timezone_offset_minutes(
            payload.get("timezone_offset_minutes")
        )
    except ValueError as error:
        raise _invalid("Часовое смещение должно быть целым числом от -840 до 840 минут.") from error

    raw_request_text = payload.get("message", "")
    if not isinstance(raw_request_text, str):
        raise _invalid("Сообщение должно быть текстом.")
    request_text = raw_request_text.strip()

    raw_workspace = payload.get("workspace", "general")
    if not isinstance(raw_workspace, str):
        raise _invalid("Неизвестная рабочая вкладка.")
    workspace = raw_workspace.strip().lower()
    follow_up_task_id = payload.get("follow_up_task_id")
    if follow_up_task_id is not None and (
        not isinstance(follow_up_task_id, str)
        or not follow_up_task_id
        or len(follow_up_task_id) > 64
    ):
        raise _invalid("Недопустимая задача для продолжения.")
    if workspace not in {"general", "career"}:
        raise _invalid("Неизвестная рабочая вкладка.")
    if not request_text:
        raise _invalid("Напиши, что Entropy должен сделать.")

    max_length = 24_000 if workspace == "career" else 8_000
    if len(request_text) > max_length:
        raise _invalid(
            f"Запрос слишком длинный (лимит {max_length} символов).",
            413,
        )

    client_request_id = None
    raw_client_request_id = payload.get("request_id")
    if raw_client_request_id is not None:
        if not isinstance(raw_client_request_id, str) or len(raw_client_request_id) != 36:
            raise _invalid("Идентификатор отправки должен быть UUID.")
        try:
            client_request_id = str(uuid.UUID(raw_client_request_id))
        except ValueError as error:
            raise _invalid("Идентификатор отправки должен быть UUID.") from error
        if client_request_id != raw_client_request_id:
            raise _invalid("Идентификатор отправки должен быть каноническим UUID.")

    requested_limits = payload.get("output_token_limits", {})
    if not isinstance(requested_limits, dict):
        raise _invalid("Лимиты токенов должны быть объектом настроек.")
    try:
        entropy_output_tokens = requested_output_limit(
            requested_limits.get("entropy", agents.entropy_output_tokens),
            agents.entropy_output_tokens,
        )
        veltrics_output_tokens = requested_output_limit(
            requested_limits.get("veltrics", agents.veltrics_output_tokens),
            agents.veltrics_output_tokens,
        )
        psyche_output_tokens = requested_output_limit(
            requested_limits.get("psyche", agents.psyche_output_tokens),
            agents.psyche_output_tokens,
        )
    except (TypeError, ValueError) as error:
        raise _invalid("Лимит ответа должен быть целым числом не меньше 16.") from error

    raw_conversation_id = payload.get("conversation_id")
    if raw_conversation_id is not None and not isinstance(raw_conversation_id, str):
        raise _invalid("Недопустимый идентификатор диалога.")

    if workspace == "career":
        requested_id = raw_conversation_id or ""
        valid_career_id = requested_id == career_conversation_id
        prefix = "entropy-career-"
        if not valid_career_id and requested_id.startswith(prefix):
            try:
                suffix = requested_id[len(prefix):]
                valid_career_id = str(uuid.UUID(suffix)) == suffix
            except ValueError:
                valid_career_id = False
        if not valid_career_id:
            raise _invalid("Не удалось определить диалог этого разбора.")
        conversation_id = requested_id
    elif raw_conversation_id:
        conversation_id = raw_conversation_id
    elif client_request_id:
        conversation_id = str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"entropy-chat:{client_request_id}")
        )
    else:
        conversation_id = str(uuid.uuid4())

    return ChatRequest(
        message=request_text,
        workspace=workspace,
        conversation_id=conversation_id,
        follow_up_task_id=follow_up_task_id,
        client_request_id=client_request_id,
        entropy_output_tokens=entropy_output_tokens,
        veltrics_output_tokens=veltrics_output_tokens,
        psyche_output_tokens=psyche_output_tokens,
        timezone_offset_minutes=timezone_offset_minutes,
    )
