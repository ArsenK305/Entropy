"""HTTP handlers for reading and changing local memory preferences."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs

from sqlalchemy.exc import SQLAlchemyError

from entropy_app import rag
from entropy_app.http_errors import RequestBodyError
from entropy_app.private_context import (
    PrivateContextConflict,
    PrivateContextError,
    PrivateContextService,
)
from entropy_app.store import CONVERSATION_CONTEXT_MESSAGE_LIMIT, Store


SourceLister = Callable[[str, dict[str, bool] | None], list[dict]]


class MemoryRouteHandler(Protocol):
    """Small interface required by the local memory endpoints."""

    def _get_store(self) -> Store: ...

    def _json(self, payload: dict, status: int = 200) -> None: ...

    def _read_json(self, max_bytes: int = 64_000) -> object: ...

    def _discard_rejected_request_body(self, max_bytes: int = 512_000) -> None: ...

    def _has_local_browser_origin(self) -> bool: ...


def handle_memory_get(
    handler: MemoryRouteHandler,
    query_string: str,
    list_sources: SourceLister,
    model_requests_enabled: bool,
) -> None:
    """Return local files, saved selections, and configuration-only RAG status."""
    query = parse_qs(query_string)
    workspace = query.get("workspace", ["general"])[0]
    if workspace not in {"general", "career"}:
        handler._json({"error": "Рабочая область должна быть general или career."}, 400)
        return
    try:
        preferences = handler._get_store().list_memory_source_preferences(workspace)
    except SQLAlchemyError:
        handler._json({"error": "Не удалось загрузить настройки контекста."}, 503)
        return

    sources = list_sources(workspace, preferences)
    rag_endpoint_configured = rag.configured()
    rag_authentication_configured = rag.authentication_configured()
    rag_ready = rag.ready()
    handler._json(
        {
            "workspace": workspace,
            "history_limit": CONVERSATION_CONTEXT_MESSAGE_LIMIT,
            "model_requests_enabled": model_requests_enabled,
            "sources": [
                {key: value for key, value in source.items() if key != "prompt_heading"}
                for source in sources
            ],
            "dynamic_sources": [
                {
                    "id": "conversation-history",
                    "title": "История текущего диалога",
                    "enabled": True,
                    "description": (
                        f"До {CONVERSATION_CONTEXT_MESSAGE_LIMIT} предыдущих сообщений "
                        "из этого же диалога; другие диалоги не подмешиваются."
                    ),
                },
                {
                    "id": "career-rag",
                    "title": "Поиск по карьерным документам",
                    "enabled": workspace == "career" and rag_ready,
                    "endpoint_configured": rag_endpoint_configured,
                    "authentication_configured": rag_authentication_configured,
                    "connection_verified": False,
                    "description": (
                        "При поиске работы могут добавляться найденные фрагменты и источники. "
                        "Это поиск по вопросу, а не постоянная память. Адрес и токен подтверждают "
                        "только настройку; связь с n8n и Qdrant здесь не проверяется."
                    ),
                },
                {
                    "id": "telegram-product-rag",
                    "title": "Поиск по каталогу бота",
                    "enabled": rag_ready,
                    "endpoint_configured": rag_endpoint_configured,
                    "authentication_configured": rag_authentication_configured,
                    "connection_verified": False,
                    "description": (
                        "Вопросы Telegram-боту используют область entropy_product отдельно "
                        "от карьерных документов. Адрес и токен подтверждают только настройку; "
                        "связь с n8n и Qdrant здесь не проверяется."
                    ),
                },
            ],
        }
    )


def handle_memory_preference(
    handler: MemoryRouteHandler,
    list_sources: SourceLister,
) -> None:
    """Validate and persist a per-workspace choice of local context file."""
    if not handler._has_local_browser_origin():
        handler._discard_rejected_request_body()
        handler._json(
            {"error": "Настройки памяти можно менять только из локального Entropy."},
            403,
        )
        return
    try:
        payload = handler._read_json()
    except RequestBodyError as error:
        message = (
            "Запрос слишком большой."
            if error.status == 413
            else "Не удалось прочитать настройки."
        )
        handler._json({"error": message}, error.status)
        return
    except (ValueError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать настройки контекста."}, 400)
        return

    if not isinstance(payload, dict) or set(payload) != {
        "workspace",
        "source_id",
        "enabled",
    }:
        handler._json({"error": "Нужны рабочая область, источник и новое состояние."}, 400)
        return
    workspace = payload.get("workspace")
    source_id = payload.get("source_id")
    enabled = payload.get("enabled")
    if not isinstance(workspace, str) or workspace not in {"general", "career"}:
        handler._json({"error": "Рабочая область должна быть general или career."}, 400)
        return
    if not isinstance(source_id, str) or not source_id or len(source_id) > 64:
        handler._json({"error": "Неизвестный источник контекста."}, 400)
        return
    if not isinstance(enabled, bool):
        handler._json({"error": "Состояние источника должно быть true или false."}, 400)
        return

    source = next(
        (item for item in list_sources(workspace, {}) if item["id"] == source_id),
        None,
    )
    if source is None:
        handler._json({"error": "Неизвестный источник контекста."}, 400)
        return
    if enabled and (not source["available"] or not source["content"]):
        handler._json({"error": "Нельзя включить источник, если он недоступен или пуст."}, 400)
        return

    store = handler._get_store()
    try:
        store.set_memory_source_preference(workspace, source_id, enabled)
        effective = list_sources(
            workspace,
            store.list_memory_source_preferences(workspace),
        )
    except SQLAlchemyError:
        handler._json(
            {"error": "Не удалось сохранить настройку контекста. Проверь миграции базы."},
            503,
        )
        return
    updated = next(item for item in effective if item["id"] == source_id)
    handler._json(
        {
            "source_id": source_id,
            "selected": updated["selected"],
            "included": updated["included"],
        }
    )


def handle_memory_content(
    handler: MemoryRouteHandler,
    private_context_root: Path,
) -> None:
    """Save one user-owned context file through the local browser only."""
    if not handler.headers.get("Origin") or not handler._has_local_browser_origin():
        handler._discard_rejected_request_body()
        handler._json(
            {"error": "Личный контекст можно менять только из локального Entropy."},
            403,
        )
        return
    try:
        payload = handler._read_json(max_bytes=32_768)
    except RequestBodyError as error:
        message = (
            "Текст слишком большой для редактора контекста."
            if error.status == 413
            else "Не удалось прочитать текст контекста."
        )
        handler._json({"error": message}, error.status)
        return
    except (ValueError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать текст контекста."}, 400)
        return

    if not isinstance(payload, dict) or set(payload) != {
        "source_id",
        "content",
        "expected_revision",
    }:
        handler._json(
            {"error": "Нужны источник, новый текст и версия исходного файла."}, 400
        )
        return
    source_id = payload.get("source_id")
    content = payload.get("content")
    expected_revision = payload.get("expected_revision")
    if not isinstance(source_id, str) or not isinstance(content, str):
        handler._json({"error": "Источник должен быть строкой, текст — обычным текстом."}, 400)
        return
    if not isinstance(expected_revision, str):
        handler._json({"error": "Версия исходного файла не указана."}, 400)
        return

    try:
        result = PrivateContextService(private_context_root).write(
            source_id,
            content,
            expected_revision,
        )
    except PrivateContextConflict as error:
        handler._json({"error": str(error)}, 409)
        return
    except PrivateContextError as error:
        handler._json({"error": str(error)}, 400)
        return

    handler._json(
        {
            "source_id": result.source_id,
            "content_revision": result.content_revision,
            "byte_length": result.byte_length,
        }
    )
