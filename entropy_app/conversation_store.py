"""Persistence operations for conversations and their visible messages."""

from __future__ import annotations

from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection

from entropy_app.time_utils import now

CONVERSATION_CONTEXT_MESSAGE_LIMIT = 12


class ConversationStore:
    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def _rows(
        db: Connection,
        query: str,
        params: dict | None = None,
    ) -> list[dict]:
        return [dict(row) for row in db.execute(text(query), params or {}).mappings().all()]

    @classmethod
    def _rows_without_search_key(
        cls,
        db: Connection,
        query: str,
        params: dict | None = None,
    ) -> list[dict]:
        """Keep internal search fields out of user-facing database results."""
        return [
            {field: value for field, value in row.items() if field != "search_key"}
            for row in cls._rows(db, query, params)
        ]

    def ensure_conversation(self, conversation_id: str, title: str) -> None:
        stamp = now()
        with self.engine.begin() as db:
            db.execute(
                text(
                    """
                    INSERT INTO conversations (id, title, created_at, updated_at)
                    VALUES (:id, :title, :created_at, :updated_at)
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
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

    def rename_conversation(self, conversation_id: str, title: str) -> None:
        cleaned_title = " ".join(title.split())[:64]
        if not cleaned_title:
            return
        with self.engine.begin() as db:
            db.execute(
                text("UPDATE conversations SET title=:title WHERE id=:id"),
                {"title": cleaned_title, "id": conversation_id},
            )

    def add_message(
        self,
        conversation_id: str,
        speaker: str,
        body: str,
        task_id: str | None = None,
        turn_id: str | None = None,
    ) -> None:
        with self.engine.begin() as db:
            db.execute(
                text(
                    """
                    INSERT INTO messages (
                        conversation_id, task_id, turn_id, speaker, body, created_at
                    )
                    VALUES (
                        :conversation_id, :task_id, :turn_id, :speaker, :body, :created_at
                    )
                    """
                ),
                {
                    "conversation_id": conversation_id,
                    "task_id": task_id,
                    "turn_id": turn_id,
                    "speaker": speaker,
                    "body": body,
                    "created_at": now(),
                },
            )
            db.execute(
                text("UPDATE conversations SET updated_at=:updated_at WHERE id=:id"),
                {"updated_at": now(), "id": conversation_id},
            )

    def list_conversations(self) -> list[dict]:
        with self.engine.connect() as db:
            return self._rows(
                db,
                "SELECT * FROM conversations ORDER BY updated_at DESC, id DESC LIMIT 30",
            )

    def list_conversation_page(
        self,
        workspace: str,
        before: dict[str, str] | None = None,
        limit: int = 30,
    ) -> tuple[list[dict], bool]:
        """Return one stable, workspace-scoped page of older conversations."""
        if workspace not in {"general", "career"}:
            raise ValueError("Unsupported conversation workspace")
        if not 1 <= limit <= 100:
            raise ValueError("Conversation page limit is out of range")

        filters = [
            "id LIKE :career_prefix" if workspace == "career" else "id NOT LIKE :career_prefix"
        ]
        params: dict[str, object] = {"career_prefix": "entropy-career-%", "limit": limit + 1}
        if before:
            filters.append(
                "(updated_at < :before_updated_at OR "
                "(updated_at = :before_updated_at AND id < :before_id))"
            )
            params["before_updated_at"] = before["updated_at"]
            params["before_id"] = before["id"]

        query = (
            "SELECT * FROM conversations WHERE "
            + " AND ".join(filters)
            + " ORDER BY updated_at DESC, id DESC LIMIT :limit"
        )
        with self.engine.connect() as db:
            conversations = self._rows(db, query, params)

        has_more = len(conversations) > limit
        return conversations[:limit], has_more

    def list_recent_messages(self) -> list[dict]:
        with self.engine.connect() as db:
            return self._rows(
                db,
                """
                SELECT * FROM (
                    SELECT * FROM messages
                    ORDER BY id DESC LIMIT 100
                ) recent ORDER BY id ASC
                """,
            )

    def list_conversation_messages(self, conversation_id: str) -> list[dict]:
        """Return the visible chat transcript for one conversation."""
        with self.engine.connect() as db:
            return self._rows_without_search_key(
                db,
                """
                SELECT messages.*, assistant_turns.client_request_id
                FROM messages
                LEFT JOIN assistant_turns ON assistant_turns.id=messages.turn_id
                WHERE messages.conversation_id=:conversation_id AND messages.speaker != 'Veltrics'
                ORDER BY messages.id ASC
                """,
                {"conversation_id": conversation_id},
            )

    def conversation_exists(self, conversation_id: str) -> bool:
        """Check one conversation without loading the recent-conversation list."""
        with self.engine.connect() as db:
            return (
                db.execute(
                    text("SELECT 1 FROM conversations WHERE id=:id"),
                    {"id": conversation_id},
                ).first()
                is not None
            )

    def get_conversation(self, conversation_id: str) -> dict | None:
        """Return one conversation's navigation metadata, even when it is old."""
        with self.engine.connect() as db:
            rows = self._rows(
                db,
                "SELECT id, title, created_at, updated_at FROM conversations WHERE id=:id",
                {"id": conversation_id},
            )
            return rows[0] if rows else None

    def list_conversation_context(
        self,
        conversation_id: str,
        exclude_turn_id: str,
        limit: int = CONVERSATION_CONTEXT_MESSAGE_LIMIT,
    ) -> list[dict]:
        """Return prior turns from this conversation, excluding the current request."""
        with self.engine.connect() as db:
            rows = self._rows(
                db,
                """
                SELECT speaker, body, created_at FROM messages
                WHERE conversation_id=:conversation_id
                    AND (turn_id IS NULL OR turn_id != :turn_id)
                ORDER BY id DESC LIMIT :limit
                """,
                {"conversation_id": conversation_id, "turn_id": exclude_turn_id, "limit": limit},
            )
            return list(reversed(rows))
