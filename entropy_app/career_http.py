"""HTTP routes for the local career application tracker."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta
from typing import Protocol
from urllib.parse import parse_qs

from sqlalchemy.exc import SQLAlchemyError

from entropy_app import career
from entropy_app.http_errors import RequestBodyError
from entropy_app.idempotency import IdempotencyConflict
from entropy_app.store import Store


CAREER_APPLICATIONS_PATH = "/api/career/applications"
CAREER_APPLICATIONS_PREFIX = f"{CAREER_APPLICATIONS_PATH}/"
CAREER_ACTION_ITEMS_PATH = "/api/career/action-items"
CAREER_MESSAGE_DRAFT_SUFFIX = "/message-draft"
LOCAL_TRACKER_ERROR = (
    "Карьерный трекер доступен только из локального рабочего пространства Entropy."
)


class CareerRouteHandler(Protocol):
    """Small interface required from the HTTP server for tracker endpoints."""

    def _get_store(self) -> Store: ...

    def _json(self, payload: dict, status: int = 200) -> None: ...

    def _read_json(self, max_bytes: int = 64_000) -> object: ...

    def _discard_rejected_request_body(self, max_bytes: int = 512_000) -> None: ...

    def _has_local_browser_origin(self) -> bool: ...


def handle_career_get(
    handler: CareerRouteHandler,
    path: str,
    query_string: str = "",
) -> bool:
    """Handle a career tracker GET route; return false for other paths."""
    draft_application_id = _career_message_draft_application_id(path)
    if draft_application_id is not None:
        _get_message_draft(handler, draft_application_id, query_string)
        return True
    if path == CAREER_APPLICATIONS_PATH:
        _list_applications(handler, query_string)
        return True
    if path == CAREER_ACTION_ITEMS_PATH:
        _action_items_overview(handler, query_string)
        return True
    if path == f"{CAREER_APPLICATIONS_PATH}/summary":
        _application_summary(handler, query_string)
        return True
    action_route = _career_action_item_route(path)
    if action_route is not None and action_route[1] is None:
        _list_action_items(handler, action_route[0])
        return True
    if path.startswith(CAREER_APPLICATIONS_PREFIX) and path.endswith("/activity"):
        _application_activity(handler, path)
        return True
    return False


def _action_items_overview(handler: CareerRouteHandler, query_string: str) -> None:
    query = parse_qs(query_string, keep_blank_values=True)
    if set(query) - {"as_of_date", "limit"} or any(len(values) != 1 for values in query.values()):
        handler._json({"error": "Параметры списка следующих шагов имеют неверный формат."}, 400)
        return
    as_of_date = query.get("as_of_date", [None])[0]
    try:
        parsed_date = date.fromisoformat(as_of_date or "")
        if parsed_date.isoformat() != as_of_date:
            raise ValueError("Date is not canonical ISO format.")
    except (TypeError, ValueError):
        handler._json({"error": "Для списка следующих шагов нужна корректная дата ГГГГ-ММ-ДД."}, 400)
        return
    try:
        limit = int(query.get("limit", ["8"])[0])
    except ValueError:
        handler._json({"error": "Размер списка должен быть числом от 1 до 50."}, 400)
        return
    if not 1 <= limit <= 50:
        handler._json({"error": "Размер списка должен быть числом от 1 до 50."}, 400)
        return
    try:
        handler._json(
            handler._get_store().list_career_action_items_overview(as_of_date, limit)
        )
    except SQLAlchemyError:
        handler._json(
            {"error": "Список следующих шагов недоступен. Проверь миграции базы данных."},
            503,
        )


def _list_applications(handler: CareerRouteHandler, query_string: str) -> None:
    query = parse_qs(query_string, keep_blank_values=True)
    allowed_query = {
        "limit",
        "before_created_at",
        "before_id",
        "search",
        "conversation_id",
        "filter",
        "as_of_date",
    }
    if set(query) - allowed_query or any(len(values) != 1 for values in query.values()):
        handler._json({"error": "Параметры страницы трекера имеют неверный формат."}, 400)
        return
    search = query.get("search", [""])[0].strip()
    if len(search) > 200 or any(ord(char) < 32 for char in search):
        handler._json({"error": "Поиск должен содержать не больше 200 печатных символов."}, 400)
        return
    conversation_id = query.get("conversation_id", [None])[0]
    if conversation_id is not None and (
        not conversation_id
        or conversation_id.strip() != conversation_id
        or len(conversation_id) > 64
        or any(ord(char) < 32 or ord(char) == 127 for char in conversation_id)
    ):
        handler._json({"error": "Идентификатор беседы имеет неверный формат."}, 400)
        return
    filter_value = query.get("filter", ["all"])[0]
    if filter_value not in {
        "all",
        "follow_up",
        "follow_up_week",
        *career.CAREER_APPLICATION_STATUSES,
    }:
        handler._json({"error": "Неизвестный фильтр вакансий."}, 400)
        return

    as_of_date = query.get("as_of_date", [None])[0]
    due_by = None
    follow_up_after = None
    if filter_value in {"follow_up", "follow_up_week"}:
        try:
            parsed_date = date.fromisoformat(as_of_date or "")
            if parsed_date.isoformat() != as_of_date:
                raise ValueError("Date is not canonical ISO format.")
        except (TypeError, ValueError):
            handler._json(
                {"error": "Для фильтра даты следующего контакта нужна корректная дата ГГГГ-ММ-ДД."},
                400,
            )
            return
        if filter_value == "follow_up":
            due_by = as_of_date
        else:
            follow_up_after = as_of_date
            due_by = (parsed_date + timedelta(days=7)).isoformat()
    elif as_of_date is not None:
        handler._json({"error": "Дата нужна только для фильтров следующего контакта."}, 400)
        return

    try:
        limit = int(query.get("limit", ["100"])[0])
    except ValueError:
        handler._json({"error": "Размер страницы должен быть числом от 1 до 100."}, 400)
        return
    if not 1 <= limit <= 100:
        handler._json({"error": "Размер страницы должен быть числом от 1 до 100."}, 400)
        return

    cursor_fields = ("before_created_at", "before_id")
    cursor_values = [query.get(field, [None])[0] for field in cursor_fields]
    if any(value is not None for value in cursor_values):
        if any(not value for value in cursor_values):
            handler._json({"error": "Курсор страницы вакансий неполный."}, 400)
            return
        try:
            timestamp = cursor_values[0]
            parsed = datetime.fromisoformat(timestamp)
            if (
                parsed.tzinfo is None
                or parsed.utcoffset() != timedelta(0)
                or parsed.isoformat() != timestamp
            ):
                raise ValueError("Timestamp is not canonical UTC ISO format.")
            if str(uuid.UUID(cursor_values[1])) != cursor_values[1]:
                raise ValueError("Cursor ID is not a canonical UUID.")
        except (TypeError, ValueError):
            handler._json({"error": "Курсор страницы вакансий недействителен."}, 400)
            return

    try:
        handler._json(
            handler._get_store().list_career_applications_page(
                limit=limit,
                before_created_at=cursor_values[0],
                before_id=cursor_values[1],
                search=search,
                conversation_id=conversation_id,
                status=(
                    filter_value
                    if filter_value in career.CAREER_APPLICATION_STATUSES
                    else None
                ),
                due_by=due_by,
                follow_up_after=follow_up_after,
            )
        )
    except ValueError:
        handler._json({"error": "Курсор страницы вакансий неполный."}, 400)
    except SQLAlchemyError:
        handler._json(
            {"error": "Трекер вакансий недоступен. Проверь миграции базы данных."},
            503,
        )


def _application_summary(handler: CareerRouteHandler, query_string: str) -> None:
    query = parse_qs(query_string, keep_blank_values=True)
    if set(query) != {"as_of_date"} or len(query["as_of_date"]) != 1:
        handler._json(
            {"error": "Для сводки укажи одну локальную дату в формате ГГГГ-ММ-ДД."},
            400,
        )
        return
    as_of_date = query["as_of_date"][0]
    try:
        parsed_date = date.fromisoformat(as_of_date)
        if parsed_date.isoformat() != as_of_date:
            raise ValueError("Date is not canonical ISO format.")
    except (TypeError, ValueError):
        handler._json({"error": "Дата сводки должна быть корректной датой ГГГГ-ММ-ДД."}, 400)
        return
    try:
        handler._json(handler._get_store().career_application_summary(as_of_date))
    except SQLAlchemyError:
        handler._json(
            {"error": "Сводка трекера недоступна. Проверь миграции базы данных."},
            503,
        )


def _application_activity(handler: CareerRouteHandler, path: str) -> None:
    activity_suffix = "/activity"
    application_id = path[len(CAREER_APPLICATIONS_PREFIX):-len(activity_suffix)]
    try:
        application_id = career.normalize_career_application_id(application_id)
    except ValueError:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    try:
        events = handler._get_store().list_career_application_activity(application_id)
    except SQLAlchemyError:
        handler._json({"error": "История вакансии недоступна. Проверь миграции базы данных."}, 503)
        return
    if events is None:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    handler._json({"events": events})


def _career_action_item_route(path: str) -> tuple[str, str | None] | None:
    """Match only the collection and item paths owned by the career tracker."""
    if not path.startswith(CAREER_APPLICATIONS_PREFIX):
        return None
    segments = path[len(CAREER_APPLICATIONS_PREFIX):].split("/")
    if len(segments) == 2 and segments[1] == "action-items":
        return segments[0], None
    if len(segments) == 3 and segments[1] == "action-items":
        return segments[0], segments[2]
    return None


def _list_action_items(handler: CareerRouteHandler, raw_application_id: str) -> None:
    try:
        application_id = career.normalize_career_application_id(raw_application_id)
    except ValueError:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    try:
        items = handler._get_store().list_career_application_action_items(application_id)
    except SQLAlchemyError:
        handler._json({"error": "Следующие шаги недоступны. Проверь миграции базы данных."}, 503)
        return
    if items is None:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    handler._json({"items": items})


def handle_career_post(handler: CareerRouteHandler, path: str) -> bool:
    """Handle a career tracker POST route; return false for other paths."""
    draft_application_id = _career_message_draft_application_id(path)
    if draft_application_id is not None:
        _save_message_draft(handler, draft_application_id)
        return True
    action_route = _career_action_item_route(path)
    if action_route is not None and action_route[1] is None:
        _create_action_item(handler, action_route[0])
        return True
    if path.startswith(CAREER_APPLICATIONS_PREFIX) and path.endswith("/activity"):
        _create_activity(handler, path)
        return True
    if path == CAREER_APPLICATIONS_PATH:
        if not _require_local_origin(handler):
            return True
        _create_application(handler)
        return True
    if path == f"{CAREER_APPLICATIONS_PATH}/import":
        _import_applications(handler)
        return True
    return False


def _create_action_item(handler: CareerRouteHandler, raw_application_id: str) -> None:
    if not _require_local_origin(handler):
        return
    try:
        application_id = career.normalize_career_application_id(raw_application_id)
    except ValueError:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    try:
        payload = handler._read_json(max_bytes=8_192)
    except RequestBodyError as error:
        message = "Запрос слишком большой." if error.status == 413 else "Не удалось прочитать запрос."
        handler._json({"error": message}, error.status)
        return
    except (UnicodeDecodeError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать запрос."}, 400)
        return
    try:
        values = career.validate_career_action_item_payload(payload)
        item = handler._get_store().create_career_application_action_item(
            application_id,
            str(uuid.uuid4()),
            values,
        )
    except ValueError as error:
        handler._json({"error": str(error)}, 400)
        return
    except SQLAlchemyError:
        handler._json({"error": "Не удалось сохранить шаг. Проверь базу данных."}, 503)
        return
    if item is None:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    handler._json({"item": item}, 201)


def _require_local_origin(handler: CareerRouteHandler) -> bool:
    if handler._has_local_browser_origin():
        return True
    handler._discard_rejected_request_body()
    handler._json({"error": LOCAL_TRACKER_ERROR}, 403)
    return False


def _create_activity(handler: CareerRouteHandler, path: str) -> None:
    if not _require_local_origin(handler):
        return
    activity_suffix = "/activity"
    application_id = path[len(CAREER_APPLICATIONS_PREFIX):-len(activity_suffix)]
    try:
        application_id = career.normalize_career_application_id(application_id)
    except ValueError:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    try:
        payload = handler._read_json(max_bytes=8_192)
    except RequestBodyError as error:
        message = (
            "Запись слишком большая."
            if error.status == 413
            else "Не удалось прочитать запись."
        )
        handler._json({"error": message}, error.status)
        return
    except (UnicodeDecodeError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать запись."}, 400)
        return
    try:
        values = career.validate_activity_payload(payload)
    except ValueError as error:
        handler._json({"error": str(error)}, 400)
        return
    try:
        event = handler._get_store().add_career_application_activity(
            application_id,
            values["activity_type"],
            values["note"],
            values["request_id"],
        )
    except IdempotencyConflict:
        handler._json(
            {"error": "Этот идентификатор уже использован для другой записи."},
            409,
        )
        return
    except SQLAlchemyError:
        handler._json({"error": "Не удалось сохранить действие. Проверь базу данных."}, 503)
        return
    if event is None:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    handler._json({"event": event}, 201)


def _create_application(handler: CareerRouteHandler) -> None:
    try:
        values = career.validate_application_payload(handler._read_json(max_bytes=128_000))
        _validate_application_link(handler, values)
        application_id = str(uuid.uuid4())
        application = handler._get_store().create_career_application(application_id, values)
    except RequestBodyError as error:
        message = (
            "Запрос слишком большой."
            if error.status == 413
            else "Не удалось прочитать запрос."
        )
        handler._json({"error": message}, error.status)
        return
    except ValueError as error:
        handler._json({"error": str(error)}, 400)
        return
    except SQLAlchemyError:
        handler._json(
            {"error": "Не удалось сохранить вакансию. Проверь миграции базы данных."},
            503,
        )
        return
    handler._json({"application": application}, 201)


def _import_applications(handler: CareerRouteHandler) -> None:
    if not _require_local_origin(handler):
        return
    try:
        payload = handler._read_json(max_bytes=512_000)
    except RequestBodyError as error:
        message = (
            "Файл импорта слишком большой."
            if error.status == 413
            else "Не удалось прочитать импорт."
        )
        handler._json({"error": message}, error.status)
        return
    except (ValueError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать данные импорта."}, 400)
        return

    if not isinstance(payload, dict) or set(payload) != {"rows"}:
        handler._json({"error": "Импорт должен содержать только список строк вакансий."}, 400)
        return
    rows = payload.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        handler._json({"error": "Импортируй от 1 до 100 вакансий за один раз."}, 400)
        return

    records: list[tuple[str, dict]] = []
    errors: list[str] = []
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or set(row) != {"row_number", "values"}:
            errors.append(f"Строка данных {index}: неверный формат.")
            continue
        row_number = row.get("row_number")
        if (
            isinstance(row_number, bool)
            or not isinstance(row_number, int)
            or not 2 <= row_number <= 100_000
        ):
            errors.append(f"Строка данных {index}: неверный номер строки CSV.")
            continue
        try:
            values = career.validate_application_payload(row.get("values"))
            _validate_application_link(handler, values)
        except ValueError as error:
            errors.append(f"Строка {row_number}: {error}")
            continue
        records.append((str(uuid.uuid4()), values))

    if errors:
        details = errors[:10]
        remaining = len(errors) - len(details)
        if remaining:
            details.append(f"И ещё ошибок: {remaining}.")
        handler._json(
            {"error": "Импорт отменён. Ни одна запись не сохранена. " + " ".join(details)},
            400,
        )
        return

    try:
        applications = handler._get_store().create_career_applications(records)
    except SQLAlchemyError:
        handler._json(
            {
                "error": (
                    "Импорт не сохранён: база данных откатила всю операцию. "
                    "Проверь миграции и повтори попытку."
                )
            },
            503,
        )
        return
    handler._json({"applications": applications, "imported_count": len(applications)}, 201)


def handle_career_patch(handler: CareerRouteHandler, path: str) -> bool:
    """Handle a career tracker PATCH route; return false for other paths."""
    action_route = _career_action_item_route(path)
    if action_route is not None and action_route[1] is not None:
        _update_action_item(handler, action_route[0], action_route[1])
        return True
    if not path.startswith(CAREER_APPLICATIONS_PREFIX):
        return False
    if not _require_local_origin(handler):
        return True
    application_id = path[len(CAREER_APPLICATIONS_PREFIX):]
    try:
        application_id = career.normalize_career_application_id(application_id)
    except ValueError:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return True
    try:
        values = career.validate_application_payload(
            handler._read_json(max_bytes=128_000),
            partial=True,
        )
        _validate_application_link(handler, values)
        application = handler._get_store().update_career_application(application_id, values)
    except RequestBodyError as error:
        message = (
            "Запрос слишком большой."
            if error.status == 413
            else "Не удалось прочитать запрос."
        )
        handler._json({"error": message}, error.status)
        return True
    except ValueError as error:
        handler._json({"error": str(error)}, 400)
        return True
    except SQLAlchemyError:
        handler._json({"error": "Не удалось обновить вакансию. Проверь базу данных."}, 503)
        return True
    if application is None:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return True
    handler._json({"application": application})
    return True


def _update_action_item(
    handler: CareerRouteHandler,
    raw_application_id: str,
    raw_action_item_id: str,
) -> None:
    if not _require_local_origin(handler):
        return
    try:
        application_id = career.normalize_career_application_id(raw_application_id)
        action_item_id = career.normalize_career_action_item_id(raw_action_item_id)
    except ValueError:
        handler._json({"error": "Шаг не найден."}, 404)
        return
    try:
        payload = handler._read_json(max_bytes=4_096)
    except RequestBodyError as error:
        message = "Запрос слишком большой." if error.status == 413 else "Не удалось прочитать запрос."
        handler._json({"error": message}, error.status)
        return
    except (UnicodeDecodeError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать запрос."}, 400)
        return
    try:
        if isinstance(payload, dict) and set(payload) == {"status"}:
            values = career.validate_career_action_item_status_payload(payload)
            item = handler._get_store().update_career_application_action_item_status(
                application_id,
                action_item_id,
                values["status"],
            )
        else:
            values = career.validate_career_action_item_payload(payload)
            item = handler._get_store().update_career_application_action_item(
                application_id,
                action_item_id,
                values,
            )
    except ValueError as error:
        handler._json({"error": str(error)}, 400)
        return
    except SQLAlchemyError:
        handler._json({"error": "Не удалось обновить шаг. Проверь базу данных."}, 503)
        return
    if item is None:
        handler._json({"error": "Шаг не найден."}, 404)
        return
    handler._json({"item": item})


def handle_career_delete(handler: CareerRouteHandler, path: str) -> bool:
    """Delete one tracker entry; return false for paths owned by other routes."""
    if not path.startswith(CAREER_APPLICATIONS_PREFIX):
        return False
    if not _require_local_origin(handler):
        return True
    draft_application_id = _career_message_draft_application_id(path)
    if draft_application_id is not None:
        _delete_message_draft(handler, draft_application_id)
        return True
    application_id = path[len(CAREER_APPLICATIONS_PREFIX):]
    try:
        application_id = career.normalize_career_application_id(application_id)
    except ValueError:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return True
    try:
        handler._read_json(max_bytes=0)
        deleted = handler._get_store().delete_career_application(application_id)
    except RequestBodyError as error:
        message = "Удаление не принимает тело запроса."
        handler._json({"error": message}, error.status)
        return True
    except SQLAlchemyError:
        handler._json({"error": "Не удалось удалить вакансию. Проверь базу данных."}, 503)
        return True
    if not deleted:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return True
    handler._json({"deleted": True})
    return True


def _career_message_draft_application_id(path: str) -> str | None:
    if not path.startswith(CAREER_APPLICATIONS_PREFIX) or not path.endswith(
        CAREER_MESSAGE_DRAFT_SUFFIX
    ):
        return None
    return path[len(CAREER_APPLICATIONS_PREFIX):-len(CAREER_MESSAGE_DRAFT_SUFFIX)]


def _get_message_draft(
    handler: CareerRouteHandler,
    raw_application_id: str,
    query_string: str,
) -> None:
    if not _require_local_origin(handler):
        return
    if query_string:
        handler._json({"error": "У черновика нет параметров запроса."}, 400)
        return
    try:
        application_id = career.normalize_career_application_id(raw_application_id)
    except ValueError:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    try:
        draft = handler._get_store().get_career_application_message_draft(application_id)
    except SQLAlchemyError:
        handler._json({"error": "Черновик недоступен. Проверь миграции базы данных."}, 503)
        return
    if draft is None:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    handler._json({"draft": draft if draft["text"] is not None else None})


def _save_message_draft(handler: CareerRouteHandler, raw_application_id: str) -> None:
    if not _require_local_origin(handler):
        return
    try:
        application_id = career.normalize_career_application_id(raw_application_id)
    except ValueError:
        handler._discard_rejected_request_body()
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    try:
        payload = handler._read_json(max_bytes=16_384)
    except RequestBodyError as error:
        message = "Черновик слишком большой." if error.status == 413 else "Не удалось прочитать черновик."
        handler._json({"error": message}, error.status)
        return
    except (UnicodeDecodeError, json.JSONDecodeError):
        handler._json({"error": "Не удалось разобрать черновик."}, 400)
        return
    try:
        values = career.validate_career_message_draft_payload(payload)
        draft = handler._get_store().save_career_application_message_draft(
            application_id,
            values["text"],
        )
    except ValueError as error:
        handler._json({"error": str(error)}, 400)
        return
    except SQLAlchemyError:
        handler._json({"error": "Не удалось сохранить черновик. Проверь базу данных."}, 503)
        return
    if draft is None:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    handler._json({"draft": draft})


def _delete_message_draft(
    handler: CareerRouteHandler,
    raw_application_id: str,
) -> None:
    try:
        application_id = career.normalize_career_application_id(raw_application_id)
    except ValueError:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    try:
        handler._read_json(max_bytes=0)
        deleted = handler._get_store().delete_career_application_message_draft(
            application_id,
        )
    except RequestBodyError as error:
        handler._json({"error": "Удаление черновика не принимает тело запроса."}, error.status)
        return
    except SQLAlchemyError:
        handler._json({"error": "Не удалось удалить черновик. Проверь базу данных."}, 503)
        return
    if deleted is None:
        handler._json({"error": "Вакансия не найдена."}, 404)
        return
    handler._json({"deleted": True})


def _validate_application_link(handler: CareerRouteHandler, values: dict) -> None:
    conversation_id = values.get("conversation_id")
    if conversation_id and not handler._get_store().conversation_exists(conversation_id):
        raise ValueError(
            "Связанный разбор не найден. Обнови страницу и выбери существующий разбор."
        )
