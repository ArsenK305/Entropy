"""Review and apply lifecycle for bounded workspace-agent file changes."""

from __future__ import annotations

import logging
import re
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from threading import Event
from entropy_app.workspace_agent_audit import (
    WorkspaceAgentAuditError,
    WorkspaceAgentAuditLog,
    sha256_text,
)
from entropy_app.workspace_agent_composer import (
    DEFAULT_CONTEXT_TOKENS,
    DEFAULT_OUTPUT_TOKENS,
    MAX_AGENT_EDIT_FILE_BYTES,
    MAX_AGENT_TARGET_PATHS,
    MAX_AGENT_TEXT_EDITS,
    MAX_CONTEXT_TOKENS,
    MAX_EDIT_REQUEST_CHARS,
    MAX_MODEL_RESPONSE_BYTES,
    MAX_OUTPUT_TOKENS,
    MIN_CONTEXT_TOKENS,
    MIN_OUTPUT_TOKENS,
    WorkspaceEditComposer,
    _apply_exact_text_edits,
    _contains_sensitive_material,
    _extract_output_text,
    validate_local_model_base_url,
)
from entropy_app.workspace_agent_errors import (
    WorkspaceAgentCancelled,
    WorkspaceAgentError,
)
from entropy_app.workspace_files import (
    WorkspaceFileChange,
    WorkspaceFileConflict,
    WorkspaceFileError,
    WorkspaceFileService,
)

LOGGER = logging.getLogger(__name__)
MAX_PROPOSAL_AGE_SECONDS = 15 * 60
MAX_PENDING_PROPOSALS = 8

__all__ = [
    "DEFAULT_CONTEXT_TOKENS",
    "DEFAULT_OUTPUT_TOKENS",
    "MAX_AGENT_EDIT_FILE_BYTES",
    "MAX_AGENT_TARGET_PATHS",
    "MAX_AGENT_TEXT_EDITS",
    "MAX_CONTEXT_TOKENS",
    "MAX_EDIT_REQUEST_CHARS",
    "MAX_MODEL_RESPONSE_BYTES",
    "MAX_OUTPUT_TOKENS",
    "MAX_PENDING_PROPOSALS",
    "MAX_PROPOSAL_AGE_SECONDS",
    "MIN_CONTEXT_TOKENS",
    "MIN_OUTPUT_TOKENS",
    "WorkspaceAgent",
    "WorkspaceAgentCancelled",
    "WorkspaceAgentError",
    "WorkspaceEditComposer",
    "WorkspaceEditProposal",
    "_apply_exact_text_edits",
    "_contains_sensitive_material",
    "_extract_output_text",
    "parse_allowed_chat_ids",
    "validate_local_model_base_url",
]

@dataclass(frozen=True)
class WorkspaceEditProposal:
    proposal_id: str
    chat_id: int
    change: WorkspaceFileChange
    summary: str
    command: str
    correlation_id: str
    request_sha256: str
    created_at: float
    selection_reason: str | None = None

def parse_allowed_chat_ids(value: str) -> frozenset[int]:
    """Parse a strict, small allowlist of personal Telegram chat IDs."""
    entries = [item.strip() for item in value.split(",") if item.strip()]
    if not entries:
        raise ValueError("ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS is required.")
    if len(entries) > 10:
        raise ValueError("At most 10 private Telegram chat IDs may be allowed.")

    chat_ids: set[int] = set()
    for entry in entries:
        if not re.fullmatch(r"[1-9][0-9]{0,19}", entry):
            raise ValueError("Allowed Telegram chat IDs must be positive integers.")
        chat_ids.add(int(entry))
    return frozenset(chat_ids)

class WorkspaceAgent:
    """Coordinate allowlisted file reading, model proposals, and confirmed writes."""

    def __init__(
        self,
        file_service: WorkspaceFileService,
        composer: WorkspaceEditComposer,
        allowed_chat_ids: frozenset[int],
        audit_log: WorkspaceAgentAuditLog | None = None,
        event_reporter: Callable[[str, str, str], bool] | None = None,
    ) -> None:
        self._files = file_service
        self._composer = composer
        self._allowed_chat_ids = allowed_chat_ids
        self._audit_log = audit_log
        self._event_reporter = event_reporter
        self._pending: dict[int, WorkspaceEditProposal] = {}

    def handle_message(
        self,
        chat_id: int,
        sender_id: int,
        text: str,
        *,
        cancel_event: Event | None = None,
    ) -> str:
        """Handle a private message without granting access to unauthorized chats."""
        if (
            chat_id not in self._allowed_chat_ids
            or sender_id not in self._allowed_chat_ids
        ):
            return "Этот локальный агент не включён для данного Telegram-аккаунта."

        message = text.strip()
        if not message:
            return "Пустое сообщение. Отправь /help для списка команд."
        command_text = message.split(maxsplit=1)[0].split("@", 1)[0].lower()
        if command_text in {"/start", "/help"}:
            return self._help_text()
        if command_text == "/status":
            return self._status(chat_id)
        if command_text == "/history":
            return self._history(chat_id)
        if command_text == "/files":
            return self._list_files()
        if command_text == "/edit":
            return self._propose_edit(
                chat_id,
                message[len(message.split(maxsplit=1)[0]) :].strip(),
                cancel_event=cancel_event,
            )
        if command_text == "/create":
            return self._propose_create(
                chat_id,
                message[len(message.split(maxsplit=1)[0]) :].strip(),
                cancel_event=cancel_event,
            )
        if command_text == "/task":
            return self._propose_task(
                chat_id,
                message[len(message.split(maxsplit=1)[0]) :].strip(),
                cancel_event=cancel_event,
            )
        if command_text == "/diff":
            return self._show_diff(chat_id)
        if command_text == "/apply":
            argument = message[len(message.split(maxsplit=1)[0]) :].strip()
            proposal = self._get_live_proposal(chat_id)
            result = self._apply(chat_id, argument)
            if proposal is not None and result.startswith(("Файл создан:", "Правка применена")):
                self._report_event(
                    proposal.correlation_id,
                    "workspace_agent.proposal.applied",
                    proposal.command,
                )
            elif proposal is not None and result.startswith(
                ("Не удалось применить", "Файл изменился", "Не удалось сохранить")
            ):
                self._report_event(
                    proposal.correlation_id,
                    "workspace_agent.task.failed",
                    proposal.command,
                )
            return result
        if command_text == "/discard":
            return self._discard(chat_id)
        if command_text.startswith("/"):
            return "Неизвестная команда. Отправь /help."
        return (
            "Для изменения используй /task с описанием задачи или "
            "/edit путь/к/файлу и опиши правку."
        )

    def _status(self, chat_id: int) -> str:
        proposal = self._get_live_proposal(chat_id)
        if proposal is None:
            return "Локальный агент отвечает. Ожидающей правки нет."

        elapsed = time.monotonic() - proposal.created_at
        minutes_remaining = max(1, (MAX_PROPOSAL_AGE_SECONDS - int(elapsed) + 59) // 60)
        return (
            f"Локальный агент отвечает. Есть diff для {proposal.change.relative_path} "
            f"(ID {proposal.proposal_id}); он действует ещё примерно {minutes_remaining} мин. "
            "Файл пока не изменён."
        )

    def _history(self, chat_id: int) -> str:
        if self._audit_log is None:
            return "Локальная история предложений не настроена."
        try:
            entries = self._audit_log.recent_proposals()
        except (OSError, WorkspaceAgentAuditError):
            return "Не удалось прочитать локальную историю. Проверь журнал аудита."
        if not entries:
            return "В локальной истории пока нет подготовленных предложений."

        event_labels = {
            "prepared": "предложение подготовлено",
            "apply_started": "применение начато; проверь файл перед повтором",
            "applied": "применено",
            "discarded": "отброшено",
            "conflicted": "файл изменился; предложение не применено",
            "failed": "не завершено",
        }
        command_labels = {"task": "задача", "edit": "правка", "create": "создание"}
        lines = ["Последние предложения локального агента:"]
        for entry in entries:
            status = event_labels[entry.event]
            if entry.event == "prepared" and self.pending_proposal_id(chat_id) != entry.proposal_id:
                status += "; diff не хранится после остановки процесса"
            timestamp = entry.recorded_at.replace("T", " ").replace("+00:00", " UTC")
            lines.append(
                f"• {timestamp} · {command_labels[entry.command]} · "
                f"{entry.relative_path} · {status}"
            )
        return "\n".join(lines)

    def _help_text(self) -> str:
        return (
            "Локальные команды правки работают только с файлами проекта из allowlist.\n\n"
            "Файлы и модель Ollama обрабатываются локально на ПК; исходники не "
            "отправляются в OpenAI.\n\n"
            "/status — проверить соединение, текущую задачу и ожидающую правку\n"
            "/history — последние предложения и итоги без текста запросов или diff\n"
            "/cancel — остановить правку или ожидание ответа в Telegram\n"
            "/files — список доступных файлов\n"
            "/edit путь/к/файлу\nописание нужной правки — подготовить diff\n"
            "/create путь/к/новому_файлу\nчто в нём должно быть — подготовить diff\n"
            "/task описание задачи — выбрать один путь из локального allowlist и подготовить diff\n"
            "/diff — показать ожидающую правку\n"
            "/apply ID — записать показанную правку\n"
            "/discard — удалить ожидающую правку\n\n"
            "Команды не запускают shell и не удаляют файлы. Правка живёт в памяти 15 минут."
        )

    def _list_files(self) -> str:
        index = self._files.list_text_files(limit=100)
        if not index.relative_paths:
            return "В разрешённой части проекта текстовые файлы не найдены."
        suffix = "\n…список ограничен" if index.truncated else ""
        return "Доступные текстовые файлы:\n" + "\n".join(index.relative_paths) + suffix

    def _propose_edit(
        self,
        chat_id: int,
        body: str,
        *,
        cancel_event: Event | None = None,
    ) -> str:
        path, separator, task = body.partition("\n")
        path = path.strip()
        task = task.strip()
        if not separator or not path or not task:
            return "Формат команды:\n/edit путь/к/файлу\nОпиши, что нужно поменять."
        if self._has_live_proposal(chat_id):
            return "Сначала подтверди или отбрось текущий diff: /apply ID или /discard."
        if self._pending_limit_reached(chat_id):
            return "Слишком много ожидающих правок. Подтверди или отбрось одну из них."
        correlation_id = uuid.uuid4().hex
        self._report_event(
            correlation_id, "workspace_agent.task.started", "edit"
        )
        return self._prepare_edit(
            chat_id,
            path,
            task,
            command="edit",
            correlation_id=correlation_id,
            cancel_event=cancel_event,
        )

    def _propose_create(
        self,
        chat_id: int,
        body: str,
        *,
        cancel_event: Event | None = None,
    ) -> str:
        path, separator, task = body.partition("\n")
        path = path.strip()
        task = task.strip()
        if not separator or not path or not task:
            return "Формат команды:\n/create путь/к/новому_файлу\nОпиши, что должно быть в файле."
        if len(task) > MAX_EDIT_REQUEST_CHARS:
            return f"Описание файла слишком длинное (максимум {MAX_EDIT_REQUEST_CHARS} символов)."
        if self._has_live_proposal(chat_id):
            return "Сначала подтверди или отбрось текущий diff: /apply ID или /discard."
        if self._pending_limit_reached(chat_id):
            return "Слишком много ожидающих правок. Подтверди или отбрось одну из них."
        correlation_id = uuid.uuid4().hex
        self._report_event(
            correlation_id, "workspace_agent.task.started", "create"
        )
        return self._prepare_create(
            chat_id,
            path,
            task,
            correlation_id=correlation_id,
            cancel_event=cancel_event,
        )

    def _prepare_create(
        self,
        chat_id: int,
        path: str,
        task: str,
        *,
        correlation_id: str,
        cancel_event: Event | None = None,
    ) -> str:
        try:
            self._raise_if_cancelled(cancel_event)
            normalized_path = self._files.validate_new_file_path(path)
            summary, content = self._composer.propose_new_file(task, normalized_path)
            self._raise_if_cancelled(cancel_event)
            normalized_path = self._files.validate_new_file_path(normalized_path)
            change = self._files.prepare_change(normalized_path, content)
            if change.base_sha256 is not None:
                raise WorkspaceFileConflict(
                    "The new workspace file was created while the proposal was prepared."
                )
            self._raise_if_cancelled(cancel_event)
        except WorkspaceAgentCancelled:
            self._report_event(
                correlation_id, "workspace_agent.task.cancelled", "create"
            )
            raise
        except (
            WorkspaceAgentError,
            WorkspaceFileError,
            WorkspaceFileConflict,
            ValueError,
        ) as exc:
            self._report_event(
                correlation_id, "workspace_agent.task.failed", "create"
            )
            self._record_audit(
                event="failed",
                command="create",
                request_sha256=sha256_text(task),
                error_type=type(exc).__name__,
            )
            return f"Правка не подготовлена: {exc}"

        proposal_id = secrets.token_hex(6)
        proposal = WorkspaceEditProposal(
            proposal_id=proposal_id,
            chat_id=chat_id,
            change=change,
            summary=summary,
            command="create",
            correlation_id=correlation_id,
            request_sha256=sha256_text(task),
            created_at=time.monotonic(),
        )
        if not self._record_proposal(proposal, event="prepared"):
            self._report_event(
                correlation_id, "workspace_agent.task.failed", "create"
            )
            return "Правка не подготовлена: локальный журнал аудита недоступен."
        self._pending[chat_id] = proposal
        self._report_event(
            correlation_id, "workspace_agent.proposal.prepared", "create"
        )
        return (
            f"Предложение {proposal_id}: {summary}\n"
            f"Новый файл: {change.relative_path}\n"
            f"Diff: {len(change.diff)} символов\n\n"
            "Посмотри его командой /diff. Файл пока не создан."
        )

    def _propose_task(
        self,
        chat_id: int,
        task: str,
        *,
        cancel_event: Event | None = None,
    ) -> str:
        task = task.strip()
        if not task or len(task) > MAX_EDIT_REQUEST_CHARS:
            return f"Укажи задачу длиной до {MAX_EDIT_REQUEST_CHARS} символов."
        if self._has_live_proposal(chat_id):
            return "Сначала подтверди или отбрось текущий diff: /apply ID или /discard."
        if self._pending_limit_reached(chat_id):
            return "Слишком много ожидающих правок. Подтверди или отбрось одну из них."
        correlation_id = uuid.uuid4().hex
        self._report_event(
            correlation_id, "workspace_agent.task.started", "task"
        )
        try:
            self._raise_if_cancelled(cancel_event)
            index = self._files.list_text_files(limit=MAX_AGENT_TARGET_PATHS)
            self._raise_if_cancelled(cancel_event)
            selected_path, reason = self._composer.select_target(
                task, index.relative_paths
            )
            # A canceled task must stop before opening the selected project file.
            self._raise_if_cancelled(cancel_event)
        except WorkspaceAgentCancelled:
            self._report_event(
                correlation_id, "workspace_agent.task.cancelled", "task"
            )
            raise
        except (WorkspaceAgentError, WorkspaceFileError, ValueError) as exc:
            self._report_event(
                correlation_id, "workspace_agent.task.failed", "task"
            )
            self._record_audit(
                event="failed",
                command="task",
                request_sha256=sha256_text(task),
                error_type=type(exc).__name__,
            )
            return f"Правка не подготовлена: {exc}"
        if selected_path is None:
            self._report_event(
                correlation_id, "workspace_agent.task.failed", "task"
            )
            self._record_audit(
                event="failed",
                command="task",
                request_sha256=sha256_text(task),
                error_type="NoTargetSelected",
            )
            return (
                f"Не выбрал файл: {reason}\n"
                "Уточни задачу или задай путь напрямую через /edit."
            )
        if selected_path not in index.relative_paths:
            self._report_event(
                correlation_id, "workspace_agent.task.failed", "task"
            )
            self._record_audit(
                event="failed",
                command="task",
                request_sha256=sha256_text(task),
                error_type="TargetOutsideAllowlist",
            )
            return "Модель выбрала путь вне разрешённого списка. Файлы не читались."
        result = self._prepare_edit(
            chat_id,
            selected_path,
            task,
            selection_reason=reason,
            command="task",
            correlation_id=correlation_id,
            cancel_event=cancel_event,
        )
        if index.truncated and result.startswith("Предложение "):
            return result + "\nПоиск файла смотрел только первые 200 путей."
        return result

    def _pending_limit_reached(self, chat_id: int) -> bool:
        return (
            len(self._pending) >= MAX_PENDING_PROPOSALS and chat_id not in self._pending
        )

    def _prepare_edit(
        self,
        chat_id: int,
        path: str,
        task: str,
        *,
        correlation_id: str,
        selection_reason: str | None = None,
        command: str = "edit",
        cancel_event: Event | None = None,
    ) -> str:
        if len(task) > MAX_EDIT_REQUEST_CHARS:
            return f"Описание правки слишком длинное (максимум {MAX_EDIT_REQUEST_CHARS} символов)."
        try:
            self._raise_if_cancelled(cancel_event)
            snapshot = self._files.read_text(path)
            self._raise_if_cancelled(cancel_event)
            summary, content = self._composer.propose(task, snapshot)
            self._raise_if_cancelled(cancel_event)
            change = self._files.prepare_change(snapshot.relative_path, content)
            self._raise_if_cancelled(cancel_event)
        except WorkspaceAgentCancelled:
            self._report_event(
                correlation_id, "workspace_agent.task.cancelled", command
            )
            raise
        except (WorkspaceAgentError, WorkspaceFileError, ValueError) as exc:
            self._report_event(
                correlation_id, "workspace_agent.task.failed", command
            )
            self._record_audit(
                event="failed",
                command=command,
                request_sha256=sha256_text(task),
                error_type=type(exc).__name__,
            )
            return f"Правка не подготовлена: {exc}"

        proposal_id = secrets.token_hex(6)
        proposal = WorkspaceEditProposal(
            proposal_id=proposal_id,
            chat_id=chat_id,
            change=change,
            summary=summary,
            command=command,
            correlation_id=correlation_id,
            request_sha256=sha256_text(task),
            created_at=time.monotonic(),
            selection_reason=selection_reason,
        )
        if not self._record_proposal(proposal, event="prepared"):
            self._report_event(
                correlation_id, "workspace_agent.task.failed", command
            )
            return "Правка не подготовлена: локальный журнал аудита недоступен."
        self._pending[chat_id] = proposal
        self._report_event(
            correlation_id, "workspace_agent.proposal.prepared", command
        )
        selection_text = (
            f"\nПочему выбрал файл: {selection_reason}" if selection_reason else ""
        )
        return (
            f"Предложение {proposal_id}: {summary}\n"
            f"Файл: {change.relative_path}\n"
            f"Diff: {len(change.diff)} символов\n\n"
            f"Посмотри его командой /diff. Файл пока не менялся.{selection_text}"
        )

    def _show_diff(self, chat_id: int) -> str:
        proposal = self._get_live_proposal(chat_id)
        if proposal is None:
            return "Ожидающей правки нет. Подготовь её командой /edit или /create."
        selection_reason = (
            f"\nПричина выбора: {proposal.selection_reason}"
            if proposal.selection_reason
            else ""
        )
        return (
            f"Предложение {proposal.proposal_id} · {proposal.change.relative_path}\n"
            f"{proposal.summary}{selection_reason}\n\n{proposal.change.diff}"
        )

    def _apply(self, chat_id: int, proposal_id: str) -> str:
        proposal = self._get_live_proposal(chat_id)
        if proposal is None:
            self._pending.pop(chat_id, None)
            return "Предложение истекло или отсутствует. Подготовь его ещё раз."
        if not re.fullmatch(r"[a-f0-9]{12}", proposal_id):
            return "Укажи ID правки после команды: /apply ID"
        if not secrets.compare_digest(proposal.proposal_id, proposal_id):
            return "ID не совпадает с ожидающим предложением. Файл не менялся."
        if not self._record_proposal(proposal, event="apply_started"):
            return "Не удалось сохранить локальный аудит. Файл не изменён; повтори позже."
        try:
            snapshot = self._files.apply_change(proposal.change)
        except WorkspaceFileConflict:
            self._pending.pop(chat_id, None)
            self._record_proposal(proposal, event="conflicted")
            self._report_event(
                proposal.correlation_id,
                "workspace_agent.task.failed",
                proposal.command,
            )
            return (
                "Файл изменился после подготовки diff. Старое предложение удалено; "
                "текущая версия файла сохранена. Подготовь правку заново."
            )
        except WorkspaceFileError as exc:
            self._pending.pop(chat_id, None)
            self._record_proposal(
                proposal,
                event="failed",
                error_type=type(exc).__name__,
            )
            self._report_event(
                proposal.correlation_id,
                "workspace_agent.task.failed",
                proposal.command,
            )
            return f"Не удалось применить правку; файл не изменён: {exc}"
        except Exception as exc:
            LOGGER.exception("Workspace agent failed while applying an approved edit.")
            self._pending.pop(chat_id, None)
            self._record_proposal(
                proposal,
                event="failed",
                error_type=type(exc).__name__,
            )
            self._report_event(
                proposal.correlation_id,
                "workspace_agent.task.failed",
                proposal.command,
            )
            return (
                "Не удалось применить правку. Проверь локальный файл и журнал процесса."
            )
        self._pending.pop(chat_id, None)
        audit_saved = self._record_proposal(
            proposal,
            event="applied",
            file_sha256=snapshot.sha256,
        )
        outcome = (
            f"Файл создан: {snapshot.relative_path}."
            if proposal.change.base_sha256 is None
            else f"Правка применена к {snapshot.relative_path}."
        )
        return (
            f"{outcome}\n"
            f"SHA-256: {snapshot.sha256[:16]}…\n"
            "Запусти подходящие проверки локально; агент сам команды не запускает."
            + (
                ""
                if audit_saved
                else "\nФайл изменён, но итоговую запись аудита сохранить не удалось."
            )
        )

    def _discard(self, chat_id: int) -> str:
        proposal = self._get_live_proposal(chat_id)
        if proposal is None:
            return "Ожидающей правки нет."
        if not self._record_proposal(proposal, event="discarded"):
            return "Не удалось сохранить локальный аудит. Предложение пока не удалено."
        self._pending.pop(chat_id, None)
        self._report_event(
            proposal.correlation_id,
            "workspace_agent.proposal.discarded",
            proposal.command,
        )
        return "Предложение удалено. Файл не менялся."

    def discard_pending_proposal(
        self,
        chat_id: int,
        *,
        expected_proposal_id: str | None = None,
    ) -> bool:
        """Discard a proposal, optionally only when its ID still matches."""
        proposal = self._get_live_proposal(chat_id)
        if proposal is None:
            return False
        if (
            expected_proposal_id is not None
            and proposal.proposal_id != expected_proposal_id
        ):
            return False
        self._record_proposal(proposal, event="discarded")
        self._pending.pop(chat_id, None)
        self._report_event(
            proposal.correlation_id,
            "workspace_agent.proposal.discarded",
            proposal.command,
        )
        return True

    def _report_event(
        self, correlation_id: str, event_type: str, command: str
    ) -> None:
        """Report only fixed lifecycle metadata; telemetry cannot break file work."""
        if self._event_reporter is None:
            return
        try:
            self._event_reporter(correlation_id, event_type, command)
        except Exception as exc:
            LOGGER.info(
                "Workspace-agent event reporter failed (%s).", type(exc).__name__
            )

    def _record_proposal(
        self,
        proposal: WorkspaceEditProposal,
        *,
        event: str,
        file_sha256: str | None = None,
        error_type: str | None = None,
    ) -> bool:
        return self._record_audit(
            event=event,
            command=proposal.command,
            request_sha256=proposal.request_sha256,
            proposal_id=proposal.proposal_id,
            relative_path=proposal.change.relative_path,
            diff_sha256=sha256_text(proposal.change.diff),
            file_sha256=file_sha256,
            error_type=error_type,
        )

    def _record_audit(
        self,
        *,
        event: str,
        command: str,
        request_sha256: str,
        proposal_id: str | None = None,
        relative_path: str | None = None,
        diff_sha256: str | None = None,
        file_sha256: str | None = None,
        error_type: str | None = None,
    ) -> bool:
        if self._audit_log is None:
            return True
        try:
            self._audit_log.record(
                event=event,
                command=command,
                request_sha256=request_sha256,
                proposal_id=proposal_id,
                relative_path=relative_path,
                diff_sha256=diff_sha256,
                file_sha256=file_sha256,
                error_type=error_type,
            )
        except WorkspaceAgentAuditError as exc:
            LOGGER.error("Workspace-agent audit write failed (%s).", type(exc).__name__)
            return False
        return True

    def pending_proposal_id(self, chat_id: int) -> str | None:
        """Return the current live proposal ID without exposing its contents."""
        proposal = self._get_live_proposal(chat_id)
        return proposal.proposal_id if proposal is not None else None

    def _has_live_proposal(self, chat_id: int) -> bool:
        return self._get_live_proposal(chat_id) is not None

    @staticmethod
    def _raise_if_cancelled(cancel_event: Event | None) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise WorkspaceAgentCancelled("Запрос отменён пользователем.")

    def _get_live_proposal(self, chat_id: int) -> WorkspaceEditProposal | None:
        proposal = self._pending.get(chat_id)
        if (
            proposal is not None
            and time.monotonic() - proposal.created_at > MAX_PROPOSAL_AGE_SECONDS
        ):
            self._pending.pop(chat_id, None)
            return None
        return proposal
