"""Persistence operations for orders, webhook delivery, and related events."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection

from entropy_app.idempotency import IdempotencyConflict
from entropy_app.observability_store import insert_observability_event
from entropy_app.time_utils import now


class OrderStore:
    """Own order state and outbox delivery with transactionally paired events."""

    ORDER_TRANSITIONS = {
        "created": {"submitted", "running", "completed", "failed"},
        "submitted": {"running", "completed", "failed"},
        "running": {"completed", "failed"},
        "completed": set(),
        "failed": set(),
    }

    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def _rows(db: Connection, query: str, params: dict | None = None) -> list[dict]:
        return [dict(row) for row in db.execute(text(query), params or {}).mappings().all()]

    def create_order(
        self,
        order_id: str,
        product_id: str,
        product_name: str,
        source: str,
        request_id: str | None = None,
        dispatch_requested: bool = False,
    ) -> tuple[dict, bool]:
        stamp = now()
        with self.engine.begin() as db:
            inserted = db.execute(
                text("""
                    INSERT INTO orders
                        (id, product_id, product_name, status, created_at, updated_at, request_id)
                    VALUES
                        (:id, :product_id, :product_name, 'created', :created_at, :updated_at, :request_id)
                    ON CONFLICT (request_id) DO NOTHING
                """),
                {
                    "id": order_id,
                    "product_id": product_id,
                    "product_name": product_name,
                    "created_at": stamp,
                    "updated_at": stamp,
                    "request_id": request_id,
                },
            ).rowcount
            if not inserted:
                existing = db.execute(
                    text("SELECT * FROM orders WHERE request_id=:request_id"),
                    {"request_id": request_id},
                ).mappings().first()
                if existing is None:
                    raise RuntimeError("An order insert was ignored without a matching request ID.")
                if existing["product_id"] != product_id:
                    raise IdempotencyConflict("This request ID was already used for another product.")
                return {
                    "id": existing["id"],
                    "product_id": existing["product_id"],
                    "product_name": existing["product_name"],
                    "status": existing["status"],
                    "created_at": existing["created_at"],
                }, False

            insert_observability_event(
                db,
                correlation_id=order_id,
                source=source,
                event_type="order.created",
                status="created",
                detail=f"Тестовый заказ: {product_name}",
                created_at=stamp,
            )
            if dispatch_requested:
                db.execute(
                    text("""
                        INSERT INTO n8n_dispatch_outbox (
                            order_id, status, attempt_count, available_at,
                            created_at, updated_at
                        ) VALUES (
                            :order_id, 'pending', 0, :available_at,
                            :created_at, :updated_at
                        )
                    """),
                    {
                        "order_id": order_id,
                        "available_at": stamp,
                        "created_at": stamp,
                        "updated_at": stamp,
                    },
                )
                insert_observability_event(
                    db,
                    correlation_id=order_id,
                    source="n8n",
                    event_type="workflow.dispatch_queued",
                    status="waiting",
                    detail="Передача заказа в n8n поставлена в очередь.",
                    created_at=stamp,
                    idempotency_key=f"outbox:{order_id}:queued",
                )
        return {
            "id": order_id,
            "product_id": product_id,
            "product_name": product_name,
            "status": "created",
            "created_at": stamp,
        }, True

    def get_order(self, order_id: str) -> dict | None:
        with self.engine.connect() as db:
            rows = self._rows(db, "SELECT * FROM orders WHERE id=:id", {"id": order_id})
            return rows[0] if rows else None

    def claim_n8n_dispatch(self, lease_seconds: int = 30) -> dict | None:
        """Atomically lease the next due webhook delivery and return its order."""
        stamp = now()
        lease_expires_at = (
            datetime.now(timezone.utc) + timedelta(seconds=max(5, lease_seconds))
        ).isoformat(timespec="seconds")
        lease_token = str(uuid4())
        eligible = """
            (status='pending' AND available_at<=:now)
            OR (status='running' AND lease_expires_at<=:now)
        """
        with self.engine.begin() as db:
            candidate = db.execute(
                text(f"""
                    SELECT order_id
                    FROM n8n_dispatch_outbox
                    WHERE {eligible}
                    ORDER BY available_at, created_at, order_id
                    LIMIT 1
                """),
                {"now": stamp},
            ).first()
            if candidate is None:
                return None

            updated = db.execute(
                text(f"""
                    UPDATE n8n_dispatch_outbox
                    SET status='running', attempt_count=attempt_count+1,
                        lease_token=:lease_token, lease_expires_at=:lease_expires_at,
                        updated_at=:updated_at
                    WHERE order_id=:order_id AND ({eligible})
                """),
                {
                    "lease_token": lease_token,
                    "lease_expires_at": lease_expires_at,
                    "updated_at": stamp,
                    "order_id": candidate.order_id,
                    "now": stamp,
                },
            )
            if updated.rowcount != 1:
                return None

            dispatch = db.execute(
                text("""
                    SELECT o.id, o.product_id, o.product_name, o.status,
                           o.created_at, b.attempt_count
                    FROM orders AS o
                    JOIN n8n_dispatch_outbox AS b ON b.order_id=o.id
                    WHERE o.id=:order_id AND b.lease_token=:lease_token
                """),
                {"order_id": candidate.order_id, "lease_token": lease_token},
            ).mappings().first()
            if dispatch is None:
                return None
            return {**dict(dispatch), "lease_token": lease_token}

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
        """Persist a delivery outcome; reject results from expired leases."""
        stamp = now()
        with self.engine.begin() as db:
            row = db.execute(
                text("""
                    SELECT attempt_count FROM n8n_dispatch_outbox
                    WHERE order_id=:order_id AND status='running' AND lease_token=:lease_token
                """),
                {"order_id": order_id, "lease_token": lease_token},
            ).first()
            if row is None:
                return None

            attempt_count = int(row.attempt_count)
            if accepted:
                status = "delivered"
                event_type = "workflow.dispatched"
                event_status = "accepted"
                detail = "n8n вернул успешный HTTP-ответ по webhook."
                idempotency_key = f"outbox:{order_id}:delivered"
                available_at = stamp
                delivered_at = stamp
            elif retryable and attempt_count < max_attempts:
                status = "pending"
                event_type = "workflow.dispatch_retry"
                event_status = "waiting"
                delay = retry_delays[min(attempt_count - 1, len(retry_delays) - 1)] if retry_delays else 60
                available_at = (
                    datetime.now(timezone.utc) + timedelta(seconds=max(1, delay))
                ).isoformat(timespec="seconds")
                delivered_at = None
                reason = f"HTTP {http_status}" if http_status is not None else "сеть недоступна"
                detail = f"Передача в n8n не удалась ({reason}); следующая попытка через {max(1, delay)} с."
                idempotency_key = f"outbox:{order_id}:attempt:{attempt_count}"
            else:
                status = "failed"
                event_type = "workflow.dispatch_failed"
                event_status = "failed"
                available_at = stamp
                delivered_at = None
                if http_status is not None:
                    detail = f"n8n вернул HTTP {http_status}; автоматические попытки завершены."
                else:
                    detail = "Не удалось связаться с n8n после нескольких попыток."
                idempotency_key = f"outbox:{order_id}:failed"

            db.execute(
                text("""
                    UPDATE n8n_dispatch_outbox
                    SET status=:status, available_at=:available_at,
                        lease_token=NULL, lease_expires_at=NULL,
                        last_http_status=:http_status, last_error=:detail,
                        delivered_at=:delivered_at, updated_at=:updated_at
                    WHERE order_id=:order_id AND status='running' AND lease_token=:lease_token
                """),
                {
                    "status": status,
                    "available_at": available_at,
                    "http_status": http_status,
                    "detail": None if accepted else detail,
                    "delivered_at": delivered_at,
                    "updated_at": stamp,
                    "order_id": order_id,
                    "lease_token": lease_token,
                },
            )
            insert_observability_event(
                db,
                correlation_id=order_id,
                source="n8n",
                event_type=event_type,
                status=event_status,
                detail=detail,
                created_at=stamp,
                idempotency_key=idempotency_key,
            )
        return status

    def set_order_status(self, order_id: str, status: str) -> None:
        with self.engine.begin() as db:
            row = db.execute(text("SELECT status FROM orders WHERE id=:id"), {"id": order_id}).first()
            if row is None:
                raise KeyError(f"Order {order_id!r} does not exist.")
            current = row.status
            if current == status:
                return
            if status not in self.ORDER_TRANSITIONS.get(current, set()):
                raise ValueError(f"Invalid order status transition: {current!r} -> {status!r}.")
            db.execute(
                text("UPDATE orders SET status=:status, updated_at=:updated_at WHERE id=:id"),
                {"status": status, "updated_at": now(), "id": order_id},
            )

    def add_order_status_event(
        self,
        correlation_id: str,
        source: str,
        event_type: str,
        status: str,
        detail: str,
        order_status: str,
        idempotency_key: str | None = None,
    ) -> bool:
        """Record a callback and its order transition in one transaction."""
        with self.engine.begin() as db:
            inserted = insert_observability_event(
                db,
                correlation_id=correlation_id,
                source=source,
                event_type=event_type,
                status=status,
                detail=detail,
                idempotency_key=idempotency_key,
            )
            if not inserted:
                return False

            row = db.execute(
                text("SELECT status FROM orders WHERE id=:id"),
                {"id": correlation_id},
            ).first()
            if row is None:
                raise KeyError(f"Order {correlation_id!r} does not exist.")

            current = row.status
            if current != order_status:
                if order_status not in self.ORDER_TRANSITIONS.get(current, set()):
                    raise ValueError(
                        f"Invalid order status transition: {current!r} -> {order_status!r}."
                    )
                db.execute(
                    text("UPDATE orders SET status=:status, updated_at=:updated_at WHERE id=:id"),
                    {"status": order_status, "updated_at": now(), "id": correlation_id},
                )
        return True
