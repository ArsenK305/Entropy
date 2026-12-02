"""Optional integration checks for the PostgreSQL persistence adapter."""

from __future__ import annotations

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import make_url

from entropy_app.auth import AuthService, verify_password
from entropy_app.career import validate_application_payload
from entropy_app.database import create_database_engine
from entropy_app.store import Store


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class PostgreSQLPersistenceIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        database_url = os.environ.get("ENTROPY_POSTGRES_TEST_URL", "").strip()
        if not database_url:
            raise unittest.SkipTest("ENTROPY_POSTGRES_TEST_URL is not configured.")

        parsed_url = make_url(database_url)
        if parsed_url.get_backend_name() != "postgresql":
            raise RuntimeError("PostgreSQL integration tests require a PostgreSQL URL.")
        if not parsed_url.database or not parsed_url.database.endswith("_test"):
            raise RuntimeError(
                "Set ENTROPY_POSTGRES_TEST_URL to a disposable database whose name ends in '_test'."
            )

        cls.engine = create_database_engine(database_url)
        config = Config(str(PROJECT_ROOT / "alembic.ini"))
        heads = ScriptDirectory.from_config(config).get_heads()
        if len(heads) != 1:
            cls.engine.dispose()
            raise RuntimeError(f"Expected one Alembic head, found {heads!r}.")

        try:
            with cls.engine.connect() as db:
                revision = db.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one_or_none()
        except Exception:
            cls.engine.dispose()
            raise
        if revision != heads[0]:
            cls.engine.dispose()
            raise RuntimeError(
                f"PostgreSQL test database is at {revision!r}; run migrations to {heads[0]!r}."
            )

        cls.store = Store(cls.engine)

    @classmethod
    def tearDownClass(cls) -> None:
        engine = getattr(cls, "engine", None)
        if engine is not None:
            engine.dispose()

    def test_career_tracker_crud_and_summary_on_postgresql(self) -> None:
        application_id = str(uuid4())
        company = f"Entropy PostgreSQL test {uuid4()}"
        created = False
        try:
            values = validate_application_payload(
                {
                    "company": company,
                    "job_title": "Backend engineer",
                    "job_description": "Synthetic PostgreSQL integration record.",
                    "interest_rating": 4,
                }
            )
            application = self.store.create_career_application(application_id, values)
            created = True
            self.assertEqual(application["interest_rating"], 4)

            page = self.store.list_career_applications_page(search=company, limit=10)
            self.assertEqual(
                [item["id"] for item in page["applications"]],
                [application_id],
            )

            activity = self.store.add_career_application_activity(
                application_id,
                "follow_up",
                "Synthetic PostgreSQL integration note.",
            )
            self.assertEqual(activity["event_type"], "manual_follow_up")

            action_id = str(uuid4())
            action = self.store.create_career_application_action_item(
                application_id,
                action_id,
                {"title": "Review posting", "due_date": "2030-01-15"},
            )
            self.assertEqual(action["status"], "planned")
            completed_action = self.store.update_career_application_action_item_status(
                application_id,
                action_id,
                "completed",
            )
            self.assertEqual(completed_action["status"], "completed")

            saved_draft = self.store.save_career_application_message_draft(
                application_id,
                "Synthetic draft for PostgreSQL integration testing.",
            )
            self.assertEqual(
                saved_draft["text"],
                "Synthetic draft for PostgreSQL integration testing.",
            )
            self.assertEqual(
                self.store.get_career_application_message_draft(application_id)["text"],
                saved_draft["text"],
            )
            self.assertGreaterEqual(
                self.store.career_application_summary("2030-01-01")["total_count"],
                1,
            )
        finally:
            if created:
                self.store.delete_career_application(application_id)

    def test_order_outbox_claim_is_single_and_delivery_is_atomic_with_argus(self) -> None:
        order_id = str(uuid4())
        request_id = str(uuid4())
        try:
            created, inserted = self.store.create_order(
                order_id,
                "entropy-box",
                "Synthetic PostgreSQL test order",
                "miniapp_preview",
                request_id=request_id,
                dispatch_requested=True,
            )
            self.assertTrue(inserted)
            self.assertEqual(created["id"], order_id)

            replay, replay_inserted = self.store.create_order(
                str(uuid4()),
                "entropy-box",
                "Synthetic PostgreSQL test order",
                "miniapp_preview",
                request_id=request_id,
                dispatch_requested=True,
            )
            self.assertFalse(replay_inserted)
            self.assertEqual(replay["id"], order_id)

            with ThreadPoolExecutor(max_workers=2) as workers:
                claims = list(workers.map(lambda _index: self.store.claim_n8n_dispatch(), range(2)))
            acquired = [claim for claim in claims if claim is not None]
            self.assertEqual(len(acquired), 1)
            claim = acquired[0]
            self.assertEqual(claim["id"], order_id)

            status = self.store.finish_n8n_dispatch(
                order_id,
                claim["lease_token"],
                accepted=True,
                http_status=202,
                retryable=False,
            )
            self.assertEqual(status, "delivered")

            with self.engine.connect() as db:
                outbox_status = db.execute(
                    text("SELECT status FROM n8n_dispatch_outbox WHERE order_id=:id"),
                    {"id": order_id},
                ).scalar_one()
                event_types = db.execute(
                    text(
                        "SELECT event_type FROM observability_events "
                        "WHERE correlation_id=:id ORDER BY id"
                    ),
                    {"id": order_id},
                ).scalars().all()
            self.assertEqual(outbox_status, "delivered")
            self.assertEqual(
                event_types,
                ["order.created", "workflow.dispatch_queued", "workflow.dispatched"],
            )
        finally:
            with self.engine.begin() as db:
                db.execute(
                    text("DELETE FROM n8n_dispatch_outbox WHERE order_id=:id"),
                    {"id": order_id},
                )
                db.execute(
                    text("DELETE FROM observability_events WHERE correlation_id=:id"),
                    {"id": order_id},
                )
                db.execute(text("DELETE FROM orders WHERE id=:id"), {"id": order_id})

    def test_password_reset_revokes_all_sessions_on_postgresql(self) -> None:
        auth = AuthService(self.engine)
        username = f"it_{uuid4().hex[:20]}"
        initial_password = "Synthetic-Initial-Password-42"
        replacement_password = "Synthetic-Replacement-Password-42"
        user_id: str | None = None
        try:
            created = auth.create_user(username, initial_password, (), is_admin=False)
            user_id = created["id"]
            first_login = auth.login(username, initial_password)
            second_login = auth.login(username, initial_password)
            self.assertIsNotNone(first_login)
            self.assertIsNotNone(second_login)
            first_token = first_login[0]
            second_token = second_login[0]
            self.assertIsNotNone(auth.session(first_token))
            self.assertIsNotNone(auth.session(second_token))

            auth.reset_password(username, replacement_password)

            self.assertIsNone(auth.session(first_token))
            self.assertIsNone(auth.session(second_token))
            self.assertIsNone(auth.login(username, initial_password))
            replacement_login = auth.login(username, replacement_password)
            self.assertIsNotNone(replacement_login)
            self.assertEqual(replacement_login[1]["id"], user_id)
        finally:
            if user_id is not None:
                with self.engine.begin() as db:
                    db.execute(text("DELETE FROM users WHERE id=:id"), {"id": user_id})

    def test_password_change_revokes_all_sessions_on_postgresql(self) -> None:
        auth = AuthService(self.engine)
        username = f"it_{uuid4().hex[:20]}"
        initial_password = "Synthetic-Initial-Password-42"
        replacement_password = "Synthetic-Replacement-Password-42"
        user_id: str | None = None
        try:
            created = auth.create_user(username, initial_password, ["angel_paint"])
            user_id = created["id"]
            first_login = auth.login(username, initial_password)
            second_login = auth.login(username, initial_password)
            self.assertIsNotNone(first_login)
            self.assertIsNotNone(second_login)
            first_token = first_login[0]
            second_token = second_login[0]

            changed = auth.change_password(
                user_id, initial_password, replacement_password
            )

            self.assertTrue(changed)
            self.assertIsNone(auth.session(first_token))
            self.assertIsNone(auth.session(second_token))
            self.assertIsNone(auth.login(username, initial_password))
            replacement_login = auth.login(username, replacement_password)
            self.assertIsNotNone(replacement_login)
            self.assertEqual(replacement_login[1]["id"], user_id)
            self.assertEqual(replacement_login[1]["skills"], ["angel_paint"])
        finally:
            if user_id is not None:
                with self.engine.begin() as db:
                    db.execute(text("DELETE FROM users WHERE id=:id"), {"id": user_id})

    def test_module_grant_change_revokes_all_sessions_on_postgresql(self) -> None:
        auth = AuthService(self.engine)
        username = f"it_{uuid4().hex[:20]}"
        password = "Synthetic-Module-Grant-Password-42"
        user_id: str | None = None
        try:
            created = auth.create_user(username, password, ["angel_paint"])
            user_id = created["id"]
            first_login = auth.login(username, password)
            second_login = auth.login(username, password)
            self.assertIsNotNone(first_login)
            self.assertIsNotNone(second_login)
            first_token = first_login[0]
            second_token = second_login[0]

            auth.update_skills(user_id, [])

            self.assertIsNone(auth.session(first_token))
            self.assertIsNone(auth.session(second_token))
            no_access_login = auth.login(username, password)
            self.assertIsNotNone(no_access_login)
            self.assertEqual(no_access_login[1]["skills"], [])

            auth.update_skills(user_id, ["angel_paint"])

            self.assertIsNone(auth.session(no_access_login[0]))
            restored_login = auth.login(username, password)
            self.assertIsNotNone(restored_login)
            self.assertEqual(restored_login[1]["skills"], ["angel_paint"])
        finally:
            if user_id is not None:
                with self.engine.begin() as db:
                    db.execute(text("DELETE FROM users WHERE id=:id"), {"id": user_id})

    def test_login_started_before_module_revoke_uses_updated_grants_on_postgresql(self) -> None:
        auth = AuthService(self.engine)
        username = f"it_{uuid4().hex[:20]}"
        password = "Synthetic-Module-Grant-Race-Password-42"
        user_id: str | None = None
        password_checked = Event()
        continue_login = Event()

        try:
            created = auth.create_user(username, password, ["angel_paint"])
            user_id = created["id"]

            def pause_after_password_check(candidate: str, encoded: str) -> bool:
                valid = verify_password(candidate, encoded)
                if valid:
                    password_checked.set()
                    if not continue_login.wait(timeout=10):
                        raise TimeoutError("Timed out waiting to continue the integration login.")
                return valid

            with patch(
                "entropy_app.auth.verify_password",
                side_effect=pause_after_password_check,
            ):
                with ThreadPoolExecutor(max_workers=1) as workers:
                    pending_login = workers.submit(auth.login, username, password)
                    try:
                        self.assertTrue(password_checked.wait(timeout=10))
                        auth.update_skills(user_id, [])
                    finally:
                        continue_login.set()
                    login = pending_login.result(timeout=10)

            self.assertIsNotNone(login)
            token, user = login
            self.assertEqual(user["skills"], [])
            persisted_session = auth.session(token)
            self.assertIsNotNone(persisted_session)
            self.assertEqual(persisted_session["skills"], [])
        finally:
            continue_login.set()
            if user_id is not None:
                with self.engine.begin() as db:
                    db.execute(text("DELETE FROM users WHERE id=:id"), {"id": user_id})


if __name__ == "__main__":
    unittest.main()
