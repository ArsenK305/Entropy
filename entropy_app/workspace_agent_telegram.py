"""Telegram transport and opt-in host runtime for the private workspace agent."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.client import HTTPException
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any, Iterator

from entropy_app.dotenv import load_env_file
from entropy_app.http_client import open_without_redirects
from entropy_app.telegram_bot import split_telegram_message
from entropy_app.workspace_agent import WorkspaceAgent, parse_allowed_chat_ids
from entropy_app.workspace_agent_career import (
    WorkspaceCareerChatBridge,
    WorkspaceCareerWaitCancelled,
)
from entropy_app.workspace_agent_errors import (
    WorkspaceAgentCancelled,
    WorkspaceAgentError,
)
from entropy_app.workspace_agent_runtime import (
    ROOT,
    build_workspace_agent,
    check_local_ollama_model,
    local_model_target,
    smoke_local_workspace_agent,
)

LOGGER = logging.getLogger(__name__)
MAX_TELEGRAM_RESPONSE_BYTES = 1_000_000
MAX_CACHED_TELEGRAM_REPLIES = 100
MAX_CACHED_TELEGRAM_REPLY_CHARS = 16_000
MAX_UPDATE_OFFSET_AGE_SECONDS = 7 * 24 * 60 * 60
TASK_CANCELLED_REPLY = (
    "Задача отменена. Уже начатый запрос к модели нельзя прервать мгновенно; "
    "его ответ отброшен. Файл не изменён."
)


@contextmanager
def _single_telegram_polling_instance(
    token: str, *, lock_directory: Path | None = None
) -> Iterator[None]:
    """Ensure one process polls a given private bot token at a time."""
    token_digest = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()[:24]
    directory = lock_directory or ROOT / "data"
    lock_path = directory / f"workspace_agent_telegram_{token_digest}.lock"
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_file = lock_path.open("a+b")
    except OSError as exc:
        raise WorkspaceAgentError(
            "Не удалось открыть локальную блокировку Telegram-poller "
            f"({type(exc).__name__})."
        ) from None

    try:
        if os.name == "nt":
            import msvcrt

            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            lock_file.seek(0)
            lock_operation = msvcrt.locking
            lock_flag = msvcrt.LK_NBLCK
            unlock_flag = msvcrt.LK_UNLCK
        else:
            import fcntl

            lock_operation = fcntl.flock
            lock_flag = fcntl.LOCK_EX | fcntl.LOCK_NB
            unlock_flag = fcntl.LOCK_UN

        try:
            if os.name == "nt":
                lock_operation(lock_file.fileno(), lock_flag, 1)
            else:
                lock_operation(lock_file.fileno(), lock_flag)
        except OSError:
            raise WorkspaceAgentError(
                "Уже запущен другой Telegram-poller для этого приватного бота."
            ) from None
        try:
            yield
        finally:
            try:
                if os.name == "nt":
                    lock_file.seek(0)
                    lock_operation(lock_file.fileno(), unlock_flag, 1)
                else:
                    lock_operation(lock_file.fileno(), unlock_flag)
            except OSError:
                LOGGER.warning("Could not release the Telegram poller lock cleanly.")
    finally:
        lock_file.close()


@dataclass
class _ActiveTask:
    chat_id: int
    sender_id: int
    update_id: int | None
    command: str
    cancel_event: Event = field(default_factory=Event)
    started_at: float = field(default_factory=time.monotonic)
    phase: str = "running"
    thread: Thread | None = None


class WorkspaceAgentTelegramPoller:
    """Outbound-only Telegram long poller for the separate private agent bot."""

    def __init__(
        self,
        token: str,
        allowed_chat_ids: frozenset[int],
        agent: WorkspaceAgent,
        *,
        timeout_seconds: int = 10,
        state_path: Path | None = None,
        career_chat: WorkspaceCareerChatBridge | None = None,
    ) -> None:
        if not token.strip() or token.strip().casefold() == "disabled":
            raise ValueError("A separate workspace-agent Telegram token is required.")
        if timeout_seconds <= 0 or timeout_seconds > 30:
            raise ValueError(
                "Telegram polling timeout must be between 1 and 30 seconds."
            )
        self._token = token.strip()
        self._allowed_chat_ids = allowed_chat_ids
        self._agent = agent
        self._career_chat = career_chat
        self._timeout_seconds = timeout_seconds
        self._state_path = state_path or ROOT / "data" / "workspace_agent_state.json"
        self._offset, self._offset_saved_at = self._load_offset()
        self._reply_cache: dict[int, tuple[int, str]] = {}
        self._task_lock = Lock()
        self._active_task: _ActiveTask | None = None

    def poll_once(self) -> int:
        """Receive and handle one update batch; split out for deterministic tests."""
        self._expire_stale_offset()
        payload: dict[str, Any] = {
            "timeout": self._timeout_seconds,
            "limit": 25,
            "allowed_updates": ["message"],
        }
        if self._offset is not None:
            payload["offset"] = self._offset
        updates = self._api_call("getUpdates", payload, self._timeout_seconds + 5)
        if not isinstance(updates, list):
            raise WorkspaceAgentError("Telegram returned an invalid updates list.")
        handled = 0
        for update in updates:
            if not isinstance(update, dict):
                continue
            update_id = update.get("update_id")
            self._handle_update(update)
            if type(update_id) is int:
                next_offset = max(self._offset or 0, update_id + 1)
                saved_at = self._save_offset(next_offset)
                self._offset = next_offset
                self._offset_saved_at = saved_at
            handled += 1
        return handled

    def _load_offset(self) -> tuple[int | None, int | None]:
        try:
            state = json.loads(self._state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None, None
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WorkspaceAgentError(
                f"Не удалось прочитать checkpoint Telegram ({type(exc).__name__})."
            ) from None

        offset = state.get("offset") if isinstance(state, dict) else None
        version = state.get("version") if isinstance(state, dict) else None
        saved_at = state.get("saved_at") if isinstance(state, dict) else None
        if (
            not isinstance(state, dict)
            or type(version) is not int
            or version != 2
            or type(offset) is not int
            or offset < 0
            or type(saved_at) is not int
            or saved_at < 0
        ):
            raise WorkspaceAgentError(
                "Checkpoint Telegram повреждён или имеет неподдерживаемую версию. "
                "Проверь локальный файл состояния агента."
            )
        checkpoint_age = int(time.time()) - saved_at
        if checkpoint_age < 0 or checkpoint_age >= MAX_UPDATE_OFFSET_AGE_SECONDS:
            LOGGER.info(
                "Telegram update checkpoint expired; polling without a saved offset."
            )
            return None, None
        return offset, saved_at

    def _expire_stale_offset(self) -> None:
        if self._offset is None or self._offset_saved_at is None:
            return
        checkpoint_age = int(time.time()) - self._offset_saved_at
        if 0 <= checkpoint_age < MAX_UPDATE_OFFSET_AGE_SECONDS:
            return
        self._offset = None
        self._offset_saved_at = None
        LOGGER.info("Telegram update checkpoint expired; polling without a saved offset.")

    def _save_offset(self, offset: int) -> int:
        saved_at = int(time.time())
        temporary_path: str | None = None
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._state_path.parent,
                prefix=f".{self._state_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = temporary_file.name
                json.dump(
                    {"version": 2, "offset": offset, "saved_at": saved_at},
                    temporary_file,
                )
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, self._state_path)
        except OSError as exc:
            raise WorkspaceAgentError(
                f"Не удалось сохранить checkpoint Telegram ({type(exc).__name__})."
            ) from None
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass
                except OSError:
                    LOGGER.warning("Could not remove a temporary Telegram checkpoint file.")
        return saved_at

    def _handle_update(self, update: dict[str, Any]) -> None:
        message = update.get("message")
        if not isinstance(message, dict):
            return
        chat = message.get("chat")
        sender = message.get("from")
        text = message.get("text")
        if not isinstance(chat, dict) or chat.get("type") != "private":
            return
        chat_id = chat.get("id")
        sender_id = sender.get("id") if isinstance(sender, dict) else None
        if (
            isinstance(chat_id, bool)
            or not isinstance(chat_id, int)
            or isinstance(sender_id, bool)
            or not isinstance(sender_id, int)
            or not isinstance(text, str)
        ):
            return
        update_id = update.get("update_id")
        if type(update_id) is int:
            with self._task_lock:
                cached = self._reply_cache.get(update_id)
                active_task = self._active_task
                if active_task is not None and active_task.update_id == update_id:
                    return
            if cached is not None:
                cached_chat_id, cached_reply = cached
                if cached_chat_id == chat_id:
                    self._send_message_text(chat_id, cached_reply)
                return
        if (
            chat_id not in self._allowed_chat_ids
            or sender_id not in self._allowed_chat_ids
        ):
            # The only pre-allowlist operation reveals the caller's own numeric ID.
            command = text.strip().split(maxsplit=1)[0].split("@", 1)[0].lower()
            if command != "/id":
                return
            reply = f"Private chat ID: {chat_id}\nAdd this number to ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS."
        else:
            message_text = text.strip()
            command = message_text.split(maxsplit=1)[0].split("@", 1)[0].lower()
            body = message_text[len(message_text.split(maxsplit=1)[0]) :].strip()
            has_edit_body = command == "/task" and bool(body)
            has_explicit_edit = (
                command == "/edit" and "\n" in body and body.split("\n", 1)[1].strip()
            )
            has_explicit_create = (
                command == "/create" and "\n" in body and body.split("\n", 1)[1].strip()
            )
            has_career_body = (
                (command == "/career" and bool(body))
                or not command.startswith("/")
            )
            if has_edit_body or has_explicit_edit or has_explicit_create or has_career_body:
                task_command = "/career" if has_career_body else command
                self._start_task(chat_id, sender_id, update_id, task_command, text)
                return

            with self._task_lock:
                active_task = self._active_task
                if active_task is not None:
                    active_reply = self._handle_active_command(
                        active_task, chat_id, command
                    )
                elif command == "/cancel":
                    active_reply = "Сейчас нет задачи, которую можно отменить."
                else:
                    active_reply = None
            if active_reply is not None:
                self._send_cached_reply(update_id, chat_id, active_reply)
                return

            if command == "/career":
                reply = "Используй /career и затем вопрос или текст вакансии."
            elif not command.startswith("/"):
                reply = "Запрос не обработан. Проверь локальный backend и приватный карьерный канал."
            else:
                reply = self._agent.handle_message(chat_id, sender_id, text)
                if command in {"/start", "/help"} and self._career_chat is not None:
                    reply += (
                        "\n\nОбычное текстовое сообщение или /career … "
                        "продолжает карьерный диалог Entropy. "
                        "Вопросы сохраняются в карьерной истории; в live-режиме "
                        "текст может быть передан OpenAI."
                    )
        self._send_cached_reply(update_id, chat_id, reply)

    def _start_task(
        self,
        chat_id: int,
        sender_id: int,
        update_id: Any,
        command: str,
        text: str,
    ) -> None:
        with self._task_lock:
            busy = self._active_task is not None
            if not busy:
                active = _ActiveTask(
                    chat_id=chat_id,
                    sender_id=sender_id,
                    update_id=update_id if type(update_id) is int else None,
                    command=command,
                )
                self._active_task = active
        if busy:
            self._send_cached_reply(
                update_id,
                chat_id,
                "Одна задача уже выполняется. Используй /status или /cancel.",
            )
            return

        try:
            self._api_call(
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": self._task_started_message(command),
                },
                timeout=10,
            )
        except WorkspaceAgentError:
            with self._task_lock:
                if self._active_task is active:
                    self._active_task = None
            raise

        active.thread = Thread(
            target=self._run_task,
            args=(active, text),
            name="entropy-workspace-agent-task",
            daemon=True,
        )
        active.thread.start()

    @staticmethod
    def _task_started_message(command: str) -> str:
        if command == "/career":
            return (
                "Запрос передан в карьерный диалог Entropy. "
                "Он сохранится в общей истории; файлы проекта не меняются. "
                "В live-режиме текст может быть передан OpenAI. "
                "Используй /status для состояния или /cancel, чтобы остановить "
                "ожидание в Telegram."
            )
        return (
            "Задача запущена. Готовлю diff; файл пока не меняется. "
            "Используй /status для состояния или /cancel для отмены."
        )

    def _handle_active_command(
        self,
        active: _ActiveTask,
        chat_id: int,
        command: str,
    ) -> str:
        if chat_id != active.chat_id:
            return "Агент занят другой задачей. Повтори запрос после её завершения."
        if command == "/status":
            elapsed_seconds = max(0, int(time.monotonic() - active.started_at))
            minutes, seconds = divmod(elapsed_seconds, 60)
            state = "отмена запрошена" if active.cancel_event.is_set() else active.phase
            return (
                f"Текущая задача {active.command}: {state} ({minutes} мин {seconds} сек). "
                "Запрос к модели может ещё завершаться."
            )
        if command == "/cancel":
            if active.cancel_event.is_set():
                if active.command == "/career":
                    return (
                        "Ожидание уже остановлено. Запрос может завершиться в "
                        "карьерном диалоге веб-приложения."
                    )
                return "Отмена уже запрошена. Дожидаюсь завершения текущего запроса к модели."
            active.cancel_event.set()
            active.phase = "cancel requested"
            if active.command == "/career":
                return (
                    "Останавливаю ожидание в Telegram. Запрос уже передан Entropy "
                    "и может завершиться в веб-диалоге; повторно отправлять его не нужно."
                )
            return (
                "Отмена запрошена. Текущий запрос к модели нельзя прервать мгновенно; "
                "его результат будет отброшен, файл не изменится."
            )
        return "Одна задача уже выполняется. Используй /status или /cancel."

    def _run_task(self, active: _ActiveTask, text: str) -> None:
        previous_proposal_id = self._agent.pending_proposal_id(active.chat_id)
        try:
            if active.command == "/career":
                if self._career_chat is None:
                    raise WorkspaceAgentError(
                        "Карьерный канал не настроен. Проверь ENTROPY_WORKSPACE_AGENT_CAREER_API_URL."
                    )
                result = self._career_chat.ask(
                    active.chat_id,
                    active.update_id,
                    text,
                    active.cancel_event,
                )
                reply = f"Entropy · карьерный диалог\n\n{result}"
            else:
                result = self._agent.handle_message(
                    active.chat_id,
                    active.sender_id,
                    text,
                    cancel_event=active.cancel_event,
                )
                if active.cancel_event.is_set():
                    self._discard_task_proposal(active, previous_proposal_id)
                    reply = TASK_CANCELLED_REPLY
                elif result.startswith("Предложение "):
                    reply = f"Готово, diff подготовлен.\n{result}"
                else:
                    reply = f"Не выполнено.\n{result}"
        except WorkspaceAgentCancelled:
            self._discard_task_proposal(active, previous_proposal_id)
            reply = TASK_CANCELLED_REPLY
        except WorkspaceCareerWaitCancelled as exc:
            reply = str(exc)
        except WorkspaceAgentError as exc:
            reply = f"Задача не выполнена: {exc}"
        except Exception as exc:
            LOGGER.error("Workspace-agent task failed (%s).", type(exc).__name__)
            reply = "Задача не выполнена из-за внутренней ошибки. Файл не менялся."

        with self._task_lock:
            if active.cancel_event.is_set() and active.command != "/career":
                self._discard_task_proposal(active, previous_proposal_id)
                reply = TASK_CANCELLED_REPLY
            if type(active.update_id) is int:
                self._cache_reply(active.update_id, active.chat_id, reply)
            if self._active_task is active:
                self._active_task = None

        try:
            self._send_message_text(active.chat_id, reply)
        except WorkspaceAgentError as exc:
            LOGGER.warning(
                "Could not send task result to Telegram (%s).", type(exc).__name__
            )

    def _discard_task_proposal(
        self,
        active: _ActiveTask,
        previous_proposal_id: str | None,
    ) -> None:
        current_proposal_id = self._agent.pending_proposal_id(active.chat_id)
        if (
            current_proposal_id is not None
            and current_proposal_id != previous_proposal_id
        ):
            self._agent.discard_pending_proposal(
                active.chat_id,
                expected_proposal_id=current_proposal_id,
            )

    def _send_cached_reply(self, update_id: Any, chat_id: int, reply: str) -> None:
        if type(update_id) is int:
            with self._task_lock:
                self._cache_reply(update_id, chat_id, reply)
        self._send_message_text(chat_id, reply)

    def _cache_reply(self, update_id: int, chat_id: int, reply: str) -> None:
        cached_reply = reply
        if len(cached_reply) > MAX_CACHED_TELEGRAM_REPLY_CHARS:
            cached_reply = "Запрос уже обработан. Используй /status или /diff."
        self._reply_cache[update_id] = (chat_id, cached_reply)
        while len(self._reply_cache) > MAX_CACHED_TELEGRAM_REPLIES:
            self._reply_cache.pop(next(iter(self._reply_cache)))

    def close(self) -> None:
        """Request cooperative cancellation of an active task during shutdown."""
        with self._task_lock:
            active = self._active_task
            if active is not None:
                active.cancel_event.set()

    def _send_message_text(self, chat_id: int, text: str) -> None:
        for chunk in split_telegram_message(text):
            self._api_call(
                "sendMessage",
                {"chat_id": chat_id, "text": chunk},
                timeout=10,
            )

    def _api_call(self, method: str, payload: dict[str, Any], timeout: int) -> Any:
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self._token}/{method}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with open_without_redirects(request, timeout=timeout) as response:
                raw = response.read(MAX_TELEGRAM_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            raise WorkspaceAgentError(
                f"Telegram Bot API вернул HTTP {status}; токен не выведен."
            ) from None
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            HTTPException,
            ValueError,
        ) as exc:
            raise WorkspaceAgentError(
                f"Telegram Bot API недоступен ({type(exc).__name__})."
            ) from None
        if len(raw) > MAX_TELEGRAM_RESPONSE_BYTES:
            raise WorkspaceAgentError("Telegram вернул слишком большой ответ.")
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WorkspaceAgentError(
                f"Telegram вернул некорректный ответ ({type(exc).__name__})."
            ) from None
        if not isinstance(result, dict) or result.get("ok") is not True:
            error_code = result.get("error_code") if isinstance(result, dict) else None
            detail = f" (код {error_code})" if isinstance(error_code, int) else ""
            raise WorkspaceAgentError(f"Telegram API сообщил об ошибке{detail}.")
        return result.get("result")


def build_from_environment(
    *, allow_disabled: bool = False
) -> WorkspaceAgentTelegramPoller | None:
    """Validate opt-in configuration and build the host-local agent process."""
    enabled = os.environ.get("ENTROPY_WORKSPACE_AGENT_ENABLED", "0").strip().lower()
    if enabled not in {"1", "true", "yes"} and not allow_disabled:
        raise RuntimeError(
            "Workspace agent is disabled. Set ENTROPY_WORKSPACE_AGENT_ENABLED=1 to run it."
        )
    token = os.environ.get("ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN", "").strip()
    token_configured = bool(token and token.casefold() != "disabled")
    public_bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if token_configured and public_bot_token and token == public_bot_token:
        raise RuntimeError(
            "Workspace agent must use a separate private Telegram bot token."
        )
    configured_chat_ids = os.environ.get(
        "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS", ""
    ).strip()
    # An empty allowlist is a locked bootstrap mode: only /id can be answered.
    chat_ids = (
        parse_allowed_chat_ids(configured_chat_ids)
        if configured_chat_ids
        else frozenset()
    )
    try:
        career_timeout = int(
            os.environ.get(
                "ENTROPY_WORKSPACE_AGENT_CAREER_TIMEOUT_SECONDS", "300"
            ).strip()
        )
        career_chat = WorkspaceCareerChatBridge(
            os.environ.get(
                "ENTROPY_WORKSPACE_AGENT_CAREER_API_URL",
                "http://127.0.0.1:8765",
            ),
            response_timeout_seconds=career_timeout,
        )
    except (TypeError, ValueError) as exc:
        raise RuntimeError(str(exc)) from exc
    agent = build_workspace_agent(chat_ids, workspace_root=ROOT)
    if not token_configured:
        if allow_disabled and enabled not in {"1", "true", "yes"}:
            return None
        raise RuntimeError("ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN is required.")
    return WorkspaceAgentTelegramPoller(
        token,
        chat_ids,
        agent,
        career_chat=career_chat,
    )


def _configuration_check_summary(
    chat_ids: frozenset[int], *, enabled: bool = True, token_configured: bool = True
) -> str:
    if not enabled:
        mode = (
            "settings are structurally valid; the agent remains disabled"
            if token_configured
            else "agent remains disabled; private Telegram bot token is not configured"
        )
    elif chat_ids:
        mode = f"active mode with {len(chat_ids)} allowlisted private chat(s)"
    else:
        mode = "locked bootstrap mode (/id only; no model request is made)"
    start_hint = (
        " Set ENTROPY_WORKSPACE_AGENT_ENABLED=1 only when you are ready to start it."
        if not enabled
        else ""
    )
    return (
        f"Local configuration check: {mode}.{start_hint} "
        "This check does not contact Telegram or Ollama and does not validate the bot token or installed model."
    )


def main() -> None:
    """Run the private agent or validate its local configuration."""
    parser = argparse.ArgumentParser(description="Entropy local workspace agent")
    diagnostic_modes = parser.add_mutually_exclusive_group()
    diagnostic_modes.add_argument(
        "--check-config",
        action="store_true",
        help="validate local settings without connecting to Telegram",
    )
    diagnostic_modes.add_argument(
        "--check-model",
        action="store_true",
        help="check the installed model on loopback Ollama without starting Telegram",
    )
    diagnostic_modes.add_argument(
        "--smoke-model",
        action="store_true",
        help="exercise one synthetic local file edit without starting Telegram",
    )
    arguments = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    load_env_file(ROOT / ".env")
    if arguments.check_model:
        model_url, model = local_model_target()
        try:
            installed, installed_models = check_local_ollama_model(model_url, model)
        except (WorkspaceAgentError, ValueError) as exc:
            parser.error(str(exc))
        if installed:
            print(f"PASS: локальная Ollama отвечает; модель {model} установлена.")
            return
        model_list = ", ".join(installed_models[:15]) or "не найдены"
        print(
            f"FAIL: локальная Ollama отвечает, но модель {model} не установлена. "
            f"Установленные модели: {model_list}."
        )
        raise SystemExit(1)
    if arguments.smoke_model:
        try:
            print(smoke_local_workspace_agent())
        except (RuntimeError, WorkspaceAgentError, ValueError) as exc:
            parser.error(str(exc))
        return
    try:
        poller = build_from_environment(allow_disabled=arguments.check_config)
    except (RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    if arguments.check_config:
        configured_ids = os.environ.get(
            "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS", ""
        ).strip()
        chat_ids = (
            parse_allowed_chat_ids(configured_ids) if configured_ids else frozenset()
        )
        enabled = (
            os.environ.get("ENTROPY_WORKSPACE_AGENT_ENABLED", "0")
            .strip()
            .lower()
            in {"1", "true", "yes"}
        )
        token = os.environ.get("ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN", "").strip()
        print(
            _configuration_check_summary(
                chat_ids,
                enabled=enabled,
                token_configured=bool(token and token.casefold() != "disabled"),
            )
        )
        return
    if poller is None:
        parser.error("Workspace agent configuration did not create a Telegram poller.")
    try:
        with _single_telegram_polling_instance(
            os.environ["ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN"]
        ):
            print(
                "Entropy local workspace agent is polling Telegram. "
                "Only allowlisted private chats are accepted; press Ctrl+C to stop."
            )
            try:
                while True:
                    try:
                        poller.poll_once()
                    except WorkspaceAgentError as exc:
                        LOGGER.warning(
                            "Workspace agent polling failed: %s; retrying in 5 seconds.",
                            exc,
                        )
                        time.sleep(5)
            except KeyboardInterrupt:
                print("\nStopping Entropy local workspace agent.")
            finally:
                poller.close()
    except WorkspaceAgentError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
