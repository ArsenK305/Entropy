"""HTTP handlers for the local Argus event stream."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Protocol
from urllib.parse import parse_qs

from sqlalchemy.exc import SQLAlchemyError

from entropy_app.store import Store


class ObservabilityRouteHandler(Protocol):
    """Small interface required by the Argus read endpoint."""

    def _json(self, payload: dict, status: int = 200) -> None: ...


def utc_day_start(utc_offset_minutes: int, current: datetime | None = None) -> str:
    """Return UTC midnight for a browser's fixed offset east of UTC."""
    if isinstance(utc_offset_minutes, bool) or not isinstance(utc_offset_minutes, int):
        raise ValueError("UTC offset must be an integer number of minutes.")
    if not -840 <= utc_offset_minutes <= 840:
        raise ValueError("UTC offset is outside the supported range.")
    browser_timezone = timezone(timedelta(minutes=utc_offset_minutes))
    moment = current or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        raise ValueError("Current time must be timezone-aware.")
    return moment.astimezone(browser_timezone).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).astimezone(timezone.utc).isoformat(timespec="seconds")


def handle_observability_get(
    handler: ObservabilityRouteHandler,
    query_string: str,
    store: Store,
    *,
    api_contract_version: int,
    runtime_mode: str,
    rag_configured: bool,
    n8n_configured: bool,
    n8n_event_token_configured: bool,
    telegram_configured: bool,
) -> None:
    """Return the recent Argus events, local-day summary, and config flags."""
    try:
        query = parse_qs(query_string)
        try:
            limit = int(query.get("limit", ["50"])[0])
        except (TypeError, ValueError):
            limit = 50
        try:
            utc_offset_minutes = int(query.get("utc_offset", ["0"])[0])
            day_start = utc_day_start(utc_offset_minutes)
        except (TypeError, ValueError):
            handler._json(
                {"error": "Часовой пояс браузера должен быть смещением от −14 до +14 часов."},
                400,
            )
            return

        handler._json(
            {
                "events": store.list_observability_events(limit),
                "summary": store.observability_summary(day_start),
                "api_contract_version": api_contract_version,
                "runtime_mode": runtime_mode,
                "rag_configured": rag_configured,
                "n8n_configured": n8n_configured,
                "n8n_event_token_configured": n8n_event_token_configured,
                "telegram_configured": telegram_configured,
            }
        )
    except SQLAlchemyError:
        handler._json(
            {"error": "Хранилище Argus недоступно. Проверь базу данных и миграции."},
            503,
        )
