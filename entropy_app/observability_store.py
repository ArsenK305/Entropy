"""Persistence operations and read models for the Argus event stream."""

from __future__ import annotations

from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection

from entropy_app.time_utils import now

LATEST_ORDER_EVENT_LIMIT = 100


def insert_observability_event(
    db: Connection,
    *,
    correlation_id: str | None,
    source: str,
    event_type: str,
    status: str,
    detail: str,
    created_at: str | None = None,
    idempotency_key: str | None = None,
) -> bool:
    """Insert an event using the caller's transaction and deduplication key."""
    if idempotency_key is not None and (
        not isinstance(idempotency_key, str)
        or not idempotency_key.strip()
        or len(idempotency_key) > 200
    ):
        raise ValueError("Observability event idempotency key is invalid.")

    inserted = db.execute(
        text("""
            INSERT INTO observability_events (
                correlation_id, source, event_type, status, detail,
                created_at, idempotency_key
            ) VALUES (
                :correlation_id, :source, :event_type, :status, :detail,
                :created_at, :idempotency_key
            )
            ON CONFLICT (idempotency_key) DO NOTHING
        """),
        {
            "correlation_id": correlation_id,
            "source": source,
            "event_type": event_type,
            "status": status,
            "detail": detail,
            "created_at": created_at or now(),
            "idempotency_key": idempotency_key,
        },
    ).rowcount
    return bool(inserted)


class ObservabilityStore:
    """Own Argus event writes and dashboard read models."""

    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def _rows(db: Connection, query: str, params: dict | None = None) -> list[dict]:
        return [dict(row) for row in db.execute(text(query), params or {}).mappings().all()]

    def add_observability_event(
        self,
        correlation_id: str | None,
        source: str,
        event_type: str,
        status: str,
        detail: str,
        idempotency_key: str | None = None,
    ) -> bool:
        with self.engine.begin() as db:
            return insert_observability_event(
                db,
                correlation_id=correlation_id,
                source=source,
                event_type=event_type,
                status=status,
                detail=detail,
                idempotency_key=idempotency_key,
            )

    def list_observability_events(self, limit: int = 50) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 100))
        with self.engine.connect() as db:
            return self._rows(
                db,
                """
                SELECT id, correlation_id, source, event_type, status, detail, created_at
                FROM observability_events
                ORDER BY id DESC
                LIMIT :limit
                """,
                {"limit": bounded_limit},
            )

    def observability_summary(self, since: str) -> dict:
        with self.engine.connect() as db:
            today_count = db.execute(
                text("SELECT COUNT(*) FROM observability_events WHERE created_at >= :since"),
                {"since": since},
            ).scalar_one()
            orders_today = db.execute(
                text("SELECT COUNT(*) FROM orders WHERE created_at >= :since"),
                {"since": since},
            ).scalar_one()
            latest_order_events = self._rows(
                db,
                """
                SELECT events.id, events.correlation_id, events.source,
                       events.event_type, events.status, events.detail, events.created_at
                FROM observability_events AS events
                WHERE events.correlation_id = (
                    SELECT id FROM orders
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                )
                ORDER BY events.id DESC
                LIMIT :limit
                """,
                {"limit": LATEST_ORDER_EVENT_LIMIT + 1},
            )
            latest_order_events_truncated = len(latest_order_events) > LATEST_ORDER_EVENT_LIMIT
            latest_order_events = latest_order_events[:LATEST_ORDER_EVENT_LIMIT]
            failed_count = db.execute(
                text(
                    "SELECT COUNT(*) FROM observability_events "
                    "WHERE created_at >= :since AND status='failed'"
                ),
                {"since": since},
            ).scalar_one()
            completed_workflows_count = db.execute(
                text("""
                    SELECT COUNT(DISTINCT correlation_id) FROM observability_events
                    WHERE created_at >= :since
                      AND source = 'n8n'
                      AND event_type = 'workflow.completed'
                      AND status = 'completed'
                """),
                {"since": since},
            ).scalar_one()
            workflow_rows = self._rows(
                db,
                """
                SELECT events.id, events.correlation_id, events.source,
                       events.event_type, events.status, events.detail, events.created_at
                FROM observability_events AS events
                JOIN (
                    SELECT MAX(id) AS id
                    FROM observability_events
                    WHERE source IN ('n8n', 'entropy', 'psyche', 'ophira', 'veltrics', 'workspace_agent', 'wormhole', 'redshift')
                    GROUP BY source, COALESCE(NULLIF(correlation_id, ''), source)
                ) AS latest ON latest.id=events.id
                ORDER BY events.id DESC
                """,
            )

        latest_status: dict[tuple[str, str], str] = {}
        latest_component_events: dict[str, dict] = {}
        active_agent_events: list[dict] = []
        for item in workflow_rows:
            key = (item["source"], item["correlation_id"] or item["source"])
            is_latest_for_branch = key not in latest_status
            if is_latest_for_branch:
                latest_status[key] = item["status"]
            latest_component_events.setdefault(item["source"], item)
            if item["source"] in {"entropy", "psyche", "ophira", "veltrics", "workspace_agent"}:
                if is_latest_for_branch and item["status"] in {"running", "started"}:
                    active_agent_events.append(item)

        active_workflows = sum(
            source == "n8n" and status in {"running", "started"}
            for (source, _), status in latest_status.items()
        )
        active_agents = sum(
            source in {"entropy", "psyche", "ophira", "veltrics", "workspace_agent"}
            and status in {"running", "started"}
            for (source, _), status in latest_status.items()
        )
        return {
            "events_today": int(today_count),
            "orders_today": int(orders_today),
            "latest_order_events": latest_order_events,
            "latest_order_events_truncated": latest_order_events_truncated,
            "failed_today": int(failed_count),
            "completed_workflows_today": int(completed_workflows_count),
            "active_workflows": active_workflows,
            "active_agents": active_agents,
            "active_agent_events": active_agent_events,
            "latest_component_events": list(latest_component_events.values()),
        }
