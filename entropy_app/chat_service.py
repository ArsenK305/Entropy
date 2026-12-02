"""Application service for one persisted Entropy chat turn."""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Callable
from typing import Any

from entropy_app.career_context import (
    CAREER_TRACKER_UNAVAILABLE_REPLY,
    CareerTrackerContextUnavailable,
)


LOGGER = logging.getLogger(__name__)


def _strip_model_source_footer(reply: str) -> str:
    """Keep RAG source citations server-owned instead of trusting model text."""
    source_titles = (
        "источники rag",
        "rag sources",
        "источники",
        "sources",
    )
    lines = reply.splitlines()
    for index, line in enumerate(lines):
        # Models sometimes format a footer as a Markdown heading, quote, or
        # bullet. Normalize those wrappers before deciding whether the line
        # contains citations that must be replaced by backend-validated ones.
        heading = line.strip().lstrip("#>*`~–—- \t_").rstrip("*_`~ \t").casefold()
        if any(
            heading == title
            or re.match(rf"^{re.escape(title)}(?=$|[:：–—-]|\s+[–—-])", heading)
            for title in source_titles
        ):
            return "\n".join(lines[:index]).rstrip()
    return reply.rstrip()


def _try_failure_write(turn_id: str, action: str, write: Callable[[], object]) -> bool:
    """Attempt to record a failure without masking the original exception."""
    try:
        write()
    except Exception as error:
        # Exception messages can contain user text, provider responses, or secrets.
        LOGGER.error(
            "Could not persist chat failure for turn %s (%s: %s).",
            turn_id,
            action,
            type(error).__name__,
        )
        return False
    return True


def process_chat_turn(
    turn_id: str,
    conversation_id: str,
    request_text: str,
    workspace: str = "general",
    entropy_output_tokens: int | None = None,
    veltrics_output_tokens: int | None = None,
    psyche_output_tokens: int | None = None,
    follow_up_task_id: str | None = None,
    *,
    store: Any,
    agents: Any,
    load_project_context: Callable[[str], str],
    load_career_rag_context: Callable[[str], tuple[str, list[str]]],
    task_follow_up_context: Callable[[dict], dict[str, str]],
    load_psyche_context: Callable[[], str],
    format_psyche_review: Callable[[dict], str],
    load_career_tracker_context: Callable[[], str] | None = None,
) -> None:
    """Run the bounded Entropy → Veltrics → Psyche flow without HTTP concerns."""
    task_id = None
    task_created = False
    try:
        tracker_context = ""
        if workspace == "career" and load_career_tracker_context is not None:
            try:
                tracker_context = load_career_tracker_context()
            except CareerTrackerContextUnavailable:
                store.complete_chat_turn(
                    turn_id,
                    conversation_id,
                    CAREER_TRACKER_UNAVAILABLE_REPLY,
                )
                return
        project_context = load_project_context(workspace)
        career_sources = []
        retrieved_reference_context = ""
        if workspace == "career":
            retrieved_reference_context, career_sources = load_career_rag_context(request_text)
        conversation_context = store.list_conversation_context(conversation_id, turn_id)
        if tracker_context:
            conversation_context.append({
                "speaker": "Контекст карьерного трекера",
                "body": tracker_context,
            })
        previous_task = store.get_task(follow_up_task_id) if follow_up_task_id else None
        if previous_task and previous_task.get("conversation_id") == conversation_id:
            conversation_context.append(task_follow_up_context(previous_task))
        decision = agents.route_message(
            request_text,
            project_context,
            conversation_context,
            workspace=workspace,
            output_token_limit=entropy_output_tokens,
            retrieved_reference_context=retrieved_reference_context,
        )
        if workspace == "career":
            reply_text = _strip_model_source_footer(
                str(decision.get("reply", "Понял тебя."))
            )
            if career_sources:
                reply_text += "\n\nИсточники RAG: " + "; ".join(career_sources)
            decision["reply"] = reply_text
        title = decision.get("conversation_title")
        if workspace == "career":
            decision["delegate_to_veltrics"] = False
        reply = str(decision.get("reply", "Понял тебя.")).strip()
        if not decision.get("delegate_to_veltrics"):
            store.complete_chat_turn(
                turn_id,
                conversation_id,
                reply,
                task_id=follow_up_task_id,
                title=title,
            )
            return

        if isinstance(title, str) and title.strip():
            store.rename_conversation(conversation_id, title)

        task_id = str(uuid.uuid4())
        store.create_task(task_id, conversation_id, request_text)
        task_created = True
        if previous_task and previous_task.get("conversation_id") == conversation_id:
            store.add_event(
                follow_up_task_id,
                "Kars",
                f"Продолжил задачу; создана связанная задача {task_id}.",
                event_type="task.follow_up.linked",
            )
            store.add_event(
                task_id,
                "Entropy",
                f"Продолжение задачи {follow_up_task_id}.",
                event_type="task.follow_up.created",
            )
        store.set_turn_status(turn_id, "delegating", task_id=task_id)
        store.add_event(
            task_id,
            "Redshift",
            "Задача поставлена в очередь.",
            event_type="task.queued",
        )
        store.set_task_status(task_id, "planning")
        plan = {
            "summary": decision.get("summary", reply),
            "goal": decision.get("goal", request_text),
            "steps": decision.get("steps", []),
            "developer_task": decision.get("developer_task", request_text),
        }
        store.set_task_result(task_id, json.dumps({"plan": plan}, ensure_ascii=False))
        model_name = getattr(agents, "model", "демо")
        store.add_event(
            task_id,
            "Entropy",
            f"План сформирован через {model_name}.",
            event_type="task.plan.ready",
        )
        store.add_message(conversation_id, "Entropy", reply, task_id, turn_id)
        store.add_event(
            task_id,
            "Entropy",
            "План готов. Передаю подзадачу Veltrics.",
            event_type="task.delegation.started",
        )
        store.set_task_status(task_id, "running")
        if agents.mode == "openai-live":
            veltrics_model = getattr(agents, "veltrics_model", agents.model)
            detail = (
                f"Отправляю подзадачу модели {veltrics_model} с выбранным "
                "текстовым контекстом; прямого доступа к диску нет."
            )
        else:
            detail = "Демо-режим: запускаю синтетический handoff без вызова модели."
        store.add_event(task_id, "Veltrics", detail, event_type="task.developer.started")
        result = agents.do_developer_task(
            request_text,
            plan,
            project_context,
            conversation_context,
            output_token_limit=veltrics_output_tokens,
        )
        store.set_task_result(
            task_id,
            json.dumps({"plan": plan, "developer_result": result}, ensure_ascii=False),
        )
        store.add_message(conversation_id, "Veltrics", result, task_id, turn_id)
        store.add_event(
            task_id,
            "Veltrics",
            "Ответ модели готов; автоматические изменения файлов не применялись."
            if agents.mode == "openai-live"
            else "Синтетический демо-результат готов; модель не вызывалась, файлы проекта не изменялись.",
            event_type="task.developer.completed",
        )
        store.add_event(
            task_id,
            "Psyche",
            "Проверяю предложение Veltrics по правилам проекта.",
            event_type="task.review.started",
        )
        store.add_observability_event(
            task_id,
            "psyche",
            "agent.review.started",
            "running",
            "Psyche начала проверку предложения Veltrics.",
        )
        try:
            review_data = agents.review_developer_task(
                request_text,
                plan,
                result,
                load_psyche_context(),
                output_token_limit=psyche_output_tokens,
            )
            psyche_review = {
                "status": "completed",
                "mode": agents.mode,
                **review_data,
            }
            psyche_message = format_psyche_review(psyche_review)
            store.add_message(conversation_id, "Psyche", psyche_message, task_id, turn_id)
            store.add_event(
                task_id,
                "Psyche",
                f"Проверка завершена: {review_data['summary'][:240]}",
                event_type="task.review.completed",
            )
            store.add_observability_event(
                task_id,
                "psyche",
                "agent.review.completed",
                "completed",
                f"Проверка завершена; вердикт: {review_data['verdict']}.",
            )
        except Exception:
            # The reviewer is advisory: an unavailable review must not erase
            # a useful proposal.
            psyche_review = {
                "status": "unavailable",
                "mode": agents.mode,
                "verdict": None,
                "summary": "Psyche не завершила проверку; предложение Veltrics сохранено отдельно.",
                "findings": [],
            }
            store.add_event(
                task_id,
                "Psyche",
                "Проверка недоступна; результат Veltrics не изменён.",
                event_type="task.review.unavailable",
            )
            store.add_observability_event(
                task_id,
                "psyche",
                "agent.review.failed",
                "failed",
                "Psyche review недоступен; результат Veltrics сохранён.",
            )

        if psyche_review["status"] == "unavailable":
            final = (
                "Veltrics подготовил предложение. Psyche не смогла его проверить; "
                "посмотри предложение и ход сбоя в карточке задачи."
            )
        elif psyche_review["mode"] == "local-demo":
            final = (
                "Демо-handoff завершён синтетическим ответом. Psyche выполнила "
                "только помеченную демо-проверку; модель не вызывалась, файлы "
                "проекта не изменялись."
            )
        elif psyche_review["verdict"] == "blocked":
            final = (
                "Psyche нашла критический риск в предложении Veltrics. Не применяй "
                "его до разбора замечания в карточке задачи; файлы не менялись."
            )
        elif psyche_review["verdict"] == "needs_revision":
            final = (
                "Veltrics подготовил предложение; Psyche нашла пункты для "
                "доработки. Посмотри review в карточке задачи; код не применялся."
            )
        else:
            final = (
                "Veltrics подготовил предложение; Psyche проверила его текст и не "
                "нашла существенных замечаний. Автоматические изменения проекта "
                "не применялись."
            )
        store.complete_chat_task(
            task_id,
            turn_id,
            conversation_id,
            json.dumps(
                {"plan": plan, "developer_result": result, "psyche_review": psyche_review},
                ensure_ascii=False,
            ),
            final,
        )
    except Exception as exc:
        error_kind = type(exc).__name__[:80] or "UnknownError"
        LOGGER.error(
            "Chat turn %s failed (%s); exception details are omitted.",
            turn_id,
            error_kind,
        )
        message = (
            "Не удалось обработать запрос. Попробуй ещё раз; "
            "если ошибка повторится, проверь настройки и события Argus."
        )
        failure_task_id = follow_up_task_id
        if task_id and task_created:
            failure_task_id = task_id
        elif task_id:
            # A database error may happen while create_task commits. Recheck
            # before attaching a possibly absent task to the failed turn.
            try:
                created_task = store.get_task(task_id)
            except Exception as error:
                LOGGER.error(
                    "Could not inspect task after chat failure for turn %s (%s).",
                    turn_id,
                    type(error).__name__,
                )
            else:
                if (
                    created_task
                    and created_task.get("conversation_id") == conversation_id
                ):
                    failure_task_id = task_id
        _try_failure_write(
            turn_id,
            "turn failure",
            lambda: store.fail_chat_turn(
                turn_id,
                conversation_id,
                error_kind,
                message,
                task_id=failure_task_id,
            ),
        )
        _try_failure_write(
            turn_id,
            "Argus event",
            lambda: store.add_observability_event(
                task_id or turn_id,
                "entropy",
                "chat.turn.failed",
                "failed",
                f"Обработка сообщения не завершена ({error_kind}).",
                idempotency_key=f"chat.turn.failed:{turn_id}",
            ),
        )
        if follow_up_task_id and not task_created:
            _try_failure_write(
                turn_id,
                "follow-up task event",
                lambda: store.add_event(
                    follow_up_task_id,
                    "Argus",
                    f"Продолжение не обработано из-за ошибки типа {error_kind}; детали скрыты.",
                ),
            )
