"""Helpers for isolated tests that need the current migrated SQLite schema."""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config


PROJECT_ROOT = Path(__file__).resolve().parents[1]
_TEMPLATE_DIRECTORY: tempfile.TemporaryDirectory[str] | None = None
_TEMPLATE_DATABASE: Path | None = None


def _cleanup_migrated_template() -> None:
    """Remove the shared test schema after the test process exits."""
    global _TEMPLATE_DIRECTORY, _TEMPLATE_DATABASE

    if _TEMPLATE_DIRECTORY is not None:
        _TEMPLATE_DIRECTORY.cleanup()
        _TEMPLATE_DIRECTORY = None
        _TEMPLATE_DATABASE = None


atexit.register(_cleanup_migrated_template)


def temporary_test_directory(
    prefix: str = "entropy-test-",
) -> tempfile.TemporaryDirectory[str]:
    """Create test scratch space inside the repository's ignored tmp directory."""
    directory = PROJECT_ROOT / "tmp" / "tests"
    directory.mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(prefix=prefix, dir=directory)


def _migrated_template() -> Path:
    global _TEMPLATE_DIRECTORY, _TEMPLATE_DATABASE

    if _TEMPLATE_DATABASE is None:
        _TEMPLATE_DIRECTORY = tempfile.TemporaryDirectory(prefix="entropy-test-schema-")
        _TEMPLATE_DATABASE = Path(_TEMPLATE_DIRECTORY.name) / "entropy-template.db"
        database_url = f"sqlite:///{_TEMPLATE_DATABASE.as_posix()}"
        config = Config(str(PROJECT_ROOT / "alembic.ini"))
        with patch.dict(os.environ, {"ENTROPY_DATABASE_URL": database_url}):
            command.upgrade(config, "head")

    return _TEMPLATE_DATABASE


def copy_migrated_database(directory: str | Path, filename: str) -> Path:
    """Copy a fully migrated empty database into a test's private directory."""
    target = Path(directory) / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_migrated_template(), target)
    return target
