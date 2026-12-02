"""SQLAlchemy-backed persistence for workspace, order, and event state."""

from __future__ import annotations

from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection

from entropy_app.career_store import CareerApplicationStore
from entropy_app.chat_turn_store import ChatTurnJobStore
from entropy_app.conversation_store import (
    CONVERSATION_CONTEXT_MESSAGE_LIMIT,
    ConversationStore,
)
from entropy_app.idempotency import IdempotencyConflict
from entropy_app.observability_store import ObservabilityStore
from entropy_app.order_store import OrderStore
from entropy_app.task_status import TASK_TRANSITIONS as TASK_STATUS_TRANSITIONS
from entropy_app.task_store import TaskStore
from entropy_app.time_utils import now

__all__ = [
    "CONVERSATION_CONTEXT_MESSAGE_LIMIT",
    "IdempotencyConflict",
    "Store",
    "now",
]

class Store:
    ORDER_TRANSITIONS = OrderStore.ORDER_TRANSITIONS
    TASK_TRANSITIONS = TASK_STATUS_TRANSITIONS

    def __init__(self, engine: Engine):
        self.engine = engine
        self._chat_turn_jobs = ChatTurnJobStore(engine)
        self._conversations = ConversationStore(engine)
        self._career_applications = CareerApplicationStore(engine)
        self._observability = ObservabilityStore(engine)
        self._orders = OrderStore(engine)
        self._tasks = TaskStore(engine)

    def list_memory_source_preferences(self, workspace: str) -> dict[str, bool]:
        with self.engine.connect() as db:
            rows = db.execute(
                text(
                    """
                    SELECT source_id, enabled
                    FROM memory_source_preferences
                    WHERE workspace=:workspace
                    """
                ),
                {"workspace": workspace},
            ).mappings().all()
        return {row["source_id"]: bool(row["enabled"]) for row in rows}

    def set_memory_source_preference(
        self,
        workspace: str,
        source_id: str,
        enabled: bool,
    ) -> None:
        with self.engine.begin() as db:
            db.execute(
                text(
                    """
                    INSERT INTO memory_source_preferences (workspace, source_id, enabled, updated_at)
                    VALUES (:workspace, :source_id, :enabled, :updated_at)
                    ON CONFLICT (workspace, source_id) DO UPDATE
                    SET enabled=:enabled, updated_at=:updated_at
                    """
                ),
                {
                    "workspace": workspace,
                    "source_id": source_id,
                    "enabled": enabled,
                    "updated_at": now(),
                },
            )

    def ensure_conversation(self, conversation_id: str, title: str) -> None:
        self._conversations.ensure_conversation(conversation_id, title)

    def create_chat_turn(
        self,
        turn_id: str,
        conversation_id: str,
        request: str,
        title: str,
        task_id: str | None = None,
        client_request_id: str | None = None,
        job_payload: dict | None = None,
    ) -> str | None:
        return self._chat_turn_jobs.create_chat_turn(
            turn_id, conversation_id, request, title, task_id, client_request_id, job_payload
        )

    def list_queued_chat_turn_jobs(self) -> list[dict]:
        return self._chat_turn_jobs.list_queued_chat_turn_jobs()

    def list_recent_turns(self) -> list[dict]:
        return self._chat_turn_jobs.list_recent_turns()

    def claim_chat_turn_job(self, turn_id: str) -> bool | None:
        return self._chat_turn_jobs.claim_chat_turn_job(turn_id)

    def get_chat_turn_status(self, turn_id: str) -> str | None:
        return self._chat_turn_jobs.get_chat_turn_status(turn_id)

    def get_chat_turn_result(self, turn_id: str) -> dict | None:
        return self._chat_turn_jobs.get_chat_turn_result(turn_id)

    def finish_chat_turn_job(self, turn_id: str, status: str) -> bool:
        return self._chat_turn_jobs.finish_chat_turn_job(turn_id, status)

    def interrupt_queued_chat_turn_job(self, turn_id: str, reason: str) -> bool:
        return self._chat_turn_jobs.interrupt_queued_chat_turn_job(turn_id, reason)

    def get_chat_turn_by_request_id(self, client_request_id: str) -> dict | None:
        return self._chat_turn_jobs.get_chat_turn_by_request_id(client_request_id)

    @staticmethod
    def _chat_job_identity(job_payload: dict | None) -> dict | None:
        return ChatTurnJobStore._chat_job_identity(job_payload)

    @classmethod
    def ensure_same_chat_request(
        cls,
        existing: dict,
        conversation_id: str,
        request: str,
        task_id: str | None,
        job_payload: dict | None = None,
    ) -> None:
        ChatTurnJobStore.ensure_same_chat_request(
            existing, conversation_id, request, task_id, job_payload
        )

    def fail_chat_turn_before_start(
        self, turn_id: str, conversation_id: str, error: str, task_id: str | None = None
    ) -> bool:
        return self._chat_turn_jobs.fail_chat_turn_before_start(
            turn_id, conversation_id, error, task_id
        )

    def fail_chat_turn(
        self,
        turn_id: str,
        conversation_id: str,
        error: str,
        message: str,
        *,
        task_id: str | None = None,
    ) -> bool:
        return self._chat_turn_jobs.fail_chat_turn(
            turn_id, conversation_id, error, message, task_id=task_id
        )

    def rename_conversation(self, conversation_id: str, title: str) -> None:
        self._conversations.rename_conversation(conversation_id, title)

    def add_message(
        self,
        conversation_id: str,
        speaker: str,
        body: str,
        task_id: str | None = None,
        turn_id: str | None = None,
    ) -> None:
        self._conversations.add_message(
            conversation_id, speaker, body, task_id=task_id, turn_id=turn_id
        )

    def create_turn(self, turn_id: str, conversation_id: str, request: str) -> None:
        stamp = now()
        with self.engine.begin() as db:
            db.execute(
                text("""
                    INSERT INTO assistant_turns (id, conversation_id, request, status, created_at, updated_at)
                    VALUES (:id, :conversation_id, :request, :status, :created_at, :updated_at)
                """),
                {"id": turn_id, "conversation_id": conversation_id, "request": request, "status": "thinking", "created_at": stamp, "updated_at": stamp},
            )

    def set_turn_status(
        self,
        turn_id: str,
        status: str,
        task_id: str | None = None,
        error: str | None = None,
    ) -> None:
        with self.engine.begin() as db:
            db.execute(
                text("""
                    UPDATE assistant_turns
                    SET status=:status, task_id=COALESCE(:task_id, task_id), error=:error, updated_at=:updated_at
                    WHERE id=:id
                """),
                {"status": status, "task_id": task_id, "error": error, "updated_at": now(), "id": turn_id},
            )

    def create_task(self, task_id: str, conversation_id: str, request: str) -> None:
        self._tasks.create_task(task_id, conversation_id, request)

    def set_task_status(self, task_id: str, status: str) -> None:
        self._tasks.set_task_status(task_id, status)

    def complete_chat_turn(
        self,
        turn_id: str,
        conversation_id: str,
        reply: str,
        *,
        task_id: str | None = None,
        title: str | None = None,
    ) -> None:
        """Commit a plain chat reply, turn state, and queued job outcome together."""
        stamp = now()
        cleaned_title = " ".join(title.split())[:64] if isinstance(title, str) else ""
        with self.engine.begin() as db:
            turn = db.execute(
                text(
                    "SELECT status, task_id FROM assistant_turns "
                    "WHERE id=:turn_id AND conversation_id=:conversation_id"
                ),
                {"turn_id": turn_id, "conversation_id": conversation_id},
            ).first()
            if turn is None:
                raise KeyError(f"Assistant turn {turn_id!r} does not exist.")
            if turn.status != "thinking":
                raise ValueError(
                    f"Assistant turn {turn_id!r} cannot complete from {turn.status!r}."
                )
            if turn.task_id is not None and turn.task_id != task_id:
                raise ValueError(f"Assistant turn {turn_id!r} has a different task.")

            if task_id is not None:
                task = db.execute(
                    text(
                        "SELECT status FROM tasks "
                        "WHERE id=:task_id AND conversation_id=:conversation_id"
                    ),
                    {"task_id": task_id, "conversation_id": conversation_id},
                ).first()
                if task is None:
                    raise KeyError(f"Task {task_id!r} does not exist in the conversation.")
                if task.status not in {"completed", "failed", "interrupted"}:
                    raise ValueError(f"Task {task_id!r} is not ready for a follow-up.")

            updated = db.execute(
                text(
                    "UPDATE assistant_turns "
                    "SET status='completed', task_id=COALESCE(:task_id, task_id), "
                    "error=NULL, updated_at=:updated_at "
                    "WHERE id=:turn_id AND conversation_id=:conversation_id "
                    "AND status='thinking'"
                ),
                {
                    "task_id": task_id,
                    "updated_at": stamp,
                    "turn_id": turn_id,
                    "conversation_id": conversation_id,
                },
            )
            if updated.rowcount != 1:
                raise ValueError(f"Assistant turn {turn_id!r} changed while completing.")

            db.execute(
                text(
                    "INSERT INTO messages "
                    "(conversation_id, task_id, turn_id, speaker, body, created_at) "
                    "VALUES (:conversation_id, :task_id, :turn_id, 'Entropy', :body, :created_at)"
                ),
                {
                    "conversation_id": conversation_id,
                    "task_id": task_id,
                    "turn_id": turn_id,
                    "body": reply,
                    "created_at": stamp,
                },
            )
            if task_id is not None:
                db.execute(
                    text(
                        "INSERT INTO task_events (task_id, actor, detail, event_type, created_at) "
                        "VALUES (:task_id, 'Entropy', :detail, 'task.follow_up.reply_saved', :created_at)"
                    ),
                    {
                        "task_id": task_id,
                        "detail": "Ответ на продолжение сохранён в исходном диалоге.",
                        "created_at": stamp,
                    },
                )

            if cleaned_title:
                db.execute(
                    text(
                        "UPDATE conversations SET title=:title, updated_at=:updated_at "
                        "WHERE id=:id"
                    ),
                    {"title": cleaned_title, "updated_at": stamp, "id": conversation_id},
                )
            else:
                db.execute(
                    text("UPDATE conversations SET updated_at=:updated_at WHERE id=:id"),
                    {"updated_at": stamp, "id": conversation_id},
                )

            db.execute(
                text(
                    "UPDATE chat_turn_jobs "
                    "SET status='completed', error=NULL, updated_at=:updated_at, "
                    "finished_at=:finished_at "
                    "WHERE turn_id=:turn_id AND status IN ('queued', 'running')"
                ),
                {"updated_at": stamp, "finished_at": stamp, "turn_id": turn_id},
            )

    def complete_chat_task(
        self,
        task_id: str,
        turn_id: str,
        conversation_id: str,
        result: str,
        final_message: str,
    ) -> None:
        """Commit the task result, final reply, and both completion states together."""
        stamp = now()
        with self.engine.begin() as db:
            task = db.execute(
                text(
                    "SELECT status FROM tasks "
                    "WHERE id=:task_id AND conversation_id=:conversation_id"
                ),
                {"task_id": task_id, "conversation_id": conversation_id},
            ).first()
            if task is None:
                raise KeyError(f"Task {task_id!r} does not exist in the conversation.")
            if "completed" not in self.TASK_TRANSITIONS.get(task.status, set()):
                raise ValueError(
                    f"Task {task_id!r} cannot complete from {task.status!r}."
                )

            turn = db.execute(
                text(
                    "SELECT status, task_id FROM assistant_turns "
                    "WHERE id=:turn_id AND conversation_id=:conversation_id"
                ),
                {"turn_id": turn_id, "conversation_id": conversation_id},
            ).first()
            if turn is None:
                raise KeyError(f"Assistant turn {turn_id!r} does not exist.")
            if turn.status != "delegating" or turn.task_id != task_id:
                raise ValueError(
                    f"Assistant turn {turn_id!r} is not delegating this task."
                )

            task_update = db.execute(
                text(
                    "UPDATE tasks SET status='completed', result=:result, updated_at=:updated_at "
                    "WHERE id=:task_id AND conversation_id=:conversation_id AND status=:current_status"
                ),
                {
                    "result": result,
                    "updated_at": stamp,
                    "task_id": task_id,
                    "conversation_id": conversation_id,
                    "current_status": task.status,
                },
            )
            if task_update.rowcount != 1:
                raise ValueError(f"Task {task_id!r} changed while completing.")

            turn_update = db.execute(
                text(
                    "UPDATE assistant_turns SET status='completed', error=NULL, updated_at=:updated_at "
                    "WHERE id=:turn_id AND conversation_id=:conversation_id "
                    "AND status='delegating' AND task_id=:task_id"
                ),
                {
                    "updated_at": stamp,
                    "turn_id": turn_id,
                    "conversation_id": conversation_id,
                    "task_id": task_id,
                },
            )
            if turn_update.rowcount != 1:
                raise ValueError(f"Assistant turn {turn_id!r} changed while completing.")

            db.execute(
                text(
                    "INSERT INTO messages "
                    "(conversation_id, task_id, turn_id, speaker, body, created_at) "
                    "VALUES (:conversation_id, :task_id, :turn_id, 'Entropy', :body, :created_at)"
                ),
                {
                    "conversation_id": conversation_id,
                    "task_id": task_id,
                    "turn_id": turn_id,
                    "body": final_message,
                    "created_at": stamp,
                },
            )
            db.execute(
                text(
                    "INSERT INTO task_events (task_id, actor, detail, event_type, created_at) "
                    "VALUES (:task_id, 'Entropy', :detail, 'task.completed', :created_at)"
                ),
                {
                    "task_id": task_id,
                    "detail": "Задача завершена; можно продолжить диалог.",
                    "created_at": stamp,
                },
            )
            db.execute(
                text("UPDATE conversations SET updated_at=:updated_at WHERE id=:id"),
                {"updated_at": stamp, "id": conversation_id},
            )

    def interrupt_incomplete_work(self) -> dict[str, list[str]]:
        """Mark tasks and assistant turns left active by the previous process."""
        interrupted_statuses = ("queued", "planning", "running", "delegated")
        placeholders = ", ".join(f":status_{index}" for index in range(len(interrupted_statuses)))
        params = {f"status_{index}": status for index, status in enumerate(interrupted_statuses)}
        reason = "Backend перезапустился до завершения операции; автоматический повтор не выполнялся."
        stamp = now()
        with self.engine.begin() as db:
            tasks = self._rows(
                db,
                f"SELECT id FROM tasks WHERE status IN ({placeholders}) ORDER BY created_at",
                params,
            )
            interrupted_task_ids: list[str] = []
            for task in tasks:
                task_id = task["id"]
                result = db.execute(
                    text(f"UPDATE tasks SET status='interrupted', updated_at=:updated_at WHERE id=:id AND status IN ({placeholders})"),
                    {**params, "updated_at": stamp, "id": task_id},
                )
                if result.rowcount != 1:
                    continue
                interrupted_task_ids.append(task_id)
                db.execute(
                    text("""
                        INSERT INTO task_events (task_id, actor, detail, event_type, created_at)
                        VALUES (:task_id, 'Argus', :detail, 'task.interrupted', :created_at)
                    """),
                    {"task_id": task_id, "detail": reason, "created_at": stamp},
                )
            # A simple chat turn can be interrupted before it creates a Veltrics
            # task. Also cover the crash window after a linked task becomes
            # terminal but before its parent turn is marked complete.
            active_turns = self._rows(
                db,
                """
                SELECT id FROM assistant_turns
                WHERE status IN ('thinking', 'delegating')
                    AND id NOT IN (
                        SELECT turn_id FROM chat_turn_jobs WHERE status='queued'
                    )
                ORDER BY created_at
                """,
            )
            db.execute(
                text("""
                    UPDATE assistant_turns
                    SET status='interrupted', error=:error, updated_at=:updated_at
                    WHERE status IN ('thinking', 'delegating')
                        AND id NOT IN (
                            SELECT turn_id FROM chat_turn_jobs WHERE status='queued'
                        )
                """),
                {"error": reason, "updated_at": stamp},
            )
            db.execute(
                text("""
                    UPDATE chat_turn_jobs
                    SET status=(
                            SELECT CASE status
                                WHEN 'completed' THEN 'completed'
                                WHEN 'failed' THEN 'failed'
                                ELSE 'interrupted'
                            END
                            FROM assistant_turns WHERE id=chat_turn_jobs.turn_id
                        ),
                        error=CASE
                            WHEN (SELECT status FROM assistant_turns WHERE id=chat_turn_jobs.turn_id)
                                IN ('completed', 'failed') THEN error
                            ELSE :error
                        END,
                        updated_at=:updated_at,
                        finished_at=:updated_at
                    WHERE status IN ('queued', 'running')
                        AND turn_id IN (
                            SELECT id FROM assistant_turns
                            WHERE status IN ('completed', 'failed', 'interrupted')
                        )
                """),
                {"error": reason, "updated_at": stamp},
            )
            db.execute(
                text("""
                    UPDATE chat_turn_jobs
                    SET status='interrupted', error=:error,
                        updated_at=:updated_at, finished_at=:updated_at
                    WHERE status='running'
                """),
                {"error": reason, "updated_at": stamp},
            )
        return {
            "tasks": interrupted_task_ids,
            "turns": [turn["id"] for turn in active_turns],
        }

    def set_task_result(self, task_id: str, result: str) -> None:
        self._tasks.set_task_result(task_id, result)

    def add_event(
        self,
        task_id: str,
        actor: str,
        detail: str,
        event_type: str | None = None,
    ) -> None:
        self._tasks.add_event(task_id, actor, detail, event_type)

    def create_order(
        self,
        order_id: str,
        product_id: str,
        product_name: str,
        source: str,
        request_id: str | None = None,
        dispatch_requested: bool = False,
    ) -> tuple[dict, bool]:
        return self._orders.create_order(
            order_id,
            product_id,
            product_name,
            source,
            request_id=request_id,
            dispatch_requested=dispatch_requested,
        )

    def get_order(self, order_id: str) -> dict | None:
        return self._orders.get_order(order_id)

    def claim_n8n_dispatch(self, lease_seconds: int = 30) -> dict | None:
        return self._orders.claim_n8n_dispatch(lease_seconds)

    def finish_n8n_dispatch(
        self,
        order_id: str,
        lease_token: str,
        *,
        accepted: bool,
        http_status: int | None,
        retryable: bool,
        max_attempts: int = 5,
        retry_delays: tuple[int, ...] = (5, 20, 60, 300),
    ) -> str | None:
        return self._orders.finish_n8n_dispatch(
            order_id,
            lease_token,
            accepted=accepted,
            http_status=http_status,
            retryable=retryable,
            max_attempts=max_attempts,
            retry_delays=retry_delays,
        )

    def set_order_status(self, order_id: str, status: str) -> None:
        self._orders.set_order_status(order_id, status)

    def add_observability_event(
        self,
        correlation_id: str | None,
        source: str,
        event_type: str,
        status: str,
        detail: str,
        order_status: str | None = None,
        idempotency_key: str | None = None,
    ) -> bool:
        if order_status and correlation_id:
            return self._orders.add_order_status_event(
                correlation_id,
                source,
                event_type,
                status,
                detail,
                order_status,
                idempotency_key=idempotency_key,
            )
        return self._observability.add_observability_event(
            correlation_id,
            source,
            event_type,
            status,
            detail,
            idempotency_key=idempotency_key,
        )

    def list_observability_events(self, limit: int = 50) -> list[dict]:
        return self._observability.list_observability_events(limit)

    def observability_summary(self, since: str) -> dict:
        return self._observability.observability_summary(since)


    @staticmethod
    def _rows(db: Connection, query: str, params: dict | None = None) -> list[dict]:
        return [dict(row) for row in db.execute(text(query), params or {}).mappings().all()]

    def list_conversations(self) -> list[dict]:
        return self._conversations.list_conversations()

    def list_conversation_page(
        self,
        workspace: str,
        before: dict[str, str] | None = None,
        limit: int = 30,
    ) -> tuple[list[dict], bool]:
        return self._conversations.list_conversation_page(workspace, before, limit)

    def list_tasks(self) -> list[dict]:
        return self._tasks.list_tasks()

    def list_recent_messages(self) -> list[dict]:
        return self._conversations.list_recent_messages()

    def list_conversation_messages(self, conversation_id: str) -> list[dict]:
        return self._conversations.list_conversation_messages(conversation_id)

    def conversation_exists(self, conversation_id: str) -> bool:
        return self._conversations.conversation_exists(conversation_id)

    def get_conversation(self, conversation_id: str) -> dict | None:
        return self._conversations.get_conversation(conversation_id)

    def list_conversation_context(
        self,
        conversation_id: str,
        exclude_turn_id: str,
        limit: int = CONVERSATION_CONTEXT_MESSAGE_LIMIT,
    ) -> list[dict]:
        return self._conversations.list_conversation_context(
            conversation_id, exclude_turn_id, limit
        )

    def get_task(self, task_id: str) -> dict | None:
        return self._tasks.get_task(task_id)

    def list_events(self, task_id: str) -> list[dict]:
        return self._tasks.list_events(task_id)

    def list_career_applications(self, limit: int = 100) -> list[dict]:
        return self._career_applications.list_career_applications(limit)

    def career_tracker_context_snapshot(self, limit: int = 8) -> dict:
        return self._career_applications.career_tracker_context_snapshot(limit)

    def list_career_applications_page(
        self,
        *,
        limit: int = 100,
        before_created_at: str | None = None,
        before_id: str | None = None,
        search: str = "",
        conversation_id: str | None = None,
        status: str | None = None,
        due_by: str | None = None,
        follow_up_after: str | None = None,
    ) -> dict:
        return self._career_applications.list_career_applications_page(
            limit=limit,
            before_created_at=before_created_at,
            before_id=before_id,
            search=search,
            conversation_id=conversation_id,
            status=status,
            due_by=due_by,
            follow_up_after=follow_up_after,
        )

    def career_application_summary(self, as_of_date: str) -> dict:
        return self._career_applications.career_application_summary(as_of_date)

    def create_career_application(self, application_id: str, values: dict) -> dict:
        return self._career_applications.create_career_application(application_id, values)

    def create_career_applications(
        self,
        records: list[tuple[str, dict]],
        status_history: dict[str, list[str]] | None = None,
    ) -> list[dict]:
        return self._career_applications.create_career_applications(
            records,
            status_history=status_history,
        )

    def update_career_application(self, application_id: str, values: dict) -> dict | None:
        return self._career_applications.update_career_application(application_id, values)

    def delete_career_application(self, application_id: str) -> bool:
        return self._career_applications.delete_career_application(application_id)

    def list_career_application_activity(
        self,
        application_id: str,
        limit: int = 100,
    ) -> list[dict] | None:
        return self._career_applications.list_career_application_activity(application_id, limit)

    def add_career_application_activity(
        self,
        application_id: str,
        activity_type: str,
        note: str,
        request_id: str | None = None,
    ) -> dict | None:
        return self._career_applications.add_career_application_activity(
            application_id,
            activity_type,
            note,
            request_id,
        )

    def list_career_application_action_items(
        self,
        application_id: str,
        limit: int = 100,
    ) -> list[dict] | None:
        return self._career_applications.list_career_application_action_items(
            application_id,
            limit,
        )

    def list_career_action_items_overview(
        self,
        as_of_date: str,
        limit: int = 8,
    ) -> dict:
        return self._career_applications.list_career_action_items_overview(
            as_of_date,
            limit,
        )

    def create_career_application_action_item(
        self,
        application_id: str,
        action_item_id: str,
        values: dict[str, str],
    ) -> dict | None:
        return self._career_applications.create_career_application_action_item(
            application_id,
            action_item_id,
            values,
        )

    def update_career_application_action_item_status(
        self,
        application_id: str,
        action_item_id: str,
        status: str,
    ) -> dict | None:
        return self._career_applications.update_career_application_action_item_status(
            application_id,
            action_item_id,
            status,
        )

    def update_career_application_action_item(
        self,
        application_id: str,
        action_item_id: str,
        values: dict[str, str],
    ) -> dict | None:
        return self._career_applications.update_career_application_action_item(
            application_id,
            action_item_id,
            values,
        )

    def get_career_application_message_draft(
        self,
        application_id: str,
    ) -> dict | None:
        return self._career_applications.get_career_application_message_draft(
            application_id,
        )

    def save_career_application_message_draft(
        self,
        application_id: str,
        body: str,
    ) -> dict | None:
        return self._career_applications.save_career_application_message_draft(
            application_id,
            body,
        )

    def delete_career_application_message_draft(
        self,
        application_id: str,
    ) -> bool | None:
        return self._career_applications.delete_career_application_message_draft(
            application_id,
        )
