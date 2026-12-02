"""Persistence for idempotent chat submissions and background turn jobs."""

from __future__ import annotations

import json

from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection

from entropy_app.idempotency import IdempotencyConflict
from entropy_app.task_status import TASK_TRANSITIONS
from entropy_app.time_utils import now


class ChatTurnJobStore:
    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def _rows(db: Connection, query: str, params: dict | None = None) -> list[dict]:
        return [dict(row) for row in db.execute(text(query), params or {}).mappings().all()]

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
        """Persist a user's message, turn, and optional background job atomically."""
        if client_request_id:
            existing = self.get_chat_turn_by_request_id(client_request_id)
            if existing:
                self.ensure_same_chat_request(
                    existing,
                    conversation_id,
                    request,
                    task_id,
                    job_payload,
                )
                return str(existing["id"])

        stamp = now()
        with self.engine.begin() as db:
            db.execute(
                text("""
                    INSERT INTO conversations (id, title, created_at, updated_at)
                    VALUES (:id, :title, :created_at, :updated_at)
                    ON CONFLICT (id) DO NOTHING
                """),
                {
                    "id": conversation_id,
                    "title": title or "Новый диалог",
                    "created_at": stamp,
                    "updated_at": stamp,
                },
            )
            db.execute(
                text("UPDATE conversations SET updated_at=:updated_at WHERE id=:id"),
                {"updated_at": stamp, "id": conversation_id},
            )
            turn_values = {
                "id": turn_id,
                "conversation_id": conversation_id,
                "request": request,
                "task_id": task_id,
                "client_request_id": client_request_id,
                "created_at": stamp,
                "updated_at": stamp,
            }
            if client_request_id:
                inserted_turn_id = db.execute(
                    text("""
                        INSERT INTO assistant_turns (
                            id, conversation_id, request, status, task_id,
                            client_request_id, created_at, updated_at
                        )
                        VALUES (
                            :id, :conversation_id, :request, 'thinking', :task_id,
                            :client_request_id, :created_at, :updated_at
                        )
                        ON CONFLICT (client_request_id) DO NOTHING
                        RETURNING id
                    """),
                    turn_values,
                ).scalar_one_or_none()
                if inserted_turn_id is None:
                    existing = db.execute(
                        text("""
                            SELECT turns.id, turns.conversation_id, turns.request, turns.task_id,
                                jobs.payload AS job_payload
                            FROM assistant_turns AS turns
                            LEFT JOIN chat_turn_jobs AS jobs ON jobs.turn_id=turns.id
                            WHERE turns.client_request_id=:client_request_id
                        """),
                        {"client_request_id": client_request_id},
                    ).mappings().first()
                    if existing is None:
                        raise RuntimeError("Conflicting chat turn could not be loaded.")
                    existing = dict(existing)
                    existing["job_payload"] = (
                        json.loads(existing["job_payload"])
                        if existing["job_payload"] is not None
                        else None
                    )
                    self.ensure_same_chat_request(
                        existing,
                        conversation_id,
                        request,
                        task_id,
                        job_payload,
                    )
                    return str(existing["id"])
            else:
                db.execute(
                    text("""
                        INSERT INTO assistant_turns (
                            id, conversation_id, request, status, task_id,
                            client_request_id, created_at, updated_at
                        )
                        VALUES (
                            :id, :conversation_id, :request, 'thinking', :task_id,
                            :client_request_id, :created_at, :updated_at
                        )
                    """),
                    turn_values,
                )
            db.execute(
                text("""
                    INSERT INTO messages (conversation_id, task_id, turn_id, speaker, body, created_at)
                    VALUES (:conversation_id, :task_id, :turn_id, 'Kars', :body, :created_at)
                """),
                {
                    "conversation_id": conversation_id,
                    "task_id": task_id,
                    "turn_id": turn_id,
                    "body": request,
                    "created_at": stamp,
                },
            )
            if job_payload is not None:
                serialized_payload = json.dumps(
                    job_payload,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                if len(serialized_payload) > 8_192:
                    raise ValueError("Chat turn job payload exceeds the configured limit.")
                db.execute(
                    text("""
                        INSERT INTO chat_turn_jobs (
                            turn_id, payload, status, created_at, updated_at
                        ) VALUES (:turn_id, :payload, 'queued', :created_at, :updated_at)
                    """),
                    {
                        "turn_id": turn_id,
                        "payload": serialized_payload,
                        "created_at": stamp,
                        "updated_at": stamp,
                    },
                )
        return turn_id if client_request_id else None

    def list_queued_chat_turn_jobs(self) -> list[dict]:
        """Return unstarted jobs with the exact input needed to enqueue them again."""
        with self.engine.connect() as db:
            return self._rows(
                db,
                """
                SELECT jobs.turn_id, jobs.payload, turns.conversation_id, turns.request
                FROM chat_turn_jobs AS jobs
                JOIN assistant_turns AS turns ON turns.id=jobs.turn_id
                WHERE jobs.status='queued' AND turns.status='thinking'
                ORDER BY jobs.created_at, jobs.turn_id
                """,
            )

    def list_recent_turns(self) -> list[dict]:
        """Return recent turns with persisted worker state and their waiting position."""
        with self.engine.connect() as db:
            return self._rows(
                db,
                """
                SELECT turns.*,
                    jobs.status AS job_status,
                    CASE
                        WHEN jobs.status='queued' AND turns.status='thinking' THEN (
                            SELECT COUNT(*)
                            FROM chat_turn_jobs AS queued_jobs
                            JOIN assistant_turns AS queued_turns
                                ON queued_turns.id=queued_jobs.turn_id
                            WHERE queued_jobs.status='queued'
                                AND queued_turns.status='thinking'
                                AND (
                                    queued_jobs.created_at < jobs.created_at
                                    OR (
                                        queued_jobs.created_at=jobs.created_at
                                        AND queued_jobs.turn_id <= jobs.turn_id
                                    )
                                )
                        )
                        ELSE NULL
                    END AS queue_position
                FROM assistant_turns AS turns
                LEFT JOIN chat_turn_jobs AS jobs ON jobs.turn_id=turns.id
                ORDER BY turns.created_at DESC, turns.id DESC
                LIMIT 30
                """,
            )

    def claim_chat_turn_job(self, turn_id: str) -> bool | None:
        """Atomically claim a queued job; return None for legacy turns without a job."""
        stamp = now()
        with self.engine.begin() as db:
            row = db.execute(
                text("SELECT status FROM chat_turn_jobs WHERE turn_id=:turn_id"),
                {"turn_id": turn_id},
            ).first()
            if row is None:
                return None
            if row.status != "queued":
                return False
            result = db.execute(
                text("""
                    UPDATE chat_turn_jobs
                    SET status='running', started_at=:started_at, updated_at=:updated_at
                    WHERE turn_id=:turn_id AND status='queued'
                """),
                {"turn_id": turn_id, "started_at": stamp, "updated_at": stamp},
            )
            return result.rowcount == 1

    def get_chat_turn_status(self, turn_id: str) -> str | None:
        with self.engine.connect() as db:
            return db.execute(
                text("SELECT status FROM assistant_turns WHERE id=:turn_id"),
                {"turn_id": turn_id},
            ).scalar_one_or_none()

    def get_chat_turn_result(self, turn_id: str) -> dict | None:
        """Return one turn's status and final Entropy reply without its request."""
        with self.engine.connect() as db:
            row = db.execute(
                text("""
                    SELECT turns.id, turns.conversation_id, turns.status,
                        (
                            SELECT messages.body
                            FROM messages
                            WHERE messages.turn_id=turns.id
                                AND messages.speaker='Entropy'
                            ORDER BY messages.id DESC
                            LIMIT 1
                        ) AS reply
                    FROM assistant_turns AS turns
                    WHERE turns.id=:turn_id
                """),
                {"turn_id": turn_id},
            ).mappings().first()
        return dict(row) if row else None

    def finish_chat_turn_job(self, turn_id: str, status: str) -> bool:
        """Persist the job's terminal outcome after its assistant turn is saved."""
        if status not in {"completed", "failed", "interrupted"}:
            raise ValueError("Chat turn jobs can only be finished with a terminal status.")
        stamp = now()
        with self.engine.begin() as db:
            result = db.execute(
                text("""
                    UPDATE chat_turn_jobs
                    SET status=:status, updated_at=:updated_at, finished_at=:finished_at
                    WHERE turn_id=:turn_id AND status='running'
                """),
                {
                    "turn_id": turn_id,
                    "status": status,
                    "updated_at": stamp,
                    "finished_at": stamp,
                },
            )
            return result.rowcount == 1

    def interrupt_queued_chat_turn_job(self, turn_id: str, reason: str) -> bool:
        """Stop an unstarted job when its saved runtime no longer matches."""
        stamp = now()
        with self.engine.begin() as db:
            job_update = db.execute(
                text("""
                    UPDATE chat_turn_jobs
                    SET status='interrupted', error=:error,
                        updated_at=:updated_at, finished_at=:finished_at
                    WHERE turn_id=:turn_id AND status='queued'
                """),
                {
                    "turn_id": turn_id,
                    "error": reason[:80],
                    "updated_at": stamp,
                    "finished_at": stamp,
                },
            )
            if job_update.rowcount != 1:
                return False
            turn_update = db.execute(
                text("""
                    UPDATE assistant_turns
                    SET status='interrupted', error=:error, updated_at=:updated_at
                    WHERE id=:turn_id AND status='thinking'
                """),
                {"turn_id": turn_id, "error": reason[:80], "updated_at": stamp},
            )
            if turn_update.rowcount != 1:
                raise ValueError("Queued chat turn changed while it was being interrupted.")
            turn = db.execute(
                text("SELECT conversation_id, task_id FROM assistant_turns WHERE id=:turn_id"),
                {"turn_id": turn_id},
            ).mappings().one()
            db.execute(
                text("""
                    INSERT INTO messages (conversation_id, task_id, turn_id, speaker, body, created_at)
                    VALUES (
                        :conversation_id, :task_id, :turn_id, 'Entropy',
                        'Настройки модели изменились до запуска запроса. Проверь его и отправь повторно.',
                        :created_at
                    )
                """),
                {
                    "conversation_id": turn["conversation_id"],
                    "task_id": turn["task_id"],
                    "turn_id": turn_id,
                    "created_at": stamp,
                },
            )
            db.execute(
                text("UPDATE conversations SET updated_at=:updated_at WHERE id=:id"),
                {"updated_at": stamp, "id": turn["conversation_id"]},
            )
        return True

    def get_chat_turn_by_request_id(self, client_request_id: str) -> dict | None:
        """Find the turn created for a client-generated request ID."""
        with self.engine.connect() as db:
            row = db.execute(
                text("""
                    SELECT turns.id, turns.conversation_id, turns.request, turns.task_id,
                        jobs.payload AS job_payload
                    FROM assistant_turns AS turns
                    LEFT JOIN chat_turn_jobs AS jobs ON jobs.turn_id=turns.id
                    WHERE turns.client_request_id=:client_request_id
                """),
                {"client_request_id": client_request_id},
            ).mappings().first()
        if not row:
            return None
        result = dict(row)
        serialized_payload = result["job_payload"]
        result["job_payload"] = (
            json.loads(serialized_payload) if serialized_payload is not None else None
        )
        return result

    @staticmethod
    def _chat_job_identity(job_payload: dict | None) -> dict | None:
        """Return the request settings that affect a chat turn's behavior."""
        if not isinstance(job_payload, dict):
            return None
        required_fields = {"workspace", "output_token_limits", "follow_up_task_id"}
        if not required_fields.issubset(job_payload):
            return None
        return {
            **{field: job_payload[field] for field in required_fields},
            "timezone_offset_minutes": job_payload.get("timezone_offset_minutes"),
        }

    @classmethod
    def ensure_same_chat_request(
        cls,
        existing: dict,
        conversation_id: str,
        request: str,
        task_id: str | None,
        job_payload: dict | None = None,
    ) -> None:
        """Reject reuse of a request ID for different persisted chat input."""
        if (
            existing["conversation_id"] != conversation_id
            or existing["request"] != request
            or existing["task_id"] != task_id
        ):
            raise IdempotencyConflict(
                "A chat request ID cannot be reused for a different message or conversation."
            )
        existing_identity = cls._chat_job_identity(existing.get("job_payload"))
        incoming_identity = cls._chat_job_identity(job_payload)
        if (
            existing_identity is not None
            and incoming_identity is not None
            and existing_identity != incoming_identity
        ):
            raise IdempotencyConflict(
                "A chat request ID cannot be reused with different workspace or output settings."
            )

    def fail_chat_turn_before_start(
        self,
        turn_id: str,
        conversation_id: str,
        error: str,
        task_id: str | None = None,
    ) -> bool:
        """Atomically close a persisted turn if its worker could not be started."""
        stamp = now()
        with self.engine.begin() as db:
            result = db.execute(
                text(
                    """
                    UPDATE assistant_turns
                    SET status='failed', error=:error, updated_at=:updated_at
                    WHERE id=:id AND conversation_id=:conversation_id AND status='thinking'
                    """
                ),
                {
                    "error": error[:80],
                    "updated_at": stamp,
                    "id": turn_id,
                    "conversation_id": conversation_id,
                },
            )
            if result.rowcount != 1:
                return False
            db.execute(
                text("""
                    UPDATE chat_turn_jobs
                    SET status='failed', error=:error,
                        updated_at=:updated_at, finished_at=:finished_at
                    WHERE turn_id=:id AND status='queued'
                """),
                {
                    "error": error[:80],
                    "updated_at": stamp,
                    "finished_at": stamp,
                    "id": turn_id,
                },
            )
            db.execute(
                text("UPDATE conversations SET updated_at=:updated_at WHERE id=:id"),
                {"updated_at": stamp, "id": conversation_id},
            )
            db.execute(
                text(
                    """
                    INSERT INTO messages (conversation_id, task_id, turn_id, speaker, body, created_at)
                    VALUES (
                        :conversation_id, :task_id, :turn_id, 'Entropy',
                        'Не удалось запустить обработку запроса. Проверь его и повтори отправку.',
                        :created_at
                    )
                    """
                ),
                {
                    "conversation_id": conversation_id,
                    "task_id": task_id,
                    "turn_id": turn_id,
                    "created_at": stamp,
                },
            )
        return True

    def fail_chat_turn(
        self,
        turn_id: str,
        conversation_id: str,
        error: str,
        message: str,
        *,
        task_id: str | None = None,
    ) -> bool:
        """Atomically record a failed reply and close its persisted turn/job."""
        stamp = now()
        safe_error = error[:80]
        with self.engine.begin() as db:
            turn = db.execute(
                text(
                    "SELECT status, task_id FROM assistant_turns "
                    "WHERE id=:turn_id AND conversation_id=:conversation_id"
                ),
                {"turn_id": turn_id, "conversation_id": conversation_id},
            ).first()
            if turn is None or turn.status not in {"thinking", "delegating"}:
                return False
            if turn.task_id is not None and turn.task_id != task_id:
                raise ValueError(f"Assistant turn {turn_id!r} has a different task.")

            task = None
            if task_id is not None:
                task = db.execute(
                    text(
                        "SELECT status FROM tasks "
                        "WHERE id=:task_id AND conversation_id=:conversation_id"
                    ),
                    {"task_id": task_id, "conversation_id": conversation_id},
                ).first()
                if task is None:
                    raise ValueError(f"Task {task_id!r} does not exist in the conversation.")

            updated = db.execute(
                text(
                    "UPDATE assistant_turns "
                    "SET status='failed', task_id=COALESCE(:task_id, task_id), "
                    "error=:error, updated_at=:updated_at "
                    "WHERE id=:turn_id AND conversation_id=:conversation_id "
                    "AND status IN ('thinking', 'delegating')"
                ),
                {
                    "task_id": task_id,
                    "error": safe_error,
                    "updated_at": stamp,
                    "turn_id": turn_id,
                    "conversation_id": conversation_id,
                },
            )
            if updated.rowcount != 1:
                return False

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
                    "body": message,
                    "created_at": stamp,
                },
            )
            if (
                task is not None
                and "failed" in TASK_TRANSITIONS.get(task.status, set())
            ):
                failed_task = db.execute(
                    text(
                        "UPDATE tasks SET status='failed', updated_at=:updated_at "
                        "WHERE id=:task_id AND conversation_id=:conversation_id "
                        "AND status=:current_status"
                    ),
                    {
                        "updated_at": stamp,
                        "task_id": task_id,
                        "conversation_id": conversation_id,
                        "current_status": task.status,
                    },
                )
                if failed_task.rowcount == 1:
                    db.execute(
                        text(
                            "INSERT INTO task_events (task_id, actor, detail, event_type, created_at) "
                            "VALUES (:task_id, 'Argus', :detail, 'task.failed', :created_at)"
                        ),
                        {
                            "task_id": task_id,
                            "detail": (
                                "Задача остановлена из-за ошибки типа "
                                f"{safe_error}; детали скрыты."
                            ),
                            "created_at": stamp,
                        },
                    )
            db.execute(
                text(
                    "UPDATE chat_turn_jobs "
                    "SET status='failed', error=:error, updated_at=:updated_at, "
                    "finished_at=:finished_at "
                    "WHERE turn_id=:turn_id AND status IN ('queued', 'running')"
                ),
                {
                    "error": safe_error,
                    "updated_at": stamp,
                    "finished_at": stamp,
                    "turn_id": turn_id,
                },
            )
            db.execute(
                text("UPDATE conversations SET updated_at=:updated_at WHERE id=:id"),
                {"updated_at": stamp, "id": conversation_id},
            )
        return True
