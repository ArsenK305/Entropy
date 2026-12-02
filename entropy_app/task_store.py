"""Persistence operations for individual tasks and their event history."""

from __future__ import annotations

import json

from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection

from entropy_app.task_status import TASK_TRANSITIONS
from entropy_app.time_utils import now


class TaskStore:
    TASK_TRANSITIONS = TASK_TRANSITIONS

    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def _rows(
        db: Connection,
        query: str,
        params: dict | None = None,
    ) -> list[dict]:
        return [dict(row) for row in db.execute(text(query), params or {}).mappings().all()]

    def create_task(self, task_id: str, conversation_id: str, request: str) -> None:
        stamp = now()
        with self.engine.begin() as db:
            db.execute(
                text(
                    """
                    INSERT INTO tasks (id, conversation_id, request, status, created_at, updated_at)
                    VALUES (:id, :conversation_id, :request, :status, :created_at, :updated_at)
                    """
                ),
                {
                    "id": task_id,
                    "conversation_id": conversation_id,
                    "request": request,
                    "status": "queued",
                    "created_at": stamp,
                    "updated_at": stamp,
                },
            )

    def set_task_status(self, task_id: str, status: str) -> None:
        with self.engine.begin() as db:
            row = db.execute(
                text("SELECT status FROM tasks WHERE id=:id"), {"id": task_id}
            ).first()
            if row is None:
                raise KeyError(f"Task {task_id!r} does not exist.")
            current = row.status
            if status == current:
                return
            if status not in self.TASK_TRANSITIONS:
                raise ValueError(f"Unknown task status: {status!r}.")
            if status not in self.TASK_TRANSITIONS.get(current, set()):
                raise ValueError(
                    f"Invalid task status transition: {current!r} -> {status!r}."
                )
            result = db.execute(
                text(
                    "UPDATE tasks SET status=:status, updated_at=:updated_at "
                    "WHERE id=:id AND status=:current"
                ),
                {
                    "status": status,
                    "updated_at": now(),
                    "id": task_id,
                    "current": current,
                },
            )
            if result.rowcount != 1:
                raise ValueError(f"Task {task_id!r} changed while updating its status.")

    def set_task_result(self, task_id: str, result: str) -> None:
        with self.engine.begin() as db:
            db.execute(
                text("UPDATE tasks SET result=:result, updated_at=:updated_at WHERE id=:id"),
                {"result": result, "updated_at": now(), "id": task_id},
            )

    def add_event(
        self,
        task_id: str,
        actor: str,
        detail: str,
        event_type: str | None = None,
    ) -> None:
        with self.engine.begin() as db:
            db.execute(
                text(
                    """
                    INSERT INTO task_events (task_id, actor, detail, event_type, created_at)
                    VALUES (:task_id, :actor, :detail, :event_type, :created_at)
                    """
                ),
                {
                    "task_id": task_id,
                    "actor": actor,
                    "detail": detail,
                    "event_type": event_type,
                    "created_at": now(),
                },
            )

    def list_tasks(self) -> list[dict]:
        with self.engine.connect() as db:
            tasks = self._rows(
                db,
                """
                SELECT id, conversation_id, request, status, created_at, updated_at, result
                FROM tasks ORDER BY updated_at DESC, created_at DESC LIMIT 30
                """,
            )
        for task in tasks:
            try:
                result = json.loads(task.pop("result") or "{}")
            except (json.JSONDecodeError, TypeError):
                result = {}
            review = result.get("psyche_review") if isinstance(result, dict) else None
            if not isinstance(review, dict):
                review = {}
            task["review_status"] = review.get("status")
            task["review_verdict"] = review.get("verdict")
        return tasks

    def get_task(self, task_id: str) -> dict | None:
        with self.engine.connect() as db:
            rows = self._rows(db, "SELECT * FROM tasks WHERE id=:id", {"id": task_id})
            return rows[0] if rows else None

    def list_events(self, task_id: str) -> list[dict]:
        with self.engine.connect() as db:
            return self._rows(
                db,
                "SELECT * FROM task_events WHERE task_id=:task_id ORDER BY id",
                {"task_id": task_id},
            )
