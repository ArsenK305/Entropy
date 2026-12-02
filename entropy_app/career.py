"""Validation and shared rules for the local career application tracker."""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from datetime import date
from urllib.parse import urlparse
from uuid import UUID


CAREER_APPLICATION_STATUSES = (
    "saved",
    "preparing",
    "applied",
    "interview",
    "offer",
    "rejected",
    "no_response",
    "withdrawn",
    "archived",
)
CAREER_SUBMITTED_STATUSES = (
    "applied",
    "interview",
    "offer",
    "rejected",
    "no_response",
    "withdrawn",
)
CAREER_ACTIVITY_TYPES = (
    "contact",
    "interview",
    "research",
    "follow_up",
    "other",
)
CAREER_ACTION_ITEM_STATUSES = ("planned", "completed", "cancelled")
CAREER_MESSAGE_DRAFT_LIMIT = 2_000
CAREER_APPLICATION_SEARCH_FIELDS = (
    "company",
    "job_title",
    "job_description",
    "location",
    "contact_name",
    "contact_email",
    "notes",
)
_CAREER_SEARCH_FIELD_SEPARATOR = "\ue000"

_CAREER_APPLICATION_FIELDS: dict[str, int] = {
    "company": 160,
    "job_title": 160,
    "job_description": 12_000,
    "source_url": 2_048,
    "contact_name": 120,
    "contact_email": 254,
    "contact_url": 2_048,
    "location": 160,
    "salary_range": 120,
    "notes": 4_000,
}
_CAREER_APPLICATION_FIELD_LABELS = {
    "company": "название компании",
    "job_title": "название должности",
    "job_description": "описание вакансии",
    "source_url": "ссылка на вакансию",
    "contact_name": "имя контакта",
    "contact_email": "email контакта",
    "contact_url": "ссылка на профиль контакта",
    "location": "местоположение",
    "salary_range": "зарплата",
    "notes": "заметки",
}
_PREFIXED_CAREER_UUID = re.compile(
    r"^entropy-career-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.ASCII,
)
_LOCAL_WEB_HOST_SUFFIXES = (
    "localhost",
    "local",
    "internal",
    "test",
    "example",
    "invalid",
    "home.arpa",
)


def _is_public_web_hostname(host: str) -> bool:
    """Reject local names and IP literals for tracker links opened by users."""
    try:
        normalized = host.encode("idna").decode("ascii").casefold().rstrip(".")
    except UnicodeError:
        return False
    if not normalized or len(normalized) > 253 or "." not in normalized:
        return False

    labels = normalized.split(".")
    if any(
        not label
        or len(label) > 63
        or label.startswith("-")
        or label.endswith("-")
        or not re.fullmatch(r"[a-z0-9-]+", label, flags=re.ASCII)
        for label in labels
    ):
        return False

    # Browsers canonicalize unusual numeric forms such as 127.1 or 0x7f.1 to
    # loopback IPs, so reject number-like final labels as well as normal IPs.
    final_label = labels[-1]
    is_numeric_host_part = final_label.isdigit() or (
        final_label.startswith("0x")
        and len(final_label) > 2
        and all(character in "0123456789abcdef" for character in final_label[2:])
    )
    if is_numeric_host_part:
        return False
    try:
        ipaddress.ip_address(normalized)
    except ValueError:
        pass
    else:
        return False

    return not any(
        normalized == suffix or normalized.endswith(f".{suffix}")
        for suffix in _LOCAL_WEB_HOST_SUFFIXES
    )


def is_valid_contact_email(value: str) -> bool:
    """Accept a conservative, public email address suitable for a mailto link."""
    if not value or len(value) > 254 or any(char.isspace() or ord(char) < 32 for char in value):
        return False
    local, separator, domain = value.rpartition("@")
    if not separator or not local or len(local) > 64 or "@" in local:
        return False
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return False
    if not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+", local, flags=re.ASCII):
        return False
    return _is_public_web_hostname(domain)


def normalize_career_application_id(application_id: object) -> str:
    """Validate IDs while preserving the earlier prefixed UUID format."""
    if not isinstance(application_id, str):
        raise ValueError("Career application ID must be a string.")
    if _PREFIXED_CAREER_UUID.fullmatch(application_id):
        return application_id
    try:
        return str(UUID(application_id))
    except (TypeError, ValueError, AttributeError) as error:
        raise ValueError("Career application ID is invalid.") from error


def normalize_career_action_item_id(action_item_id: object) -> str:
    """Validate action-item IDs as canonical UUIDs."""
    if not isinstance(action_item_id, str):
        raise ValueError("Career action item ID must be a string.")
    try:
        normalized = str(UUID(action_item_id))
    except (TypeError, ValueError, AttributeError) as error:
        raise ValueError("Career action item ID is invalid.") from error
    if normalized != action_item_id:
        raise ValueError("Career action item ID is invalid.")
    return normalized


def normalize_career_search_text(value: str) -> str:
    """Apply the same locale-independent search normalization to input and rows."""
    normalized = unicodedata.normalize("NFKC", value).casefold()
    # Escape the reserved delimiter so a query cannot accidentally span fields.
    return normalized.replace(_CAREER_SEARCH_FIELD_SEPARATOR, _CAREER_SEARCH_FIELD_SEPARATOR * 2)


def career_application_search_key(values: object) -> str:
    """Build the private, deterministic search key for searchable application fields."""
    if not isinstance(values, dict):
        raise ValueError("Career application search values must be an object.")
    searchable_parts = []
    for field in CAREER_APPLICATION_SEARCH_FIELDS:
        value = values.get(field)
        if isinstance(value, str) and value.strip():
            searchable_parts.append(normalize_career_search_text(value.strip()))
    return _CAREER_SEARCH_FIELD_SEPARATOR.join(searchable_parts)


def validate_application_payload(
    payload: object,
    *,
    partial: bool = False,
) -> dict[str, str | int | None]:
    """Normalize client input and reject fields outside the tracker contract."""
    if not isinstance(payload, dict):
        raise ValueError("Данные вакансии должны быть JSON-объектом.")

    allowed = set(_CAREER_APPLICATION_FIELDS) | {
        "status", "conversation_id", "follow_up_date", "interest_rating"
    }
    unknown = set(payload) - allowed
    if unknown:
        raise ValueError("В запросе есть неизвестные поля.")
    if not payload:
        raise ValueError("Укажи хотя бы одно поле вакансии.")

    normalized: dict[str, str | int | None] = {}
    for field, maximum in _CAREER_APPLICATION_FIELDS.items():
        if field not in payload:
            continue
        value = payload[field]
        label = _CAREER_APPLICATION_FIELD_LABELS[field]
        if not isinstance(value, str):
            raise ValueError(f"Поле «{label}» должно быть текстом.")
        if "\x00" in value:
            raise ValueError(f"Поле «{label}» содержит недопустимый нулевой символ.")
        value = value.strip()
        if len(value) > maximum:
            raise ValueError(f"Поле «{label}» превышает лимит {maximum} символов.")
        if field in {"company", "job_title"} and not value:
            raise ValueError("Укажи компанию и название должности.")
        normalized[field] = value

    if not partial:
        if not normalized.get("company") or not normalized.get("job_title"):
            raise ValueError("Укажи компанию и название должности.")
        normalized.setdefault("source_url", "")
        normalized.setdefault("job_description", "")
        normalized.setdefault("contact_name", "")
        normalized.setdefault("contact_email", "")
        normalized.setdefault("contact_url", "")
        normalized.setdefault("location", "")
        normalized.setdefault("salary_range", "")
        normalized.setdefault("notes", "")
        normalized.setdefault("conversation_id", None)
        normalized.setdefault("follow_up_date", None)
        normalized.setdefault("interest_rating", None)

    if "follow_up_date" in payload:
        value = payload["follow_up_date"]
        if value is None:
            normalized["follow_up_date"] = None
        elif isinstance(value, str):
            value = value.strip()
            if not value:
                normalized["follow_up_date"] = None
            else:
                try:
                    parsed_date = date.fromisoformat(value)
                except ValueError as error:
                    raise ValueError("Дата следующего контакта должна быть корректной датой.") from error
                if parsed_date.isoformat() != value:
                    raise ValueError("Дата следующего контакта должна быть в формате ГГГГ-ММ-ДД.")
                normalized["follow_up_date"] = value
        else:
            raise ValueError("Дата следующего контакта должна быть текстом или пустой.")

    if "interest_rating" in payload:
        value = payload["interest_rating"]
        if value is None or value == "":
            normalized["interest_rating"] = None
        elif isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 5:
            normalized["interest_rating"] = value
        else:
            raise ValueError("Оценка интереса должна быть целым числом от 1 до 5 или пустой.")

    if "status" in payload:
        status = payload["status"]
        if not isinstance(status, str) or status not in CAREER_APPLICATION_STATUSES:
            raise ValueError("Выбери этап из списка.")
        normalized["status"] = status
    elif not partial:
        normalized["status"] = "saved"

    url_fields = {
        "source_url": "Ссылка на вакансию должна вести на внешний сайт по HTTPS.",
        "contact_url": "Ссылка на профиль контакта должна вести на внешний сайт по HTTPS.",
    }
    for field, error_message in url_fields.items():
        candidate = normalized.get(field)
        if not candidate:
            continue
        try:
            parsed = urlparse(candidate)
            host = parsed.hostname
            port = parsed.port
        except ValueError as error:
            raise ValueError(error_message) from error
        if (
            parsed.scheme != "https"
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or port not in {None, 443}
            or not _is_public_web_hostname(host)
            or any(char.isspace() or char == "\\" or ord(char) < 32 for char in candidate)
        ):
            raise ValueError(error_message)

    contact_email = normalized.get("contact_email")
    if contact_email and not is_valid_contact_email(contact_email):
        raise ValueError("Укажи корректный публичный email контакта.")

    if "conversation_id" in payload:
        conversation_id = payload["conversation_id"]
        if conversation_id is not None:
            if (
                not isinstance(conversation_id, str)
                or len(conversation_id) > 64
                or not (
                    conversation_id == "entropy-career-workspace"
                    or _PREFIXED_CAREER_UUID.fullmatch(conversation_id)
                )
            ):
                raise ValueError("Не удалось связать вакансию с разбором.")
        normalized["conversation_id"] = conversation_id

    return normalized


def validate_activity_payload(payload: object) -> dict[str, str | None]:
    """Validate a short, user-entered activity note for a career application."""
    allowed_fields = {"activity_type", "note", "request_id"}
    required_fields = {"activity_type", "note"}
    if (
        not isinstance(payload, dict)
        or not required_fields.issubset(payload)
        or not set(payload).issubset(allowed_fields)
    ):
        raise ValueError("Запись должна содержать тип действия и заметку.")
    activity_type = payload["activity_type"]
    note = payload["note"]
    if not isinstance(activity_type, str) or activity_type not in CAREER_ACTIVITY_TYPES:
        raise ValueError("Выбери тип действия из списка.")
    if not isinstance(note, str):
        raise ValueError("Заметка должна быть текстом.")
    note = note.strip()
    if not note:
        raise ValueError("Добавь короткую заметку о действии.")
    if len(note) > 1_000:
        raise ValueError("Заметка не должна превышать 1000 символов.")
    if "\x00" in note:
        raise ValueError("Заметка содержит недопустимый нулевой символ.")

    request_id = payload.get("request_id")
    if request_id is not None:
        if not isinstance(request_id, str) or len(request_id) != 36:
            raise ValueError("Идентификатор записи должен быть UUID.")
        try:
            canonical_request_id = str(UUID(request_id))
        except ValueError as error:
            raise ValueError("Идентификатор записи должен быть UUID.") from error
        if canonical_request_id != request_id:
            raise ValueError("Идентификатор записи должен быть каноническим UUID.")

    return {
        "activity_type": activity_type,
        "note": note,
        "request_id": request_id,
    }


def validate_career_action_item_payload(payload: object) -> dict[str, str]:
    """Validate a planned action and normalize its title and due date."""
    if (
        not isinstance(payload, dict)
        or set(payload) != {"title", "due_date"}
    ):
        raise ValueError("Укажи следующий шаг и дату, к которой его нужно выполнить.")

    title = payload["title"]
    if not isinstance(title, str):
        raise ValueError("Название шага должно быть текстом.")
    title = title.strip()
    if not title:
        raise ValueError("Название шага не должно быть пустым.")
    if len(title) > 160:
        raise ValueError("Название шага не должно превышать 160 символов.")
    if "\x00" in title:
        raise ValueError("Название шага содержит недопустимый нулевой символ.")

    due_date = payload["due_date"]
    if not isinstance(due_date, str):
        raise ValueError("Укажи дату в формате ГГГГ-ММ-ДД.")
    try:
        parsed_date = date.fromisoformat(due_date)
    except ValueError as error:
        raise ValueError("Укажи корректную дату в формате ГГГГ-ММ-ДД.") from error
    if parsed_date.isoformat() != due_date:
        raise ValueError("Укажи дату в формате ГГГГ-ММ-ДД.")

    return {"title": title, "due_date": due_date}


def validate_career_action_item_status_payload(payload: object) -> dict[str, str]:
    """Validate the state-only update contract for a planned action."""
    if not isinstance(payload, dict) or set(payload) != {"status"}:
        raise ValueError("Для изменения шага укажи его статус.")
    status = payload["status"]
    if not isinstance(status, str) or status not in CAREER_ACTION_ITEM_STATUSES:
        raise ValueError("Выбери состояние шага из списка.")
    return {"status": status}


def validate_career_message_draft_payload(payload: object) -> dict[str, str]:
    """Validate an editable message draft without normalizing its text."""
    if not isinstance(payload, dict) or set(payload) != {"text"}:
        raise ValueError("Черновик должен содержать только поле с текстом.")
    message = payload["text"]
    if not isinstance(message, str):
        raise ValueError("Текст черновика должен быть строкой.")
    if not message.strip():
        raise ValueError("Добавь текст черновика или удали его.")
    if len(message) > CAREER_MESSAGE_DRAFT_LIMIT:
        raise ValueError(
            f"Черновик не должен превышать {CAREER_MESSAGE_DRAFT_LIMIT} символов."
        )
    if "\x00" in message:
        raise ValueError("Черновик содержит недопустимый нулевой символ.")
    return {"text": message}
