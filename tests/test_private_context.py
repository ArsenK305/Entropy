import hashlib
import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from entropy_app.private_context import (
    EMPTY_REVISION,
    PrivateContextConflict,
    PrivateContextError,
    PrivateContextService,
)


class PrivateContextServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.path = self.root / "entropy_memory.md"
        self.path.write_text("Old note", encoding="utf-8")
        self.service = PrivateContextService(self.root)

    def test_write_replaces_only_the_named_user_context_file(self) -> None:
        result = self.service.write(
            "continuity-memory",
            "New note\n",
            hashlib.sha256(b"Old note").hexdigest(),
        )

        self.assertEqual(self.path.read_text(encoding="utf-8"), "New note\n")
        self.assertEqual(result.source_id, "continuity-memory")
        self.assertEqual(result.byte_length, len(b"New note\n"))
        self.assertEqual(result.content_revision, hashlib.sha256(b"New note\n").hexdigest())
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_stale_revision_fails_without_overwriting_new_content(self) -> None:
        with self.assertRaises(PrivateContextConflict):
            self.service.write("continuity-memory", "Lost edit", EMPTY_REVISION)

        self.assertEqual(self.path.read_text(encoding="utf-8"), "Old note")

    def test_missing_context_file_can_be_created_with_empty_revision(self) -> None:
        self.path.unlink()

        self.service.write("continuity-memory", "Created note", EMPTY_REVISION)

        self.assertEqual(self.path.read_text(encoding="utf-8"), "Created note")

    def test_docker_file_mount_falls_back_to_conflict_checked_in_place_write(self) -> None:
        with patch(
            "entropy_app.private_context.os.replace",
            side_effect=OSError(errno.EBUSY, "mounted file"),
        ):
            result = self.service.write(
                "continuity-memory",
                "Saved from a file mount",
                hashlib.sha256(b"Old note").hexdigest(),
            )

        self.assertEqual(self.path.read_text(encoding="utf-8"), "Saved from a file mount")
        self.assertEqual(result.byte_length, len(b"Saved from a file mount"))
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_docker_file_mount_fallback_keeps_concurrent_content(self) -> None:
        def replace_after_concurrent_write(*_args: object) -> None:
            self.path.write_text("Concurrent edit", encoding="utf-8")
            raise OSError(errno.EBUSY, "mounted file")

        with patch(
            "entropy_app.private_context.os.replace",
            side_effect=replace_after_concurrent_write,
        ):
            with self.assertRaises(PrivateContextConflict):
                self.service.write(
                    "continuity-memory",
                    "Must not overwrite",
                    hashlib.sha256(b"Old note").hexdigest(),
                )

        self.assertEqual(self.path.read_text(encoding="utf-8"), "Concurrent edit")
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_docker_file_mount_fallback_restores_content_after_partial_write(self) -> None:
        original_open = Path.open
        state = {"failed_once": False}

        class PartialWriteOnce:
            def __init__(self, handle) -> None:
                self.handle = handle

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return self.handle.__exit__(*args)

            def read(self):
                return self.handle.read()

            def seek(self, *args):
                return self.handle.seek(*args)

            def write(self, content):
                if not state["failed_once"]:
                    state["failed_once"] = True
                    self.handle.write(content[:4])
                    raise OSError("synthetic partial write")
                return self.handle.write(content)

            def truncate(self, *args):
                return self.handle.truncate(*args)

            def flush(self):
                return self.handle.flush()

            def fileno(self):
                return self.handle.fileno()

        def open_file(path, mode="r", *args, **kwargs):
            handle = original_open(path, mode, *args, **kwargs)
            if Path(path) == self.path and mode == "r+b":
                return PartialWriteOnce(handle)
            return handle

        with (
            patch("entropy_app.private_context.os.replace", side_effect=OSError(errno.EBUSY, "mounted file")),
            patch("entropy_app.private_context.os.fsync"),
            patch.object(Path, "open", new=open_file),
            self.assertRaises(PrivateContextError),
        ):
            self.service.write(
                "continuity-memory",
                "New content that fails halfway",
                hashlib.sha256(b"Old note").hexdigest(),
            )

        self.assertEqual(self.path.read_text(encoding="utf-8"), "Old note")
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_unknown_sources_and_invalid_content_are_rejected(self) -> None:
        valid_revision = hashlib.sha256(b"Old note").hexdigest()
        with self.assertRaises(PrivateContextError):
            self.service.write("project-rules", "Edited", valid_revision)
        with self.assertRaises(PrivateContextError):
            self.service.write("continuity-memory", "\x00", valid_revision)
        with self.assertRaises(PrivateContextError):
            self.service.write("continuity-memory", "x" * 8_001, valid_revision)
        with self.assertRaises(PrivateContextError):
            self.service.write("continuity-memory", "Edited", "invalid")

    def test_symbolic_link_source_is_refused(self) -> None:
        external_file = self.root / "external.md"
        external_file.write_text("External", encoding="utf-8")
        self.path.unlink()
        try:
            self.path.symlink_to(external_file)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"Symbolic links are unavailable: {error}")

        with self.assertRaises(PrivateContextError):
            self.service.write(
                "continuity-memory",
                "Edited",
                hashlib.sha256(b"External").hexdigest(),
            )
        self.assertEqual(external_file.read_text(encoding="utf-8"), "External")

    def test_hard_link_source_is_refused_without_changing_linked_file(self) -> None:
        external_file = self.root / "outside.md"
        external_file.write_text("Old note", encoding="utf-8")
        self.path.unlink()
        try:
            os.link(external_file, self.path)
        except OSError as error:
            self.skipTest(f"Hard links are unavailable: {type(error).__name__}")

        with self.assertRaisesRegex(PrivateContextError, "hard links"):
            self.service.write(
                "continuity-memory",
                "Edited through hard link",
                hashlib.sha256(b"Old note").hexdigest(),
            )

        self.assertEqual(external_file.read_text(encoding="utf-8"), "Old note")

    def test_mounted_file_fallback_rechecks_link_count_after_open(self) -> None:
        external_file = self.root / "outside.md"
        external_file.write_text("Old note", encoding="utf-8")

        def replace_with_hard_link(_source: Path, destination: Path) -> None:
            destination.unlink()
            os.link(external_file, destination)
            raise OSError(errno.EBUSY, "synthetic mounted file")

        with (
            patch(
                "entropy_app.private_context.os.replace",
                side_effect=replace_with_hard_link,
            ),
            self.assertRaisesRegex(PrivateContextError, "hard links"),
        ):
            self.service.write(
                "continuity-memory",
                "Must not reach the hard-linked file",
                hashlib.sha256(b"Old note").hexdigest(),
            )

        self.assertEqual(external_file.read_text(encoding="utf-8"), "Old note")
        self.assertFalse(list(self.root.glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()
