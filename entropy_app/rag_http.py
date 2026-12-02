"""HTTP request handling for retrieval-augmented search."""

from __future__ import annotations

import json
import logging
from typing import Protocol

from sqlalchemy.exc import SQLAlchemyError

from entropy_app import rag
from entropy_app.http_errors import RequestBodyError
from entropy_app.store import Store

logger = logging.getLogger(__name__)

_RAG_FAILURE_LABELS = {
    "timeout": "истёк тайм-аут обращения к n8n",
    "connection_error": "не удалось подключиться к n8n",
    "request_error": "не удалось отправить запрос к n8n",
    "response_too_large": "ответ n8n превысил допустимый размер",
    "invalid_json": "n8n вернул некорректный JSON",
    "invalid_response": "n8n вернул ответ неверного формата",
    "upstream_error": "поиск временно недоступен",
}


class RagRouteHandler(Protocol):
    """Small interface required by the RAG search endpoint."""

    def _get_store(self) -> Store: ...

    def _json(self, payload: dict, status: int = 200) -> None: ...

    def _read_json(self, max_bytes: int = 64_000) -> object: ...


def _record_search_event(
    handler: RagRouteHandler,
    *,
    scope: str,
    event_type: str,
    status: str,
    detail: str,
) -> None:
    try:
        handler._get_store().add_observability_event(
            None,
            "rag",
            event_type,
            status,
            detail,
        )
    except SQLAlchemyError as error:
        # Keep the request outcome visible without logging user content,
        # SQL parameters, or database connection details.
        logger.warning(
            "RAG search event could not be stored "
            "(scope=%s, event_type=%s, error_type=%s).",
            scope,
            event_type,
            type(error).__name__,
        )


def handle_rag_search(handler: RagRouteHandler) -> None:
    """Validate a scoped search request and return safe user-facing errors."""
    try:
        payload = handler._read_json()
    except RequestBodyError as error:
        message = (
            "Запрос RAG слишком большой."
            if error.status == 413
            else "Не удалось прочитать запрос RAG."
        )
        handler._json({"error": message}, error.status)
        return
    except (UnicodeDecodeError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать запрос RAG."}, 400)
        return
    if not isinstance(payload, dict):
        handler._json({"error": "Запрос RAG должен быть JSON-объектом."}, 400)
        return

    scope = payload.get("scope")
    question = payload.get("question")
    if not isinstance(scope, str) or scope not in {"career", "entropy_product"}:
        handler._json({"error": "Укажи область career или entropy_product."}, 400)
        return
    if not isinstance(question, str) or not question.strip() or len(question) > 2_000:
        handler._json({"error": "Вопрос должен содержать от 1 до 2000 символов."}, 400)
        return

    try:
        result = rag.search(scope, question)
    except rag.RagNotConfigured:
        _record_search_event(
            handler,
            scope=scope,
            event_type="rag.search.failed",
            status="failed",
            detail=f"RAG search failed: область {scope}, поиск не настроен.",
        )
        message = (
            "Поиск RAG не настроен. Задай ENTROPY_RAG_SEARCH_WEBHOOK_URL."
            if not rag.configured()
            else "Не задан токен webhook RAG. Настрой ENTROPY_RAG_WEBHOOK_TOKEN."
        )
        handler._json({"error": message}, 503)
        return
    except rag.RagError as error:
        if error.failure_code == "http_status" and error.upstream_status is not None:
            failure_detail = f"n8n вернул HTTP {error.upstream_status}"
        else:
            failure_detail = _RAG_FAILURE_LABELS.get(
                error.failure_code, _RAG_FAILURE_LABELS["upstream_error"]
            )
        logger.warning(
            "RAG search failed (scope=%s, failure_code=%s, upstream_status=%s).",
            scope,
            error.failure_code,
            error.upstream_status,
        )
        _record_search_event(
            handler,
            scope=scope,
            event_type="rag.search.failed",
            status="failed",
            detail=f"RAG search failed: область {scope}, {failure_detail}.",
        )
        handler._json(
            {"error": "Поиск RAG временно недоступен или вернул некорректный ответ."},
            502,
        )
        return

    if result["results"]:
        event_type = "rag.search.completed"
        detail = f"RAG search завершён: область {scope}, найдено источников {len(result['results'])}."
    else:
        event_type = "rag.search.empty"
        detail = f"RAG search завершён без результатов: область {scope}."
    _record_search_event(
        handler,
        scope=scope,
        event_type=event_type,
        status="completed",
        detail=detail,
    )
    handler._json(result)
