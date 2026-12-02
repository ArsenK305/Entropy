"""Tests for confined local coding-agent file access."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from entropy_app.workspace_files import (
    WorkspaceFileConflict,
    WorkspaceFileChange,
    WorkspaceFileError,
    WorkspaceFileService,
)


class WorkspaceFileServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        (self.root / "src").mkdir()
        self.service = WorkspaceFileService(self.root)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_reads_and_applies_reviewed_change(self) -> None:
        target = self.root / "src" / "example.py"
        target.write_bytes(b"value = 1\n")

        before = self.service.read_text("src/example.py")
        change = self.service.prepare_change("src/example.py", "value = 2\n")
        after = self.service.apply_change(change)

        self.assertEqual(before.content, "value = 1\n")
        self.assertIn("-value = 1", change.diff)
        self.assertIn("+value = 2", change.diff)
        self.assertEqual(after.content, "value = 2\n")
        self.assertNotEqual(before.sha256, after.sha256)

    def test_can_prepare_and_apply_a_new_text_file_in_an_existing_directory(
        self,
    ) -> None:
        change = self.service.prepare_change(
            "src/new_module.py", "def main():\n    return 1\n"
        )

        self.assertIsNone(change.base_sha256)
        self.assertIn("/dev/null", change.diff)
        self.assertEqual(
            self.service.apply_change(change).content, "def main():\n    return 1\n"
        )

    def test_new_file_path_validation_rejects_existing_or_blocked_paths(self) -> None:
        self.assertEqual(
            self.service.validate_new_file_path("src/new_module.py"),
            "src/new_module.py",
        )
        (self.root / "src" / "existing.py").write_text("value = 1\n", encoding="utf-8")
        with self.assertRaisesRegex(WorkspaceFileError, "already exists"):
            self.service.validate_new_file_path("src/existing.py")
        with self.assertRaises(WorkspaceFileError):
            self.service.validate_new_file_path(".env")

    def test_new_file_proposal_does_not_overwrite_a_file_created_after_preview(
        self,
    ) -> None:
        change = self.service.prepare_change("src/new_module.py", "value = 1\n")
        target = self.root / "src" / "new_module.py"
        target.write_text("created by user\n", encoding="utf-8")

        with self.assertRaises(WorkspaceFileConflict):
            self.service.apply_change(change)
        self.assertEqual(target.read_text(encoding="utf-8"), "created by user\n")

    def test_new_file_creation_is_atomic_if_path_appears_after_last_check(self) -> None:
        change = self.service.prepare_change("src/new_module.py", "value = 1\n")
        target = self.root / "src" / "new_module.py"

        def create_concurrent_file_then_fail(
            temp_path: Path, destination: Path
        ) -> None:
            destination.write_text("created concurrently\n", encoding="utf-8")
            raise FileExistsError

        with patch(
            "entropy_app.workspace_files.os.link",
            side_effect=create_concurrent_file_then_fail,
        ):
            with self.assertRaises(WorkspaceFileConflict):
                self.service.apply_change(change)

        self.assertEqual(target.read_text(encoding="utf-8"), "created concurrently\n")

    def test_file_index_skips_private_and_generated_directories(self) -> None:
        (self.root / "src" / "visible.py").write_text("value = 1\n", encoding="utf-8")
        (self.root / "docs").mkdir()
        (self.root / "docs" / "CHARTER.md").write_text("project", encoding="utf-8")
        for blocked in (
            "data",
            "tmp",
            "docs/social",
            "docs/productivity-retrospective",
            "node_modules",
        ):
            directory = self.root / blocked
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "hidden.py").write_text("private", encoding="utf-8")

        index = self.service.list_text_files()

        self.assertEqual(index.relative_paths, ("docs/CHARTER.md", "src/visible.py"))
        self.assertFalse(index.truncated)

    def test_file_index_reports_when_its_result_is_capped(self) -> None:
        for name in ("a.py", "b.py", "c.py"):
            (self.root / "src" / name).write_text("value = 1\n", encoding="utf-8")

        index = self.service.list_text_files(limit=2)

        self.assertEqual(index.relative_paths, ("src/a.py", "src/b.py"))
        self.assertTrue(index.truncated)

    def test_file_index_limit_is_bounded(self) -> None:
        with self.assertRaises(ValueError):
            self.service.list_text_files(limit=501)

    def test_model_context_bundle_is_bounded_and_keeps_requested_order(self) -> None:
        (self.root / "src" / "first.py").write_text("first = 1\n", encoding="utf-8")
        (self.root / "src" / "second.py").write_text("second = 2\n", encoding="utf-8")

        bundle = self.service.read_text_bundle(["src/second.py", "src/first.py"])

        self.assertEqual(
            [snapshot.relative_path for snapshot in bundle],
            ["src/second.py", "src/first.py"],
        )

    def test_model_context_bundle_rejects_too_many_files_and_duplicate_paths(
        self,
    ) -> None:
        paths = []
        for number in range(9):
            filename = f"src/context_{number}.py"
            (self.root / filename).write_text("value = 1\n", encoding="utf-8")
            paths.append(filename)

        with self.assertRaises(WorkspaceFileError):
            self.service.read_text_bundle(paths)
        with self.assertRaises(WorkspaceFileError):
            self.service.read_text_bundle([paths[0], paths[0]])

    def test_model_context_bundle_rejects_excess_total_bytes(self) -> None:
        (self.root / "src" / "large_one.py").write_text("x" * 40_000, encoding="utf-8")
        (self.root / "src" / "large_two.py").write_text("y" * 40_000, encoding="utf-8")

        with self.assertRaises(WorkspaceFileError):
            self.service.read_text_bundle(["src/large_one.py", "src/large_two.py"])

    def test_refuses_traversal_absolute_and_drive_paths(self) -> None:
        for path in (
            "../outside.py",
            "src/../../outside.py",
            "/outside.py",
            "C:\\outside.py",
            "\\\\server\\share\\file.py",
        ):
            with self.subTest(path=path):
                with self.assertRaises(WorkspaceFileError):
                    self.service.prepare_change(path, "data\n")

    def test_refuses_credentials_private_and_generated_paths(self) -> None:
        blocked_paths = (
            ".env",
            ".env.local",
            ".env.example",
            ".env/profile.md",
            ".git/config",
            ".idea/workspace.xml",
            ".venv/Scripts/python.exe",
            "node_modules/package.json",
            "data/career_profile.md",
            "tmp/demo.txt",
            "docs/social/post.md",
            "docs/productivity-retrospective/README.md",
            "src/service.key",
            "src/credentials.md",
            "src/database.db",
        )
        for path in blocked_paths:
            with self.subTest(path=path):
                with self.assertRaises(WorkspaceFileError):
                    self.service.prepare_change(path, "data\n")

    def test_refuses_text_files_nested_inside_env_directories(self) -> None:
        env_directory = self.root / ".env"
        env_directory.mkdir()
        (env_directory / "profile.md").write_text("private", encoding="utf-8")

        with self.assertRaisesRegex(WorkspaceFileError, "Credential and local data"):
            self.service.read_text(".env/profile.md")

    def test_refuses_non_utf8_binary_and_oversized_files(self) -> None:
        (self.root / "src" / "binary.py").write_bytes(b"\xff\x00")
        (self.root / "src" / "large.py").write_bytes(b"x" * (256_000 + 1))

        with self.assertRaises(WorkspaceFileError):
            self.service.read_text("src/binary.py")
        with self.assertRaises(WorkspaceFileError):
            self.service.read_text("src/large.py")
        with self.assertRaises(WorkspaceFileError):
            self.service.prepare_change("src/new_module.py", "x\x00y")

    def test_rejects_changes_when_the_file_was_modified_after_preview(self) -> None:
        target = self.root / "src" / "example.py"
        target.write_bytes(b"value = 1\n")
        change = self.service.prepare_change("src/example.py", "value = 2\n")
        target.write_bytes(b"value = 3\n")

        with self.assertRaises(WorkspaceFileConflict):
            self.service.apply_change(change)
        self.assertEqual(target.read_bytes(), b"value = 3\n")

    def test_rejects_no_op_and_diff_tampering(self) -> None:
        target = self.root / "src" / "example.py"
        target.write_bytes(b"value = 1\n")
        with self.assertRaises(WorkspaceFileError):
            self.service.prepare_change("src/example.py", "value = 1\n")

        change = self.service.prepare_change("src/example.py", "value = 2\n")
        tampered = WorkspaceFileChange(
            relative_path=change.relative_path,
            base_sha256=change.base_sha256,
            content="value = 3\n",
            diff=change.diff,
        )
        with self.assertRaises(WorkspaceFileError):
            self.service.apply_change(tampered)
        self.assertEqual(target.read_bytes(), b"value = 1\n")

    def test_refuses_symlinks_even_when_the_os_cannot_create_one(self) -> None:
        real_is_symlink = Path.is_symlink

        def mark_selected_path_as_symlink(path: Path) -> bool:
            return path.name == "linked.py" or real_is_symlink(path)

        with patch.object(Path, "is_symlink", mark_selected_path_as_symlink):
            with self.assertRaises(WorkspaceFileError):
                self.service.read_text("src/linked.py")

    def test_refuses_junctions_even_when_the_os_cannot_create_one(self) -> None:
        real_is_junction = getattr(Path, "is_junction", lambda _path: False)

        def mark_selected_path_as_junction(path: Path) -> bool:
            return path.name == "junction.py" or real_is_junction(path)

        with patch.object(
            Path, "is_junction", mark_selected_path_as_junction, create=True
        ):
            with self.assertRaises(WorkspaceFileError):
                self.service.read_text("src/junction.py")

    def test_refuses_hard_links_to_files_outside_the_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as outside_directory:
            outside_file = Path(outside_directory) / "private.py"
            linked_file = self.root / "src" / "linked.py"
            outside_file.write_text("private = True\n", encoding="utf-8")
            try:
                os.link(outside_file, linked_file)
            except OSError as exc:
                self.skipTest(f"hard links are unavailable: {exc}")

            with self.assertRaisesRegex(WorkspaceFileError, "Hard-linked"):
                self.service.read_text("src/linked.py")
            with self.assertRaisesRegex(WorkspaceFileError, "Hard-linked"):
                self.service.prepare_change("src/linked.py", "private = False\n")
            self.assertNotIn("src/linked.py", self.service.list_text_files().relative_paths)

    def test_refuses_windows_alternate_stream_and_device_names(self) -> None:
        for path in ("src/file.py:private", "src/CON.py", "src/LPT1.txt"):
            with self.subTest(path=path):
                with self.assertRaises(WorkspaceFileError):
                    self.service.prepare_change(path, "data\n")

    def test_new_file_requires_existing_parent_directory(self) -> None:
        with self.assertRaises(WorkspaceFileError):
            self.service.prepare_change("missing/new.py", "value = 1\n")


if __name__ == "__main__":
    unittest.main()
