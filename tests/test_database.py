import os
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlalchemy.engine import make_url

from entropy_app.database import create_database_engine
from tests.database_support import temporary_test_directory


class DatabaseEngineTests(unittest.TestCase):
    def test_postgresql_connections_use_a_bounded_timeout(self):
        engine = create_database_engine(
            "postgresql+psycopg://entropy_app:placeholder@127.0.0.1:5432/entropy_dev"
        )
        self.addCleanup(engine.dispose)
        connect_args = {}

        def capture_connect_args(_dialect, _connection_record, _args, kwargs):
            connect_args.update(kwargs)
            raise RuntimeError("Stop before connecting to PostgreSQL")

        event.listen(engine, "do_connect", capture_connect_args)
        with self.assertRaisesRegex(RuntimeError, "Stop before connecting"):
            engine.connect()
        self.assertEqual(connect_args["connect_timeout"], 5)

    def test_migrations_do_not_load_project_env_when_database_url_is_explicit(self):
        with temporary_test_directory("explicit-migration-target-") as temp_dir:
            database_path = Path(temp_dir) / "migration.db"
            database_url = f"sqlite:///{database_path.as_posix()}"
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
                with patch("entropy_app.dotenv.load_env_file") as load_env_file:
                    command.upgrade(config, "head")

            load_env_file.assert_not_called()

    def test_checked_in_environment_example_contains_only_safe_secret_placeholders(self):
        example_path = Path(__file__).resolve().parents[1] / ".env.example"
        values = {
            key: value
            for line in example_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#") and "=" in line
            for key, value in [line.split("=", maxsplit=1)]
        }

        self.assertEqual(
            make_url(values["ENTROPY_DATABASE_URL"]).password,
            "change-me-local-only",
        )
        for key in (
            "OPENAI_API_KEY",
            "TELEGRAM_BOT_TOKEN",
            "ENTROPY_N8N_EVENT_TOKEN",
            "ENTROPY_RAG_WEBHOOK_TOKEN",
        ):
            with self.subTest(key=key):
                self.assertEqual(values[key], "")

    def test_docker_environment_example_keeps_external_credentials_empty_and_db_local(self):
        project_root = Path(__file__).resolve().parents[1]
        example_path = project_root / ".env.docker.example"
        values = {
            key: value
            for line in example_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#") and "=" in line
            for key, value in [line.split("=", maxsplit=1)]
        }

        self.assertEqual(values["ENTROPY_DOCKER_MODE"], "demo")
        self.assertEqual(values["ENTROPY_DOCKER_OPENAI_API_KEY"], "")
        self.assertEqual(values["ENTROPY_DOCKER_RAG_WEBHOOK_TOKEN"], "")
        self.assertEqual(values["ENTROPY_DOCKER_DB_PASSWORD"], "entropy-local-demo-only")
        compose = (project_root / "compose.yaml").read_text(encoding="utf-8")
        self.assertIn(
            "POSTGRES_PASSWORD: ${ENTROPY_DOCKER_DB_PASSWORD:-entropy-local-demo-only}",
            compose,
        )

    def test_task_event_type_migration_preserves_existing_timeline_rows(self):
        with temporary_test_directory("task-event-migration-") as temp_dir:
            database_path = Path(temp_dir) / "migration.db"
            database_url = f"sqlite:///{database_path.as_posix()}"
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
                command.upgrade(config, "0019_career_outcomes")
                engine = create_database_engine(database_url)
                try:
                    with engine.begin() as connection:
                        connection.execute(text(
                            "INSERT INTO conversations (id, title, created_at, updated_at) "
                            "VALUES ('migration-conversation', 'Migration', 'now', 'now')"
                        ))
                        connection.execute(text(
                            "INSERT INTO tasks (id, conversation_id, request, status, created_at, updated_at) "
                            "VALUES ('migration-task', 'migration-conversation', 'Review', 'queued', 'now', 'now')"
                        ))
                        connection.execute(text(
                            "INSERT INTO task_events (task_id, actor, detail, created_at) "
                            "VALUES ('migration-task', 'Entropy', 'Existing event', 'now')"
                        ))
                finally:
                    engine.dispose()

                command.upgrade(config, "head")

            migrated_engine = create_database_engine(database_url)
            try:
                with migrated_engine.connect() as connection:
                    event_row = connection.execute(text(
                        "SELECT actor, detail, event_type FROM task_events WHERE task_id=:task_id"
                    ), {"task_id": "migration-task"}).mappings().one()
            finally:
                migrated_engine.dispose()

            self.assertEqual(event_row["actor"], "Entropy")
            self.assertEqual(event_row["detail"], "Existing event")
            self.assertIsNone(event_row["event_type"])

if __name__ == "__main__":
    unittest.main()
