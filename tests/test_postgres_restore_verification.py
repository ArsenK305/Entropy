from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.verify_postgres_backup import (
    POSTGRES_IMAGE,
    RestoreVerificationError,
    verify_postgres_backup,
)


class PostgreSQLRestoreVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="entropy-restore-check-")
        self.archive = Path(self.temp_dir.name) / "synthetic.dump"
        self.archive.write_bytes(b"PGDMP\x01synthetic archive")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_restores_only_inside_networkless_tmpfs_container_and_removes_it(self):
        calls: list[list[str]] = []

        def runner(command, **_kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0)

        verify_postgres_backup(
            self.archive,
            docker_executable="docker",
            runner=runner,
        )

        create = calls[0]
        self.assertEqual(create[1], "create")
        self.assertIn("none", create)
        self.assertIn("/var/lib/postgresql/data:rw", create)
        self.assertIn(POSTGRES_IMAGE, create)
        self.assertNotIn("--publish", create)
        self.assertNotIn("--volume", create)
        self.assertIn("POSTGRES_PASSWORD=", " ".join(create))
        self.assertNotIn("--network", calls[-1])
        self.assertEqual(calls[-1][1:3], ["rm", "--force"])
        restore = next(command for command in calls if "pg_restore" in command)
        self.assertIn("--exit-on-error", restore)
        self.assertEqual(restore[2:4], ["--user", "postgres"])
        self.assertIn("--username", restore)
        self.assertIn("entropy_restore_check", restore)
        self.assertEqual(calls[1][1], "start")
        self.assertTrue(any(command[1:2] == ["cp"] for command in calls))

    def test_failed_restore_always_removes_temporary_container(self):
        calls: list[list[str]] = []

        def runner(command, **_kwargs):
            calls.append(command)
            if "pg_restore" in command:
                return subprocess.CompletedProcess(command, 1)
            return subprocess.CompletedProcess(command, 0)

        with self.assertRaisesRegex(RestoreVerificationError, "could not restore this archive"):
            verify_postgres_backup(
                self.archive,
                docker_executable="docker",
                runner=runner,
            )

        self.assertEqual(calls[-1][1:3], ["rm", "--force"])

    def test_restore_timeout_always_removes_temporary_container(self):
        calls: list[list[str]] = []

        def runner(command, **_kwargs):
            calls.append(command)
            if "pg_restore" in command:
                raise subprocess.TimeoutExpired(command, 1)
            return subprocess.CompletedProcess(command, 0)

        with self.assertRaisesRegex(RestoreVerificationError, "could not complete"):
            verify_postgres_backup(
                self.archive,
                docker_executable="docker",
                runner=runner,
            )

        self.assertEqual(calls[-1][1:3], ["rm", "--force"])

    def test_cleanup_failure_does_not_report_a_successful_restore(self):
        calls: list[list[str]] = []

        def runner(command, **_kwargs):
            calls.append(command)
            status = 1 if command[1:3] == ["rm", "--force"] else 0
            return subprocess.CompletedProcess(command, status)

        with self.assertRaisesRegex(RestoreVerificationError, "could not remove the temporary container"):
            verify_postgres_backup(
                self.archive,
                docker_executable="docker",
                runner=runner,
            )

        self.assertEqual(calls[-1][1:3], ["rm", "--force"])

    def test_invalid_archive_is_rejected_before_docker_is_called(self):
        self.archive.write_bytes(b"not a PostgreSQL archive")
        runner = Mock()

        with self.assertRaisesRegex(RestoreVerificationError, "custom-format"):
            verify_postgres_backup(
                self.archive,
                docker_executable="docker",
                runner=runner,
            )

        runner.assert_not_called()

    def test_restore_timeout_must_be_positive(self):
        with self.assertRaisesRegex(RestoreVerificationError, "timeout must be positive"):
            verify_postgres_backup(
                self.archive,
                timeout_seconds=0,
                docker_executable="docker",
                runner=Mock(),
            )

    def test_missing_docker_cli_is_reported_before_container_creation(self):
        with (
            patch("scripts.verify_postgres_backup.shutil.which", return_value=None),
            self.assertRaisesRegex(RestoreVerificationError, "Docker CLI is not installed"),
        ):
            verify_postgres_backup(self.archive, runner=Mock())


if __name__ == "__main__":
    unittest.main()
