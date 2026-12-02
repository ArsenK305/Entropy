from __future__ import annotations

import subprocess
import tempfile
import os
import shutil
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import backup_postgres
from scripts.verify_postgres_backup import verify_postgres_backup


class PostgreSQLBackupCommandTests(unittest.TestCase):
    def test_compose_commands_keep_credentials_out_of_arguments(self):
        command = backup_postgres.build_compose_command(
            env_file=Path(".env.docker"),
            compose_files=(Path("compose.yaml"), Path("compose.override.yaml")),
            project_name="entropy-demo",
        )

        self.assertEqual(command[:7], [
            "docker",
            "compose",
            "--env-file",
            ".env.docker",
            "--project-name",
            "entropy-demo",
            "--file",
        ])
        self.assertEqual(command[-6:], [
            "--interactive",
            "--no-TTY",
            "postgres",
            "sh",
            "-ec",
            backup_postgres._PG_DUMP_COMMAND,
        ])
        self.assertIn("compose.override.yaml", command)
        self.assertNotIn("entropy-local-demo-only", " ".join(command))
        self.assertIn("$POSTGRES_USER", " ".join(command))

    def test_restore_validation_reads_archive_from_stdin(self):
        command = backup_postgres.build_restore_validation_command(
            env_file=Path(".env.docker"),
            project_name="entropy-demo",
        )

        self.assertEqual(command[-6:], [
            "--interactive",
            "--no-TTY",
            "postgres",
            "sh",
            "-ec",
            backup_postgres._PG_RESTORE_VALIDATION_COMMAND,
        ])
        self.assertIn("pg_restore --list", " ".join(command))


class PostgreSQLBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.env_file = self.root / ".env.docker"
        self.env_file.write_text("safe example\n", encoding="utf-8")
        self.backup_dir = self.root / "EntropyBackups"

    def tearDown(self):
        self.temp_dir.cleanup()

    def make_runner(self, *, dump_returncode=0, validation_returncode=0):
        calls = []

        def runner(command, **kwargs):
            calls.append((command, kwargs))
            if "pg_dump" in " ".join(command):
                kwargs["stdout"].write(b"PGDMP\x01synthetic archive payload")
                return subprocess.CompletedProcess(command, dump_returncode)
            if "pg_restore" in " ".join(command):
                stdin_bytes = kwargs["stdin"].read()
                self.assertTrue(stdin_bytes.startswith(b"PGDMP"))
                return subprocess.CompletedProcess(command, validation_returncode)
            self.fail("Unexpected subprocess command.")

        return runner, calls

    def test_success_publishes_verified_archive_and_removes_partial_file(self):
        runner, calls = self.make_runner()

        with patch.object(
            backup_postgres.tempfile,
            "mkstemp",
            wraps=tempfile.mkstemp,
        ) as create_temporary_file:
            backup_path = backup_postgres.create_database_backup(
                env_file=self.env_file,
                backup_directory=self.backup_dir,
                runner=runner,
            )

        self.assertTrue(backup_path.is_file())
        self.assertEqual(backup_path.read_bytes(), b"PGDMP\x01synthetic archive payload")
        self.assertEqual(
            Path(create_temporary_file.call_args.kwargs["dir"]),
            self.backup_dir.resolve(),
            "Large temporary dumps must stay on the selected backup volume.",
        )
        self.assertEqual(len(calls), 2)
        self.assertTrue(any("pg_dump" in " ".join(command) for command, _ in calls))
        self.assertTrue(any("pg_restore" in " ".join(command) for command, _ in calls))
        self.assertFalse(list(self.backup_dir.glob("*.partial")))
        self.assertFalse(list(self.backup_dir.glob(".entropy-postgres-*.partial")))

    def test_failed_dump_does_not_publish_archive_and_cleans_temporary_file(self):
        runner, _ = self.make_runner(dump_returncode=1)

        with self.assertRaisesRegex(backup_postgres.BackupError, "pg_dump failed"):
            backup_postgres.create_database_backup(
                env_file=self.env_file,
                backup_directory=self.backup_dir,
                runner=runner,
            )

        self.assertEqual(list(self.backup_dir.iterdir()), [])

    def test_invalid_dump_header_is_rejected_before_pg_restore(self):
        runner, calls = self.make_runner()

        def invalid_header_runner(command, **kwargs):
            calls.append((command, kwargs))
            kwargs["stdout"].write(b"not a PostgreSQL archive")
            return subprocess.CompletedProcess(command, 0)

        with self.assertRaisesRegex(backup_postgres.BackupError, "invalid custom archive"):
            backup_postgres.create_database_backup(
                env_file=self.env_file,
                backup_directory=self.backup_dir,
                runner=invalid_header_runner,
            )

        self.assertEqual(len(calls), 1)
        self.assertEqual(list(self.backup_dir.iterdir()), [])

    def test_archive_rejected_by_pg_restore_is_not_published(self):
        runner, _ = self.make_runner(validation_returncode=1)

        with self.assertRaisesRegex(backup_postgres.BackupError, "pg_restore rejected"):
            backup_postgres.create_database_backup(
                env_file=self.env_file,
                backup_directory=self.backup_dir,
                runner=runner,
            )

        self.assertEqual(list(self.backup_dir.iterdir()), [])

    def test_existing_backup_is_not_overwritten_if_generated_name_collides(self):
        self.backup_dir.mkdir()
        existing_backup = self.backup_dir / (
            "entropy-postgres-20260101T000000Z-abcdef01.dump"
        )
        existing_backup.write_bytes(b"keep this existing file")
        runner, _ = self.make_runner()

        class FixedDateTime:
            @staticmethod
            def now(tz):
                return datetime(2026, 1, 1, tzinfo=tz or timezone.utc)

        with (
            patch.object(backup_postgres, "datetime", FixedDateTime),
            patch.object(
                backup_postgres,
                "uuid4",
                return_value=SimpleNamespace(hex="abcdef0123456789"),
            ),
        ):
            with self.assertRaisesRegex(backup_postgres.BackupError, "already exists"):
                backup_postgres.create_database_backup(
                    env_file=self.env_file,
                    backup_directory=self.backup_dir,
                    runner=runner,
                )

        self.assertEqual(existing_backup.read_bytes(), b"keep this existing file")
        self.assertEqual(list(self.backup_dir.iterdir()), [existing_backup])

    def test_destination_inside_repository_is_rejected_before_compose_runs(self):
        repository = self.root / "repo"
        repository.mkdir()
        inside = repository / "backups"
        runner, calls = self.make_runner()

        with patch.object(backup_postgres, "PROJECT_ROOT", repository):
            with self.assertRaisesRegex(backup_postgres.BackupError, "outside the Entropy"):
                backup_postgres.create_database_backup(
                    env_file=self.env_file,
                    backup_directory=inside,
                    runner=runner,
                )

        self.assertEqual(calls, [])
        self.assertFalse(inside.exists())

    def test_nonexistent_environment_file_is_rejected(self):
        runner, calls = self.make_runner()

        with self.assertRaisesRegex(backup_postgres.BackupError, "env file does not exist"):
            backup_postgres.create_database_backup(
                env_file=self.root / "missing.env",
                backup_directory=self.backup_dir,
                runner=runner,
            )

        self.assertEqual(calls, [])


@unittest.skipUnless(
    os.environ.get("ENTROPY_TEST_COMPOSE_BACKUP") == "1",
    "set ENTROPY_TEST_COMPOSE_BACKUP=1 to run the isolated Docker restore check",
)
class PostgreSQLBackupComposeIntegrationTests(unittest.TestCase):
    """Exercise dump and restore only in a temporary tmpfs-backed Compose project."""

    def test_backup_restores_synthetic_row_into_a_separate_database(self):
        docker = shutil.which("docker")
        if docker is None:
            self.skipTest("Docker CLI is not installed")

        project_name = f"entropy-backup-qa-{backup_postgres.uuid4().hex[:12]}"
        with tempfile.TemporaryDirectory(prefix="entropy-backup-qa-") as temp_name:
            temp_dir = Path(temp_name)
            env_file = temp_dir / "compose.env"
            compose_file = temp_dir / "compose.yaml"
            backup_dir = temp_dir / "archives"
            env_file.write_text("# isolated integration test\n", encoding="utf-8")
            compose_file.write_text(
                "services:\n"
                "  postgres:\n"
                "    image: postgres:16-alpine@sha256:f377d590e5474681d4d7838635031a2b50647923b7abfa803ce9b5ff35d5c663\n"
                "    environment:\n"
                "      POSTGRES_DB: entropy_backup_test\n"
                "      POSTGRES_USER: entropy_backup_test\n"
                "      POSTGRES_PASSWORD: synthetic-backup-test-only\n"
                "    tmpfs:\n"
                "      - /var/lib/postgresql/data\n",
                encoding="utf-8",
            )
            compose_base = [
                docker,
                "compose",
                "--env-file",
                str(env_file),
                "--project-name",
                project_name,
                "--file",
                str(compose_file),
            ]

            def run_compose(*args, **kwargs):
                return subprocess.run(
                    [*compose_base, *args],
                    capture_output=True,
                    check=False,
                    timeout=120,
                    **kwargs,
                )

            started = False
            try:
                result = run_compose("up", "-d", "postgres")
                started = True
                self.assertEqual(
                    result.returncode,
                    0,
                    result.stderr.decode("utf-8", "replace"),
                )

                ready = False
                for _ in range(60):
                    result = run_compose(
                        "exec",
                        "--no-TTY",
                        "postgres",
                        "pg_isready",
                        "-U",
                        "entropy_backup_test",
                        "-d",
                        "entropy_backup_test",
                    )
                    if result.returncode == 0:
                        ready = True
                        break
                    time.sleep(1)
                self.assertTrue(ready, "The isolated PostgreSQL service did not become ready.")

                result = run_compose(
                    "exec",
                    "--no-TTY",
                    "postgres",
                    "psql",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-U",
                    "entropy_backup_test",
                    "-d",
                    "entropy_backup_test",
                    "-c",
                    "CREATE TABLE backup_probe (id integer PRIMARY KEY, marker text NOT NULL); "
                    "INSERT INTO backup_probe VALUES (1, 'synthetic-row-restored');",
                )
                self.assertEqual(
                    result.returncode,
                    0,
                    result.stderr.decode("utf-8", "replace"),
                )

                archive_path = backup_postgres.create_database_backup(
                    env_file=env_file,
                    compose_files=(compose_file,),
                    project_name=project_name,
                    backup_directory=backup_dir,
                )

                verify_postgres_backup(archive_path)

                result = run_compose(
                    "exec",
                    "--no-TTY",
                    "postgres",
                    "createdb",
                    "-U",
                    "entropy_backup_test",
                    "entropy_restore_test",
                )
                self.assertEqual(
                    result.returncode,
                    0,
                    result.stderr.decode("utf-8", "replace"),
                )

                with archive_path.open("rb") as archive:
                    result = run_compose(
                        "exec",
                        "--interactive",
                        "--no-TTY",
                        "postgres",
                        "pg_restore",
                        "--no-owner",
                        "--no-acl",
                        "--username=entropy_backup_test",
                        "--dbname=entropy_restore_test",
                        stdin=archive,
                    )
                self.assertEqual(
                    result.returncode,
                    0,
                    result.stderr.decode("utf-8", "replace"),
                )

                result = run_compose(
                    "exec",
                    "--no-TTY",
                    "postgres",
                    "psql",
                    "-A",
                    "-t",
                    "-U",
                    "entropy_backup_test",
                    "-d",
                    "entropy_restore_test",
                    "-c",
                    "SELECT marker FROM backup_probe WHERE id = 1",
                )
                self.assertEqual(result.returncode, 0)
                self.assertEqual(
                    result.stdout.decode("utf-8", "replace").strip(),
                    "synthetic-row-restored",
                )
            finally:
                if started:
                    run_compose(
                        "down",
                        "--volumes",
                        "--remove-orphans",
                        "--timeout",
                        "10",
                    )


if __name__ == "__main__":
    unittest.main()
