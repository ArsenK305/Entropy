"""HTTP boundary for accepted, persisted chat turns."""

from __future__ import annotations

import json
import uuid
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any, Callable, Protocol
from urllib.parse import urlparse

from sqlalchemy.exc import SQLAlchemyError

from entropy_app.agent_limits import ChatAgentLimits
from entropy_app.chat_request import ChatRequestValidationError, parse_chat_request
from entropy_app.http_errors import RequestBodyError
from entropy_app.store import IdempotencyConflict, Store


class ChatRouteHandler(Protocol):
    """HTTP response and body-reading methods required by the chat route."""

    path: str

    def _json(self, payload: dict, status: int = 200) -> None: ...

    def _read_json(self, max_bytes: int = 64_000) -> object: ...

    def log_error(self, message: str, *args: object) -> None: ...


class ChatTurnResultHandler(Protocol):
    """Small response interface for one chat-turn result."""

    def _json(self, payload: dict, status: int = 200) -> None: ...


@dataclass(frozen=True)
class ChatRouteServices:
    """Application services the HTTP endpoint needs to accept a chat turn."""

    store: Store
    agents: ChatAgentLimits
    submit_turn: Callable[..., Future[Any]]
    claim_turn: Callable[[str], str | None]
    release_turn: Callable[[str], None]
    runtime_identity: Callable[[], dict[str, str | None]]
    career_conversation_id: str


def initial_conversation_title(request_text: str, workspace: str) -> str:
    """Create a readable initial title until Entropy returns a concise topic label."""
    if workspace == "career":
        in_vacancy = False
        for raw_line in request_text.splitlines():
            line = raw_line.strip().strip("#* `")
            lowered = line.lower()
            if lowered.startswith("текст вакансии"):
                in_vacancy = True
                continue
            if not line:
                continue
            ignored_prefixes = (
                "оцени",
                "в ответе",
                "мой профиль",
                "ничего не отправляй",
                "не выдумывай",
            )
            if not in_vacancy and lowered.startswith(ignored_prefixes):
                continue
            vacancy_headings = {
                "кто нам нужен",
                "что предстоит делать",
                "что мы предлагаем",
                "условия",
                "описание вакансии",
            }
            if lowered in vacancy_headings:
                continue
            for separator in (" — ", " – ", " - "):
                if separator in line:
                    line = line.split(separator, 1)[0].strip()
                    break
            line = " ".join(line.split())[:56].rstrip(" .,:;—-")
            if line:
                return line
        return "Разбор вакансии"

    first_line = next(
        (
            " ".join(line.split())
            for line in request_text.splitlines()
            if line.strip()
        ),
        "Новый диалог",
    )
    first_line = first_line.removeprefix("#").strip(" *`\t")
    sentence = first_line.split(". ", 1)[0].strip()
    return sentence[:56].rstrip(" .,:;—-") or "Новый диалог"


def _respond_to_existing_chat_request(
    handler: ChatRouteHandler,
    existing_turn: dict | None,
    conversation_id: str,
    request_text: str,
    follow_up_task_id: str | None,
    request_job_identity: dict,
) -> bool:
    """Return the saved turn for an idempotent retry, or reject key reuse."""
    if existing_turn is None:
        return False
    try:
        Store.ensure_same_chat_request(
            existing_turn,
            conversation_id,
            request_text,
            follow_up_task_id,
            request_job_identity,
        )
    except IdempotencyConflict:
        handler._json(
            {"error": "Этот идентификатор уже использован для другого запроса."},
            409,
        )
    else:
        handler._json(
            {
                "conversation_id": existing_turn["conversation_id"],
                "turn_id": existing_turn["id"],
            },
            202,
        )
    return True


def handle_chat_post(handler: ChatRouteHandler, services: ChatRouteServices) -> None:
    """Validate and durably enqueue one chat request."""
    path = urlparse(handler.path).path
    if path != "/api/chat":
        handler._json({"error": "Not found"}, 404)
        return
    try:
        request = parse_chat_request(
            handler._read_json(),
            services.agents,
            services.career_conversation_id,
        )
        request_text = request.message
        workspace = request.workspace
        conversation_id = request.conversation_id
        follow_up_task_id = request.follow_up_task_id
        client_request_id = request.client_request_id
        entropy_output_tokens = request.entropy_output_tokens
        veltrics_output_tokens = request.veltrics_output_tokens
        psyche_output_tokens = request.psyche_output_tokens
        request_job_identity = request.job_identity

        if client_request_id:
            try:
                existing_turn = services.store.get_chat_turn_by_request_id(client_request_id)
            except SQLAlchemyError as error:
                handler.log_error(
                    "Chat request deduplication check failed (%s)",
                    type(error).__name__,
                )
                handler._json(
                    {"error": "Не удалось проверить повтор отправки. Повтори попытку."},
                    503,
                )
                return
            if _respond_to_existing_chat_request(
                handler,
                existing_turn,
                conversation_id,
                request_text,
                follow_up_task_id,
                request_job_identity,
            ):
                return

        if follow_up_task_id:
            if workspace != "general":
                handler._json({"error": "Задачу можно продолжить только в исходном диалоге."}, 400)
                return
            try:
                follow_up_task = services.store.get_task(follow_up_task_id)
            except SQLAlchemyError as error:
                handler.log_error("Chat follow-up validation failed (%s)", type(error).__name__)
                handler._json(
                    {"error": "Не удалось проверить задачу для продолжения. Повтори попытку."},
                    503,
                )
                return
            if not follow_up_task or follow_up_task.get("conversation_id") != conversation_id:
                handler._json({"error": "Задача не найдена в этом диалоге."}, 404)
                return
            if follow_up_task.get("status") not in {"completed", "failed", "interrupted"}:
                handler._json({"error": "Сначала дождись завершения этой задачи."}, 409)
                return
        admission_failure = services.claim_turn(conversation_id)
        if admission_failure and client_request_id:
            # A concurrent retry can pass the first lookup before the original
            # request commits its turn, then lose admission because that turn
            # has already reserved the conversation. Recheck before reporting
            # "busy" so the client receives the accepted turn ID instead.
            try:
                existing_turn = services.store.get_chat_turn_by_request_id(client_request_id)
            except SQLAlchemyError as error:
                handler.log_error(
                    "Chat request deduplication recheck failed (%s)",
                    type(error).__name__,
                )
                handler._json(
                    {"error": "Не удалось проверить повтор отправки. Повтори попытку."},
                    503,
                )
                return
            if _respond_to_existing_chat_request(
                handler,
                existing_turn,
                conversation_id,
                request_text,
                follow_up_task_id,
                request_job_identity,
            ):
                return
        if admission_failure == "conversation_busy":
            handler._json(
                {
                    "error": "В этом диалоге уже обрабатывается запрос. "
                    "Дождись ответа и повтори отправку."
                },
                409,
            )
            return
        if admission_failure == "capacity_full":
            handler._json(
                {
                    "error": "Очередь Entropy занята. Подожди завершения "
                    "текущих задач и повтори запрос."
                },
                429,
            )
            return
        turn_id = str(uuid.uuid4())
        try:
            stored_turn_id = services.store.create_chat_turn(
                turn_id,
                conversation_id,
                request_text,
                initial_conversation_title(request_text, workspace),
                task_id=follow_up_task_id,
                client_request_id=client_request_id,
                job_payload={
                    "version": 2,
                    **request_job_identity,
                    "runtime": services.runtime_identity(),
                },
            )
        except IdempotencyConflict:
            services.release_turn(conversation_id)
            handler._json(
                {"error": "Этот идентификатор уже использован для другого запроса."},
                409,
            )
            return
        except SQLAlchemyError as error:
            services.release_turn(conversation_id)
            handler.log_error("Chat turn could not be saved (%s)", type(error).__name__)
            handler._json(
                {
                    "error": "Не удалось сохранить запрос. Проверь соединение с "
                    "базой и повтори отправку.",
                    "request_saved": False,
                },
                503,
            )
            return
        if client_request_id and stored_turn_id != turn_id:
            services.release_turn(conversation_id)
            handler._json(
                {"conversation_id": conversation_id, "turn_id": stored_turn_id},
                202,
            )
            return
        try:
            future = services.submit_turn(
                turn_id,
                conversation_id,
                request_text,
                workspace,
                entropy_output_tokens,
                veltrics_output_tokens,
                psyche_output_tokens,
                follow_up_task_id,
                request.timezone_offset_minutes,
            )
        except RuntimeError as error:
            turn_failed = False
            try:
                turn_failed = services.store.fail_chat_turn_before_start(
                    turn_id,
                    conversation_id,
                    type(error).__name__,
                    task_id=follow_up_task_id,
                )
            except SQLAlchemyError as state_error:
                handler.log_error(
                    "Failed to record chat worker rejection (%s)",
                    type(state_error).__name__,
                )
            if turn_failed:
                try:
                    services.store.add_observability_event(
                        turn_id,
                        "entropy",
                        "chat.turn.failed",
                        "failed",
                        "Обработчик фоновых задач не смог начать обработку сообщения.",
                        idempotency_key=f"chat.turn.failed:{turn_id}",
                    )
                except SQLAlchemyError as event_error:
                    handler.log_error(
                        "Chat worker failure event could not be saved (%s)",
                        type(event_error).__name__,
                    )
            services.release_turn(conversation_id)
            handler.log_error("Chat worker could not be started (%s)", type(error).__name__)
            handler._json(
                {
                    "error": "Обработчик задач недоступен. Текст запроса "
                    "сохранён; проверь диалог перед повторной отправкой.",
                    "request_saved": True,
                    "conversation_id": conversation_id,
                    "turn_failed": turn_failed,
                },
                503,
            )
            return
        future.add_done_callback(lambda _future: services.release_turn(conversation_id))
        handler._json({"conversation_id": conversation_id, "turn_id": turn_id}, 202)
    except ChatRequestValidationError as error:
        handler._json({"error": str(error)}, error.status)
    except RequestBodyError as error:
        message = (
            "Запрос слишком большой."
            if error.status == 413
            else "Не удалось прочитать запрос."
        )
        handler._json({"error": message}, error.status)
    except (ValueError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать запрос."}, 400)


def handle_chat_turn_get(
    handler: ChatTurnResultHandler,
    path: str,
    store: Store,
) -> bool:
    """Return status and final reply for one UUID turn, without its prompt/history."""
    prefix = "/api/chat/turns/"
    if not path.startswith(prefix):
        return False
    turn_id = path[len(prefix) :]
    try:
        canonical_turn_id = str(uuid.UUID(turn_id))
    except (ValueError, AttributeError):
        handler._json({"error": "Ход диалога не найден."}, 404)
        return True
    if canonical_turn_id != turn_id:
        handler._json({"error": "Ход диалога не найден."}, 404)
        return True
    try:
        result = store.get_chat_turn_result(turn_id)
    except SQLAlchemyError:
        handler._json(
            {"error": "Не удалось проверить состояние ответа Entropy."},
            503,
        )
        return True
    if result is None:
        handler._json({"error": "Ход диалога не найден."}, 404)
        return True
    handler._json(
        {
            "turn_id": result["id"],
            "conversation_id": result["conversation_id"],
            "status": result["status"],
            "reply": result["reply"],
        }
    )
    return True
