"""HTTP handlers for the Mini App order and n8n callback routes."""

from __future__ import annotations

import hmac
import json
import os
import re
import uuid
from http.client import HTTPMessage
from typing import Protocol

from sqlalchemy.exc import SQLAlchemyError

from entropy_app import n8n
from entropy_app.http_errors import RequestBodyError
from entropy_app.miniapp import PRODUCTS_BY_ID, miniapp_preview_enabled
from entropy_app.store import IdempotencyConflict, Store


class OrderRouteHandler(Protocol):
    """Small interface required by the Mini App and callback endpoints."""

    headers: HTTPMessage

    def _get_store(self) -> Store: ...

    def _json(self, payload: dict, status: int = 200) -> None: ...

    def _read_json(self, max_bytes: int = 64_000) -> object: ...

    def _discard_rejected_request_body(self, max_bytes: int = 512_000) -> None: ...

    def _is_local_preview_request(self) -> bool: ...

    def _telegram_token_configured(self, token: str | None = None) -> bool: ...

    def _telegram_user_id(self, init_data: str, bot_token: str) -> str: ...


def handle_miniapp_order(handler: OrderRouteHandler) -> None:
    """Validate and persist a demo order, using the durable n8n outbox."""
    try:
        payload = handler._read_json()
    except RequestBodyError as error:
        message = (
            "Заказ слишком большой."
            if error.status == 413
            else "Не удалось прочитать заказ."
        )
        handler._json({"error": message}, error.status)
        return
    except (UnicodeDecodeError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать заказ."}, 400)
        return
    if not isinstance(payload, dict):
        handler._json({"error": "Заказ должен быть JSON-объектом."}, 400)
        return
    product_id = payload.get("product_id")
    if not isinstance(product_id, str) or product_id not in PRODUCTS_BY_ID:
        handler._json({"error": "Выбери товар из каталога."}, 400)
        return

    raw_request_id = payload.get("request_id")
    request_id = None
    if raw_request_id is not None:
        if not isinstance(raw_request_id, str) or len(raw_request_id) != 36:
            handler._json({"error": "Идентификатор запроса должен быть UUID."}, 400)
            return
        try:
            request_id = str(uuid.UUID(raw_request_id))
        except ValueError:
            handler._json({"error": "Идентификатор запроса должен быть UUID."}, 400)
            return

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    token_is_configured = handler._telegram_token_configured(token)
    init_data = payload.get("init_data")
    if token_is_configured and isinstance(init_data, str) and init_data:
        try:
            handler._telegram_user_id(init_data, token)
        except ValueError:
            handler._json(
                {
                    "error": (
                        "Не удалось подтвердить запуск из Telegram. "
                        "Закрой и заново открой Mini App."
                    )
                },
                401,
            )
            return
        source = "telegram_miniapp"
    elif miniapp_preview_enabled() and handler._is_local_preview_request():
        source = "miniapp_preview"
    elif token_is_configured:
        handler._json(
            {
                "error": (
                    "Не удалось подтвердить запуск из Telegram. "
                    "Закрой и заново открой Mini App."
                )
            },
            401,
        )
        return
    else:
        handler._json(
            {
                "error": (
                    "Mini App не настроен: добавь токен Telegram-бота в окружение "
                    "или включи локальный preview."
                )
            },
            503,
        )
        return

    product = PRODUCTS_BY_ID[product_id]
    order_id = str(uuid.uuid4())
    webhook_configured = n8n.configured()
    store = handler._get_store()
    try:
        order, created = store.create_order(
            order_id,
            product_id,
            product["title"],
            source,
            request_id=request_id,
            dispatch_requested=webhook_configured,
        )
        if not created:
            handler._json(
                {
                    "order": order,
                    "workflow": {
                        "status": "duplicate",
                        "configured": webhook_configured,
                        "message": (
                            "Это повтор запроса. Существующий заказ возвращён; "
                            "повторно в n8n не отправлял."
                        ),
                        "http_status": None,
                    },
                    "payment": {"status": "not_implemented"},
                    "replayed": True,
                },
                200,
            )
            return
        if webhook_configured:
            dispatch_status = "queued"
            dispatch_detail = "Заказ сохранён; передача в n8n поставлена в очередь."
            webhook_response_code = None
        else:
            dispatch_status = "not_configured"
            dispatch_detail = "Заказ сохранён; n8n webhook не настроен."
            webhook_response_code = None
            store.add_observability_event(
                order_id,
                "n8n",
                "workflow.not_configured",
                "waiting",
                dispatch_detail,
            )
    except IdempotencyConflict:
        handler._json(
            {"error": "Этот идентификатор запроса уже использован для другого товара."},
            409,
        )
        return
    except SQLAlchemyError:
        handler._json(
            {"error": "Не удалось сохранить заказ. Проверь базу данных и миграции."},
            503,
        )
        return

    handler._json(
        {
            "order": order,
            "workflow": {
                "status": dispatch_status,
                "configured": webhook_configured,
                "message": dispatch_detail,
                "http_status": webhook_response_code,
            },
            "payment": {"status": "not_implemented"},
            "replayed": False,
        },
        201,
    )


def handle_n8n_event(handler: OrderRouteHandler) -> None:
    """Authenticate, validate, and idempotently persist an n8n callback."""
    expected_token = os.environ.get("ENTROPY_N8N_EVENT_TOKEN", "").strip()
    if not n8n.event_token_configured():
        handler._discard_rejected_request_body()
        handler._json({"error": "Приём событий n8n не настроен."}, 503)
        return
    received_token = handler.headers.get("X-Entropy-Event-Token", "") or ""
    if not hmac.compare_digest(
        received_token.encode("utf-8"),
        expected_token.encode("utf-8"),
    ):
        handler._discard_rejected_request_body()
        handler._json({"error": "Недействительный токен события."}, 401)
        return

    try:
        payload = handler._read_json()
    except RequestBodyError as error:
        message = (
            "Событие слишком большое."
            if error.status == 413
            else "Не удалось прочитать событие."
        )
        handler._json({"error": message}, error.status)
        return
    except (UnicodeDecodeError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать событие."}, 400)
        return
    if not isinstance(payload, dict):
        handler._json({"error": "Событие должно быть JSON-объектом."}, 400)
        return

    correlation_id = payload.get("correlation_id")
    source = payload.get("source")
    event_type = payload.get("event_type")
    status = payload.get("status")
    detail = payload.get("detail", "")
    event_id = payload.get("event_id")
    allowed_sources = {
        "n8n",
        "entropy",
        "psyche",
        "ophira",
        "veltrics",
        "wormhole",
        "redshift",
    }
    allowed_statuses = {
        "started",
        "running",
        "accepted",
        "completed",
        "failed",
        "waiting",
        "skipped",
    }
    if (
        not isinstance(correlation_id, str)
        or len(correlation_id) > 64
        or not isinstance(source, str)
        or source not in allowed_sources
        or not isinstance(event_type, str)
        or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", event_type)
        or not isinstance(status, str)
        or status not in allowed_statuses
        or not isinstance(detail, str)
        or (
            event_id is not None
            and (
                not isinstance(event_id, str)
                or not re.fullmatch(
                    r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}",
                    event_id,
                    flags=re.ASCII,
                )
            )
        )
    ):
        handler._json({"error": "Событие не соответствует контракту."}, 400)
        return

    try:
        order_status = n8n.order_status_for_event(source, event_type, status)
    except ValueError:
        handler._json(
            {"error": "Статус не соответствует типу события workflow."},
            400,
        )
        return

    try:
        store = handler._get_store()
        if not store.get_order(correlation_id):
            handler._json({"error": "Заказ не найден."}, 404)
            return
        inserted = store.add_observability_event(
            correlation_id,
            source,
            event_type,
            status,
            detail.strip()[:500],
            order_status=order_status,
            idempotency_key=f"{source}:{event_id}" if event_id is not None else None,
        )
    except ValueError:
        handler._json({"error": "Недопустимый переход состояния заказа."}, 409)
        return
    except SQLAlchemyError:
        handler._json({"error": "Не удалось сохранить событие в базе."}, 503)
        return
    if inserted is False:
        handler._json({"accepted": True, "duplicate": True}, 200)
        return
    handler._json({"accepted": True}, 201)
