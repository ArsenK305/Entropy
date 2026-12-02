"""HTTP read routes for conversations, tasks, and workspace state."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol
from urllib.parse import parse_qs

from sqlalchemy.exc import SQLAlchemyError

from entropy_app.store import Store


class WorkspaceRouteHandler(Protocol):
    """Small interface required by workspace read endpoints."""

    def _json(self, payload: dict, status: int = 200) -> None: ...


def handle_workspace_get(
    handler: WorkspaceRouteHandler,
    path: str,
    query_string: str,
    store: Store,
    *,
    runtime_state: dict | None = None,
) -> bool:
    """Handle a workspace GET route and report whether it matched."""
    if path == "/api/state":
        _get_state(handler, store, runtime_state or {})
        return True
    if path == "/api/conversations/history":
        _get_conversation_history(handler, store, query_string)
        return True
    if path.startswith("/api/conversations/"):
        _get_conversation(handler, store, path.rsplit("/", 1)[-1])
        return True
    if path.startswith("/api/tasks/"):
        _get_task(handler, store, path.rsplit("/", 1)[-1])
        return True
    return False


def _get_state(
    handler: WorkspaceRouteHandler,
    store: Store,
    runtime_state: dict,
) -> None:
    try:
        state = {
            **runtime_state,
            "conversations": store.list_conversations(),
            "tasks": store.list_tasks(),
            "turns": store.list_recent_turns(),
            "messages": store.list_recent_messages(),
        }
    except SQLAlchemyError:
        handler._json(
            {"error": "База данных Entropy недоступна. Проверь подключение и миграции."},
            503,
        )
        return
    handler._json(state)


def _get_conversation_history(
    handler: WorkspaceRouteHandler,
    store: Store,
    query_string: str,
) -> None:
    query = parse_qs(query_string, keep_blank_values=True)
    workspace = query.get("workspace", [""])[0]
    before_updated_at = query.get("before_updated_at", [""])[0]
    before_id = query.get("before_id", [""])[0]
    if workspace not in {"general", "career"}:
        handler._json({"error": "Укажи рабочую область general или career."}, 400)
        return
    if bool(before_updated_at) != bool(before_id):
        handler._json({"error": "Для продолжения истории нужны обе части курсора."}, 400)
        return

    cursor = None
    if before_updated_at:
        if len(before_updated_at) > 64 or len(before_id) > 100:
            handler._json({"error": "Курсор истории слишком длинный."}, 400)
            return
        try:
            datetime.fromisoformat(before_updated_at.replace("Z", "+00:00"))
        except ValueError:
            handler._json({"error": "Некорректная дата курсора истории."}, 400)
            return
        cursor = {"updated_at": before_updated_at, "id": before_id}

    try:
        conversations, has_more = store.list_conversation_page(workspace, cursor)
    except SQLAlchemyError:
        handler._json(
            {"error": "История бесед недоступна. Проверь подключение к базе данных."},
            503,
        )
        return

    next_cursor = None
    if has_more and conversations:
        last = conversations[-1]
        next_cursor = {"updated_at": last["updated_at"], "id": last["id"]}
    handler._json(
        {
            "conversations": conversations,
            "has_more": has_more,
            "next_cursor": next_cursor,
        }
    )


def _get_conversation(
    handler: WorkspaceRouteHandler,
    store: Store,
    conversation_id: str,
) -> None:
    try:
        conversation = store.get_conversation(conversation_id)
        if not conversation:
            handler._json({"error": "Conversation not found"}, 404)
            return
        messages = store.list_conversation_messages(conversation_id)
    except SQLAlchemyError:
        handler._json(
            {
                "error": (
                    "История диалога недоступна. Проверь подключение "
                    "и миграции базы данных."
                )
            },
            503,
        )
        return
    handler._json({"conversation": conversation, "messages": messages})


def _get_task(
    handler: WorkspaceRouteHandler,
    store: Store,
    task_id: str,
) -> None:
    try:
        task = store.get_task(task_id)
        events = store.list_events(task_id) if task else []
    except SQLAlchemyError:
        handler._json(
            {
                "error": (
                    "Состояние задачи недоступно. Проверь подключение "
                    "и миграции базы данных."
                )
            },
            503,
        )
        return
    handler._json(
        {"task": task, "events": events} if task else {"error": "Task not found"},
        200 if task else 404,
    )
