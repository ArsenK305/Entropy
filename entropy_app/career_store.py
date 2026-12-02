"""SQLAlchemy-backed persistence for the career application tracker."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection

from entropy_app.career import (
    CAREER_APPLICATION_SEARCH_FIELDS,
    CAREER_APPLICATION_STATUSES,
    CAREER_SUBMITTED_STATUSES,
    career_application_search_key,
    normalize_career_search_text,
)
from entropy_app.idempotency import IdempotencyConflict
from entropy_app.time_utils import now


class CareerApplicationStore:
    """Persist and query career applications and their activity history."""

    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def _rows(db: Connection, query: str, params: dict | None = None) -> list[dict]:
        return [dict(row) for row in db.execute(text(query), params or {}).mappings().all()]

    @staticmethod
    def _rows_without_search_key(
        db: Connection,
        query: str,
        params: dict | None = None,
    ) -> list[dict]:
        """Read tracker rows without exposing the private, derived search key."""
        return [
            {field: value for field, value in row.items() if field != "search_key"}
            for row in CareerApplicationStore._rows(db, query, params)
        ]

    def list_career_applications(self, limit: int = 100) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 200))
        with self.engine.connect() as db:
            return self._rows_without_search_key(
                db,
                "SELECT * FROM career_applications ORDER BY updated_at DESC, created_at DESC, id DESC LIMIT :limit",
                {"limit": bounded_limit},
            )

    def career_tracker_context_snapshot(self, limit: int = 8) -> dict:
        """Read a small next-action snapshot without notes, contacts or job text."""
        bounded_limit = max(1, min(int(limit), 8))
        params = {"limit": bounded_limit + 1}
        with self.engine.connect() as db:
            actions = self._rows(
                db,
                """
                SELECT ai.id, ai.application_id, ai.title, ai.due_date,
                    ca.company, ca.job_title, ca.status AS application_status
                FROM career_application_action_items ai
                JOIN career_applications ca ON ca.id=ai.application_id
                WHERE ai.status='planned'
                    AND ca.status NOT IN ('rejected', 'no_response', 'withdrawn', 'archived')
                ORDER BY ai.due_date ASC, ai.created_at ASC, ai.id ASC
                LIMIT :limit
                """,
                params,
            )
            follow_ups = self._rows(
                db,
                """
                SELECT id AS application_id, company, job_title, status,
                    follow_up_date
                FROM career_applications
                WHERE follow_up_date IS NOT NULL
                    AND status NOT IN ('rejected', 'no_response', 'withdrawn', 'archived')
                ORDER BY follow_up_date ASC, created_at ASC, id ASC
                LIMIT :limit
                """,
                params,
            )
        return {
            "actions": actions[:bounded_limit],
            "more_actions": len(actions) > bounded_limit,
            "follow_ups": follow_ups[:bounded_limit],
            "more_follow_ups": len(follow_ups) > bounded_limit,
        }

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
        """Return a stable filtered keyset page ordered by immutable creation time and ID."""
        bounded_limit = max(1, min(int(limit), 100))
        cursor_parts = (before_created_at, before_id)
        has_cursor = any(part is not None for part in cursor_parts)
        if has_cursor and any(part is None for part in cursor_parts):
            raise ValueError("Cursor must include creation time and ID.")
        if status is not None and status not in CAREER_APPLICATION_STATUSES:
            raise ValueError("Unknown career application status.")
        trimmed_search = search.strip()
        if len(trimmed_search) > 200:
            raise ValueError("Career application search is too long.")
        if conversation_id is not None and (
            not conversation_id
            or conversation_id.strip() != conversation_id
            or len(conversation_id) > 64
            or any(ord(character) < 32 or ord(character) == 127 for character in conversation_id)
        ):
            raise ValueError("Career application conversation ID is invalid.")
        normalized_search = normalize_career_search_text(trimmed_search)
        if due_by is not None and status is not None:
            raise ValueError("Follow-up filter cannot be combined with a status filter.")
        if follow_up_after is not None and due_by is None:
            raise ValueError("Follow-up date range requires an upper boundary.")
        if due_by is not None and follow_up_after is not None and follow_up_after >= due_by:
            raise ValueError("Follow-up date range is invalid.")

        filter_clauses: list[str] = []
        cursor_clause = ""
        params: dict[str, object] = {"limit": bounded_limit + 1}
        if has_cursor:
            cursor_clause = """(
                created_at < :before_created_at
                OR (created_at = :before_created_at AND id < :before_id)
            )"""
            params.update({
                "before_created_at": before_created_at,
                "before_id": before_id,
            })
        if status is not None:
            filter_clauses.append("status = :status")
            params["status"] = status
        if conversation_id is not None:
            filter_clauses.append("conversation_id = :conversation_id")
            params["conversation_id"] = conversation_id
        if due_by is not None:
            filter_clauses.append("""(
                status NOT IN ('rejected', 'no_response', 'withdrawn', 'archived')
                AND follow_up_date IS NOT NULL
                AND follow_up_date <= :due_by
            )""")
            params["due_by"] = due_by
        if follow_up_after is not None:
            filter_clauses.append("follow_up_date > :follow_up_after")
            params["follow_up_after"] = follow_up_after
        if normalized_search:
            escaped_search = (
                normalized_search.replace("!", "!!")
                .replace("%", "!%")
                .replace("_", "!_")
            )
            params["search_pattern"] = f"%{escaped_search}%"
            filter_clauses.append("search_key LIKE :search_pattern ESCAPE '!'")
        filter_where = f"WHERE {' AND '.join(filter_clauses)}" if filter_clauses else ""
        page_clauses = [*filter_clauses]
        if cursor_clause:
            page_clauses.append(cursor_clause)
        where_clause = f"WHERE {' AND '.join(page_clauses)}" if page_clauses else ""

        with self.engine.connect() as db:
            total_count = db.execute(
                text(f"SELECT COUNT(*) FROM career_applications {filter_where}"),
                {key: value for key, value in params.items() if key not in {"limit", "before_created_at", "before_id"}},
            ).scalar_one()
            rows = self._rows_without_search_key(
                db,
                f"""
                SELECT * FROM career_applications
                {where_clause}
                ORDER BY created_at DESC, id DESC
                LIMIT :limit
                """,
                params,
            )

        has_more = len(rows) > bounded_limit
        page = rows[:bounded_limit]
        last = page[-1] if page else None
        next_cursor = None
        if has_more and last:
            next_cursor = {
                "created_at": last["created_at"],
                "id": last["id"],
            }
        return {
            "applications": page,
            "has_more": has_more,
            "next_cursor": next_cursor,
            "total_count": int(total_count),
        }

    def career_application_summary(self, as_of_date: str) -> dict:
        """Return whole-tracker counts without loading application records into the UI."""
        upcoming_through = (datetime.fromisoformat(as_of_date) + timedelta(days=7)).date().isoformat()
        status_counts = {status: 0 for status in CAREER_APPLICATION_STATUSES}
        submitted_placeholders = ", ".join(
            f":submitted_{index}" for index in range(len(CAREER_SUBMITTED_STATUSES))
        )
        reached_stage_params = {
            f"submitted_{index}": status
            for index, status in enumerate(CAREER_SUBMITTED_STATUSES)
        }
        reached_stage_params.update(
            {"interview_status": "interview", "offer_status": "offer"}
        )
        with self.engine.connect() as db:
            rows = db.execute(
                text("""
                    SELECT
                        status,
                        COUNT(*) AS count,
                        SUM(CASE
                            WHEN status NOT IN ('rejected', 'no_response', 'withdrawn', 'archived')
                                AND follow_up_date IS NOT NULL
                                AND follow_up_date <= :as_of_date
                            THEN 1 ELSE 0
                        END) AS due_follow_up_count,
                        SUM(CASE
                            WHEN status NOT IN ('rejected', 'no_response', 'withdrawn', 'archived')
                                AND follow_up_date IS NOT NULL
                                AND follow_up_date > :as_of_date
                                AND follow_up_date <= :upcoming_through
                            THEN 1 ELSE 0
                        END) AS upcoming_follow_up_count
                    FROM career_applications
                    GROUP BY status
                """),
                {"as_of_date": as_of_date, "upcoming_through": upcoming_through},
            ).mappings().all()
            reached_stages = db.execute(
                text(f"""
                    WITH reached AS (
                        SELECT application_id, to_value AS status
                        FROM career_application_activity
                        WHERE event_type = 'status_changed'
                        UNION ALL
                        SELECT id AS application_id, status
                        FROM career_applications
                    )
                    SELECT
                        COUNT(DISTINCT CASE
                            WHEN status IN ({submitted_placeholders}) THEN application_id
                        END) AS submitted_count,
                        COUNT(DISTINCT CASE
                            WHEN status = :interview_status THEN application_id
                        END) AS interview_count,
                        COUNT(DISTINCT CASE
                            WHEN status = :offer_status THEN application_id
                        END) AS offer_count
                    FROM reached
                """),
                reached_stage_params,
            ).mappings().one()

        total_count = 0
        due_follow_up_count = 0
        upcoming_follow_up_count = 0
        for row in rows:
            status = row["status"]
            count = int(row["count"])
            if status in status_counts:
                status_counts[status] = count
                total_count += count
                due_follow_up_count += int(row["due_follow_up_count"] or 0)
                upcoming_follow_up_count += int(row["upcoming_follow_up_count"] or 0)

        return {
            "total_count": total_count,
            "status_counts": status_counts,
            "due_follow_up_count": due_follow_up_count,
            "upcoming_follow_up_count": upcoming_follow_up_count,
            "reached_stages": {
                "submitted_count": int(reached_stages["submitted_count"] or 0),
                "interview_count": int(reached_stages["interview_count"] or 0),
                "offer_count": int(reached_stages["offer_count"] or 0),
            },
            "as_of_date": as_of_date,
        }

    def create_career_application(self, application_id: str, values: dict) -> dict:
        return self.create_career_applications([(application_id, values)])[0]

    def create_career_applications(
        self,
        records: list[tuple[str, dict]],
        status_history: dict[str, list[str]] | None = None,
    ) -> list[dict]:
        """Insert a validated batch and its initial history in one transaction."""
        if not records:
            return []
        status_history = status_history or {}
        record_ids = {application_id for application_id, _ in records}
        if set(status_history) - record_ids:
            raise ValueError("Career application history refers to an uninserted record.")
        for application_id, values in records:
            transitions = status_history.get(application_id, [])
            if any(status not in CAREER_APPLICATION_STATUSES for status in transitions):
                raise ValueError("Career application history contains an unsupported status.")
            if transitions and transitions[-1] != values.get("status"):
                raise ValueError("Career application history must end at the inserted status.")
            if "saved" in transitions:
                raise ValueError("Career application history must start after the saved stage.")

        stamp = now()
        applications = []
        with self.engine.begin() as db:
            for application_id, values in records:
                record_values = {
                    "job_description": "",
                    "contact_email": "",
                    "interest_rating": None,
                    **values,
                }
                db.execute(
                    text(
                        """
                        INSERT INTO career_applications (
                            id, company, job_title, job_description, source_url, contact_name, contact_email, contact_url, location, salary_range,
                            status, notes, conversation_id, follow_up_date, interest_rating, search_key, created_at, updated_at
                        ) VALUES (
                            :id, :company, :job_title, :job_description, :source_url, :contact_name, :contact_email, :contact_url, :location, :salary_range,
                            :status, :notes, :conversation_id, :follow_up_date, :interest_rating, :search_key, :created_at, :updated_at
                        )
                        """
                    ),
                    {
                        "id": application_id,
                        **record_values,
                        "search_key": career_application_search_key(record_values),
                        "created_at": stamp,
                        "updated_at": stamp,
                    },
                )
                db.execute(
                    text(
                        """
                        INSERT INTO career_application_activity (
                            application_id, event_type, from_value, to_value, created_at
                        ) VALUES (:application_id, 'created', NULL, NULL, :created_at)
                        """
                    ),
                    {"application_id": application_id, "created_at": stamp},
                )
                previous_status = "saved"
                for status in status_history.get(application_id, []):
                    db.execute(
                        text(
                            """
                            INSERT INTO career_application_activity (
                                application_id, event_type, from_value, to_value, created_at
                            ) VALUES (:application_id, 'status_changed', :from_value, :to_value, :created_at)
                            """
                        ),
                        {
                            "application_id": application_id,
                            "from_value": previous_status,
                            "to_value": status,
                            "created_at": stamp,
                        },
                    )
                    previous_status = status
                rows = self._rows_without_search_key(
                    db,
                    "SELECT * FROM career_applications WHERE id=:id",
                    {"id": application_id},
                )
                if rows:
                    applications.append(rows[0])
        return applications

    def update_career_application(self, application_id: str, values: dict) -> dict | None:
        allowed_fields = {
            "company",
            "job_title",
            "job_description",
            "source_url",
            "contact_name",
            "contact_email",
            "contact_url",
            "location",
            "salary_range",
            "status",
            "notes",
            "conversation_id",
            "follow_up_date",
            "interest_rating",
        }
        if not values or set(values) - allowed_fields:
            raise ValueError("Career application update contains unsupported fields.")
        with self.engine.begin() as db:
            current = db.execute(
                text(
                    "SELECT status, follow_up_date, conversation_id, company, job_title, job_description, location, contact_name, contact_email, notes "
                    "FROM career_applications WHERE id=:id"
                ),
                {"id": application_id},
            ).mappings().first()
            if current is None:
                return None
            updated_values = dict(values)
            if any(field in values for field in CAREER_APPLICATION_SEARCH_FIELDS):
                searchable_values = dict(current)
                searchable_values.update(values)
                updated_values["search_key"] = career_application_search_key(searchable_values)
            assignments = ", ".join(f"{field}=:{field}" for field in updated_values)
            stamp = now()
            db.execute(
                text(
                    f"UPDATE career_applications SET {assignments}, updated_at=:updated_at WHERE id=:id"
                ),
                {**updated_values, "updated_at": stamp, "id": application_id},
            )
            events = []
            if "status" in values and values["status"] != current["status"]:
                events.append(("status_changed", current["status"], values["status"]))
            if "follow_up_date" in values and values["follow_up_date"] != current["follow_up_date"]:
                events.append(("follow_up_changed", current["follow_up_date"], values["follow_up_date"]))
            if "conversation_id" in values and values["conversation_id"] != current["conversation_id"]:
                event_type = "conversation_linked" if values["conversation_id"] else "conversation_unlinked"
                events.append((event_type, current["conversation_id"], values["conversation_id"]))
            for event_type, from_value, to_value in events:
                db.execute(
                    text(
                        """
                        INSERT INTO career_application_activity (
                            application_id, event_type, from_value, to_value, created_at
                        ) VALUES (:application_id, :event_type, :from_value, :to_value, :created_at)
                        """
                    ),
                    {
                        "application_id": application_id,
                        "event_type": event_type,
                        "from_value": from_value,
                        "to_value": to_value,
                        "created_at": stamp,
                    },
                )
            rows = self._rows_without_search_key(
                db,
                "SELECT * FROM career_applications WHERE id=:id",
                {"id": application_id},
            )
        return rows[0] if rows else None

    def delete_career_application(self, application_id: str) -> bool:
        """Delete one tracker entry and its cascading activity history."""
        with self.engine.begin() as db:
            result = db.execute(
                text("DELETE FROM career_applications WHERE id=:id"),
                {"id": application_id},
            )
        return result.rowcount > 0

    def list_career_application_activity(
        self,
        application_id: str,
        limit: int = 100,
    ) -> list[dict] | None:
        bounded_limit = max(1, min(int(limit), 200))
        with self.engine.connect() as db:
            exists = db.execute(
                text("SELECT 1 FROM career_applications WHERE id=:id"),
                {"id": application_id},
            ).first()
            if exists is None:
                return None
            return self._rows(
                db,
                """
                SELECT id, event_type, from_value, to_value, note, created_at
                FROM career_application_activity
                WHERE application_id=:application_id
                ORDER BY created_at DESC, id DESC
                LIMIT :limit
                """,
                {"application_id": application_id, "limit": bounded_limit},
            )

    def add_career_application_activity(
        self,
        application_id: str,
        activity_type: str,
        note: str,
        request_id: str | None = None,
    ) -> dict | None:
        """Add or replay a user action, returning None if its application is missing."""
        event_type = f"manual_{activity_type}"
        with self.engine.begin() as db:
            exists = db.execute(
                text("SELECT 1 FROM career_applications WHERE id=:id"),
                {"id": application_id},
            ).first()
            if exists is None:
                return None
            row = db.execute(
                text(
                    """
                    INSERT INTO career_application_activity (
                        application_id, event_type, from_value, to_value, note,
                        created_at, client_request_id
                    ) VALUES (
                        :application_id, :event_type, NULL, NULL, :note,
                        :created_at, :client_request_id
                    )
                    ON CONFLICT (client_request_id) DO NOTHING
                    RETURNING id, event_type, from_value, to_value, note, created_at
                    """
                ),
                {
                    "application_id": application_id,
                    "event_type": event_type,
                    "note": note,
                    "created_at": now(),
                    "client_request_id": request_id,
                },
            ).mappings().first()
            if row is None and request_id is not None:
                row = db.execute(
                    text(
                        """
                        SELECT id, application_id, event_type, from_value, to_value,
                            note, created_at, client_request_id
                        FROM career_application_activity
                        WHERE client_request_id=:client_request_id
                        """
                    ),
                    {"client_request_id": request_id},
                ).mappings().first()
                if row is None:
                    raise RuntimeError("The conflicting career activity request was not found.")
                if (
                    row["application_id"] != application_id
                    or row["event_type"] != event_type
                    or row["note"] != note
                ):
                    raise IdempotencyConflict(
                        "This request ID was already used for a different career activity."
                    )
                row = {
                    key: row[key]
                    for key in (
                        "id",
                        "event_type",
                        "from_value",
                        "to_value",
                        "note",
                        "created_at",
                    )
                }
        return dict(row) if row is not None else None

    def list_career_application_action_items(
        self,
        application_id: str,
        limit: int = 100,
    ) -> list[dict] | None:
        """Return an application's planned actions, or None if it is missing."""
        bounded_limit = max(1, min(int(limit), 200))
        with self.engine.connect() as db:
            exists = db.execute(
                text("SELECT 1 FROM career_applications WHERE id=:id"),
                {"id": application_id},
            ).first()
            if exists is None:
                return None
            return self._rows(
                db,
                """
                SELECT id, application_id, title, due_date, status, created_at, updated_at
                FROM career_application_action_items
                WHERE application_id=:application_id
                ORDER BY
                    CASE status WHEN 'planned' THEN 0 WHEN 'completed' THEN 1 ELSE 2 END,
                    due_date ASC,
                    created_at ASC,
                    id ASC
                LIMIT :limit
                """,
                {"application_id": application_id, "limit": bounded_limit},
            )

    def list_career_action_items_overview(
        self,
        as_of_date: str,
        limit: int = 8,
    ) -> dict:
        """Return whole-tracker counts and the nearest planned actions."""
        bounded_limit = max(1, min(int(limit), 50))
        upcoming_through = (
            datetime.fromisoformat(as_of_date) + timedelta(days=7)
        ).date().isoformat()
        with self.engine.connect() as db:
            counts = db.execute(
                text(
                    """
                    SELECT
                        COUNT(*) AS planned_count,
                        SUM(CASE WHEN due_date <= :as_of_date THEN 1 ELSE 0 END) AS due_count,
                        SUM(CASE
                            WHEN due_date > :as_of_date AND due_date <= :upcoming_through
                                THEN 1 ELSE 0
                        END) AS upcoming_count
                    FROM career_application_action_items
                    WHERE status='planned'
                    """
                ),
                {"as_of_date": as_of_date, "upcoming_through": upcoming_through},
            ).mappings().one()
            rows = self._rows_without_search_key(
                db,
                """
                SELECT
                    ai.id AS action_id,
                    ai.application_id AS action_application_id,
                    ai.title AS action_title,
                    ai.due_date AS action_due_date,
                    ai.status AS action_status,
                    ai.created_at AS action_created_at,
                    ai.updated_at AS action_updated_at,
                    ca.id AS application_id,
                    ca.company,
                    ca.job_title,
                    ca.job_description,
                    ca.source_url,
                    ca.contact_name,
                    ca.contact_email,
                    ca.contact_url,
                    ca.location,
                    ca.salary_range,
                    ca.interest_rating,
                    ca.status AS application_status,
                    ca.notes,
                    ca.conversation_id,
                    ca.follow_up_date,
                    ca.created_at AS application_created_at,
                    ca.updated_at AS application_updated_at
                FROM career_application_action_items ai
                JOIN career_applications ca ON ca.id=ai.application_id
                WHERE ai.status='planned'
                ORDER BY ai.due_date ASC, ai.created_at ASC, ai.id ASC
                LIMIT :limit
                """,
                {"limit": bounded_limit},
            )

        items = [
            {
                "item": {
                    "id": row["action_id"],
                    "application_id": row["action_application_id"],
                    "title": row["action_title"],
                    "due_date": row["action_due_date"],
                    "status": row["action_status"],
                    "created_at": row["action_created_at"],
                    "updated_at": row["action_updated_at"],
                },
                "application": {
                    "id": row["application_id"],
                    "company": row["company"],
                    "job_title": row["job_title"],
                    "job_description": row["job_description"],
                    "source_url": row["source_url"],
                    "contact_name": row["contact_name"],
                    "contact_email": row["contact_email"],
                    "contact_url": row["contact_url"],
                    "location": row["location"],
                    "salary_range": row["salary_range"],
                    "interest_rating": row["interest_rating"],
                    "status": row["application_status"],
                    "notes": row["notes"],
                    "conversation_id": row["conversation_id"],
                    "follow_up_date": row["follow_up_date"],
                    "created_at": row["application_created_at"],
                    "updated_at": row["application_updated_at"],
                },
            }
            for row in rows
        ]
        return {
            "items": items,
            "planned_count": int(counts["planned_count"] or 0),
            "due_count": int(counts["due_count"] or 0),
            "upcoming_count": int(counts["upcoming_count"] or 0),
            "as_of_date": as_of_date,
        }

    def create_career_application_action_item(
        self,
        application_id: str,
        action_item_id: str,
        values: dict[str, str],
    ) -> dict | None:
        """Create one planned action, returning None if its application is missing."""
        stamp = now()
        with self.engine.begin() as db:
            exists = db.execute(
                text("SELECT 1 FROM career_applications WHERE id=:id"),
                {"id": application_id},
            ).first()
            if exists is None:
                return None
            db.execute(
                text(
                    """
                    INSERT INTO career_application_action_items (
                        id, application_id, title, due_date, status, created_at, updated_at
                    ) VALUES (
                        :id, :application_id, :title, :due_date, 'planned', :created_at, :updated_at
                    )
                    """
                ),
                {
                    "id": action_item_id,
                    "application_id": application_id,
                    **values,
                    "created_at": stamp,
                    "updated_at": stamp,
                },
            )
            row = db.execute(
                text(
                    """
                    SELECT id, application_id, title, due_date, status, created_at, updated_at
                    FROM career_application_action_items
                    WHERE id=:id AND application_id=:application_id
                    """
                ),
                {"id": action_item_id, "application_id": application_id},
            ).mappings().first()
        return dict(row) if row is not None else None

    def update_career_application_action_item_status(
        self,
        application_id: str,
        action_item_id: str,
        status: str,
    ) -> dict | None:
        """Update an action's state without allowing cross-application access."""
        with self.engine.begin() as db:
            result = db.execute(
                text(
                    """
                    UPDATE career_application_action_items
                    SET status=:status, updated_at=:updated_at
                    WHERE id=:id AND application_id=:application_id
                    """
                ),
                {
                    "id": action_item_id,
                    "application_id": application_id,
                    "status": status,
                    "updated_at": now(),
                },
            )
            if result.rowcount == 0:
                return None
            row = db.execute(
                text(
                    """
                    SELECT id, application_id, title, due_date, status, created_at, updated_at
                    FROM career_application_action_items
                    WHERE id=:id AND application_id=:application_id
                    """
                ),
                {"id": action_item_id, "application_id": application_id},
            ).mappings().first()
        return dict(row) if row is not None else None

    def update_career_application_action_item(
        self,
        application_id: str,
        action_item_id: str,
        values: dict[str, str],
    ) -> dict | None:
        """Edit one action's description and due date within its application."""
        with self.engine.begin() as db:
            result = db.execute(
                text(
                    """
                    UPDATE career_application_action_items
                    SET title=:title, due_date=:due_date, updated_at=:updated_at
                    WHERE id=:id AND application_id=:application_id AND status='planned'
                    """
                ),
                {
                    **values,
                    "updated_at": now(),
                    "id": action_item_id,
                    "application_id": application_id,
                },
            )
            if result.rowcount == 0:
                return None
            row = db.execute(
                text(
                    """
                    SELECT id, application_id, title, due_date, status, created_at, updated_at
                    FROM career_application_action_items
                    WHERE id=:id AND application_id=:application_id
                    """
                ),
                {"id": action_item_id, "application_id": application_id},
            ).mappings().first()
        return dict(row) if row is not None else None

    def get_career_application_message_draft(
        self,
        application_id: str,
    ) -> dict | None:
        """Read a private draft, distinguishing an empty draft from a missing vacancy."""
        with self.engine.connect() as db:
            row = db.execute(
                text(
                    """
                    SELECT d.body, d.updated_at
                    FROM career_applications AS a
                    LEFT JOIN career_application_message_drafts AS d
                        ON d.application_id=a.id
                    WHERE a.id=:application_id
                    """
                ),
                {"application_id": application_id},
            ).mappings().first()
        if row is None:
            return None
        if row["body"] is None:
            return {"text": None, "updated_at": None}
        return {"text": row["body"], "updated_at": row["updated_at"]}

    def save_career_application_message_draft(
        self,
        application_id: str,
        body: str,
    ) -> dict | None:
        """Insert or replace the single local message draft for one vacancy."""
        stamp = now()
        with self.engine.begin() as db:
            exists = db.execute(
                text("SELECT 1 FROM career_applications WHERE id=:application_id"),
                {"application_id": application_id},
            ).first()
            if exists is None:
                return None
            db.execute(
                text(
                    """
                    INSERT INTO career_application_message_drafts (
                        application_id, body, updated_at
                    ) VALUES (:application_id, :body, :updated_at)
                    ON CONFLICT (application_id) DO UPDATE SET
                        body=excluded.body,
                        updated_at=excluded.updated_at
                    """
                ),
                {
                    "application_id": application_id,
                    "body": body,
                    "updated_at": stamp,
                },
            )
            row = db.execute(
                text(
                    """
                    SELECT body AS text, updated_at
                    FROM career_application_message_drafts
                    WHERE application_id=:application_id
                    """
                ),
                {"application_id": application_id},
            ).mappings().first()
        return dict(row) if row is not None else None

    def delete_career_application_message_draft(
        self,
        application_id: str,
    ) -> bool | None:
        """Delete the draft; return None when its parent vacancy does not exist."""
        with self.engine.begin() as db:
            exists = db.execute(
                text("SELECT 1 FROM career_applications WHERE id=:application_id"),
                {"application_id": application_id},
            ).first()
            if exists is None:
                return None
            db.execute(
                text(
                    "DELETE FROM career_application_message_drafts "
                    "WHERE application_id=:application_id"
                ),
                {"application_id": application_id},
            )
        return True
