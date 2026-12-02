"""Confine local coding-agent file access to reviewable project text files."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from difflib import unified_diff
from os import walk
from pathlib import Path, PurePosixPath


MAX_WORKSPACE_FILE_BYTES = 256_000
MAX_WORKSPACE_CONTEXT_BYTES = 64_000
MAX_WORKSPACE_CONTEXT_FILES = 8
MAX_WORKSPACE_INDEX_FILES = 500
MAX_WORKSPACE_INDEX_DIRECTORIES = 10_000
_ALLOWED_SUFFIXES = {
    ".cjs",
    ".css",
    ".html",
    ".ini",
    ".js",
    ".json",
    ".md",
    ".mjs",
    ".ps1",
    ".py",
    ".sh",
    ".sql",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}
_ALLOWED_EXTENSIONLESS_NAMES = {
    "dockerfile",
    "makefile",
    "license",
    "notice",
    ".dockerignore",
    ".gitignore",
}
_BLOCKED_PARTS = {
    ".git",
    ".idea",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "build",
    "dist",
    "data",
    "tmp",
    "social",
    "productivity-retrospective",
    "secrets",
    "credentials",
}
_BLOCKED_SUFFIXES = {
    ".crt",
    ".db",
    ".key",
    ".log",
    ".pem",
    ".p12",
    ".pfx",
    ".sqlite",
    ".sqlite3",
}
_DRIVE_PREFIX = re.compile(r"^[a-zA-Z]:")
_WINDOWS_RESERVED_NAMES = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{number}" for number in range(1, 10)),
    *(f"lpt{number}" for number in range(1, 10)),
}


class WorkspaceFileError(ValueError):
    """A path or file cannot be accessed by the local coding agent."""


class WorkspaceFileConflict(RuntimeError):
    """A file changed after the proposed edit was prepared."""


@dataclass(frozen=True)
class WorkspaceFileSnapshot:
    relative_path: str
    content: str
    sha256: str


@dataclass(frozen=True)
class WorkspaceFileChange:
    relative_path: str
    base_sha256: str | None
    content: str
    diff: str


@dataclass(frozen=True)
class WorkspaceFileIndex:
    relative_paths: tuple[str, ...]
    truncated: bool


class WorkspaceFileService:
    """Read and atomically update small UTF-8 files beneath one project root.

    Callers must treat ``apply_change`` as the write boundary and only invoke it
    after their own approval policy allows the proposed diff.
    """

    def __init__(
        self,
        root: Path,
        max_file_bytes: int = MAX_WORKSPACE_FILE_BYTES,
    ) -> None:
        self.root = root.resolve(strict=True)
        if not self.root.is_dir():
            raise WorkspaceFileError("Workspace root must be a directory.")
        if max_file_bytes <= 0:
            raise ValueError("max_file_bytes must be greater than zero.")
        self.max_file_bytes = max_file_bytes

    def read_text(self, relative_path: str) -> WorkspaceFileSnapshot:
        normalized, path = self._resolve_path(relative_path, allow_missing=False)
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise WorkspaceFileError(
                "Could not read the selected workspace file."
            ) from exc
        content = self._decode_text(raw)
        return WorkspaceFileSnapshot(
            relative_path=normalized,
            content=content,
            sha256=hashlib.sha256(raw).hexdigest(),
        )

    def read_text_bundle(
        self,
        relative_paths: tuple[str, ...] | list[str],
    ) -> tuple[WorkspaceFileSnapshot, ...]:
        """Read a small, explicitly selected context bundle for one model task."""
        if len(relative_paths) > MAX_WORKSPACE_CONTEXT_FILES:
            raise WorkspaceFileError(
                f"A model context may include at most {MAX_WORKSPACE_CONTEXT_FILES} files."
            )
        if len(set(relative_paths)) != len(relative_paths):
            raise WorkspaceFileError("Workspace context paths must be unique.")

        snapshots = []
        total_bytes = 0
        for relative_path in relative_paths:
            snapshot = self.read_text(relative_path)
            total_bytes += len(snapshot.content.encode("utf-8"))
            if total_bytes > MAX_WORKSPACE_CONTEXT_BYTES:
                raise WorkspaceFileError(
                    "Selected workspace context exceeds the configured size limit."
                )
            snapshots.append(snapshot)
        return tuple(snapshots)

    def list_text_files(self, limit: int = 200) -> WorkspaceFileIndex:
        """List a bounded index without entering private or generated directories."""
        if not 1 <= limit <= MAX_WORKSPACE_INDEX_FILES:
            raise ValueError(
                f"limit must be between 1 and {MAX_WORKSPACE_INDEX_FILES}."
            )

        matches: list[str] = []
        truncated = False
        for directory_index, (directory, dirnames, filenames) in enumerate(
            walk(self.root, topdown=True, followlinks=False)
        ):
            if directory_index >= MAX_WORKSPACE_INDEX_DIRECTORIES:
                truncated = True
                break

            current_directory = Path(directory)
            safe_directories = []
            for name in sorted(dirnames, key=str.casefold):
                candidate = current_directory / name
                if name.casefold() in _BLOCKED_PARTS:
                    continue
                if candidate.is_symlink():
                    continue
                if hasattr(candidate, "is_junction") and candidate.is_junction():
                    continue
                safe_directories.append(name)
            dirnames[:] = safe_directories

            for name in sorted(filenames, key=str.casefold):
                candidate = current_directory / name
                relative_path = candidate.relative_to(self.root).as_posix()
                try:
                    self._resolve_path(relative_path, allow_missing=False)
                except WorkspaceFileError:
                    continue
                matches.append(relative_path)
                if len(matches) > limit:
                    truncated = True
                    break
            if truncated:
                break

        return WorkspaceFileIndex(
            relative_paths=tuple(sorted(matches[:limit], key=str.casefold)),
            truncated=truncated,
        )

    def prepare_change(
        self,
        relative_path: str,
        content: str,
    ) -> WorkspaceFileChange:
        normalized, path = self._resolve_path(relative_path, allow_missing=True)
        proposed_bytes = self._encode_text(content)
        existing_bytes: bytes | None = None
        if path.exists():
            if not path.is_file():
                raise WorkspaceFileError("Only regular files can be changed.")
            try:
                existing_bytes = path.read_bytes()
            except OSError as exc:
                raise WorkspaceFileError(
                    "Could not read the selected workspace file."
                ) from exc
            self._decode_text(existing_bytes)
            if existing_bytes == proposed_bytes:
                raise WorkspaceFileError(
                    "The proposed change does not modify the file."
                )

        base_sha256 = (
            hashlib.sha256(existing_bytes).hexdigest()
            if existing_bytes is not None
            else None
        )
        original = existing_bytes.decode("utf-8") if existing_bytes is not None else ""
        diff = "".join(
            unified_diff(
                original.splitlines(keepends=True),
                content.splitlines(keepends=True),
                fromfile=f"a/{normalized}"
                if existing_bytes is not None
                else "/dev/null",
                tofile=f"b/{normalized}",
            )
        )
        return WorkspaceFileChange(
            relative_path=normalized,
            base_sha256=base_sha256,
            content=content,
            diff=diff,
        )

    def validate_new_file_path(self, relative_path: str) -> str:
        """Validate a path for a proposed new file without creating it."""
        normalized, path = self._resolve_path(relative_path, allow_missing=True)
        if path.exists():
            raise WorkspaceFileError(
                "The selected file already exists; use /edit to change it."
            )
        return normalized

    def apply_change(self, change: WorkspaceFileChange) -> WorkspaceFileSnapshot:
        """Apply a previously reviewed change if its source snapshot is current."""
        normalized, path = self._resolve_path(change.relative_path, allow_missing=True)
        if normalized != change.relative_path:
            raise WorkspaceFileError("Change path is not normalized.")
        current_proposal = self.prepare_change(change.relative_path, change.content)
        if current_proposal.base_sha256 != change.base_sha256:
            raise WorkspaceFileConflict(
                "The file changed after the proposal was prepared; prepare a fresh diff."
            )
        if current_proposal.diff != change.diff:
            raise WorkspaceFileError(
                "Reviewed diff does not match the proposed file content."
            )
        new_bytes = self._encode_text(change.content)
        current_bytes: bytes | None = None
        if path.exists():
            if not path.is_file():
                raise WorkspaceFileError("Only regular files can be changed.")
            try:
                current_bytes = path.read_bytes()
            except OSError as exc:
                raise WorkspaceFileError(
                    "Could not read the selected workspace file."
                ) from exc
            self._decode_text(current_bytes)

        current_hash = (
            hashlib.sha256(current_bytes).hexdigest()
            if current_bytes is not None
            else None
        )
        if current_hash != change.base_sha256:
            raise WorkspaceFileConflict(
                "The file changed after the proposal was prepared; prepare a fresh diff."
            )

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=".entropy-agent-",
                suffix=".tmp",
                dir=path.parent,
                delete=False,
            ) as temporary_file:
                temporary_file.write(new_bytes)
                temp_path = Path(temporary_file.name)

            if current_bytes is not None:
                os.chmod(temp_path, path.stat().st_mode)

            # Re-check the snapshot immediately before the atomic replacement.
            normalized, checked_path = self._resolve_path(
                change.relative_path,
                allow_missing=True,
            )
            if normalized != change.relative_path or checked_path != path:
                raise WorkspaceFileError(
                    "Workspace path changed while applying the proposal."
                )
            latest_bytes = path.read_bytes() if path.exists() else None
            latest_hash = (
                hashlib.sha256(latest_bytes).hexdigest()
                if latest_bytes is not None
                else None
            )
            if latest_hash != change.base_sha256:
                raise WorkspaceFileConflict(
                    "The file changed while applying the proposal; prepare a fresh diff."
                )

            if current_bytes is None:
                # A hard link publishes the complete file atomically and fails
                # if another process created this path after the last check.
                os.link(temp_path, path)
                try:
                    temp_path.unlink()
                except OSError:
                    pass
                temp_path = None
            else:
                os.replace(temp_path, path)
                temp_path = None
        except FileExistsError:
            raise WorkspaceFileConflict(
                "The new workspace file was created after the proposal was prepared."
            ) from None
        except OSError as exc:
            raise WorkspaceFileError(
                "Could not apply the reviewed workspace change."
            ) from exc
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

        return self.read_text(change.relative_path)

    def _resolve_path(
        self,
        relative_path: str,
        *,
        allow_missing: bool,
    ) -> tuple[str, Path]:
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise WorkspaceFileError("A relative workspace path is required.")
        candidate_text = relative_path.replace("\\", "/")
        raw_parts = candidate_text.split("/")
        if (
            candidate_text.startswith("/")
            or _DRIVE_PREFIX.match(candidate_text)
            or any(part in {"", ".", ".."} for part in raw_parts)
            or any(any(char in part for char in '<>:"|?*') for part in raw_parts)
            or "\x00" in candidate_text
        ):
            raise WorkspaceFileError(
                "Workspace paths must be normalized relative paths."
            )

        pure_path = PurePosixPath(candidate_text)
        if pure_path.is_absolute() or not pure_path.parts:
            raise WorkspaceFileError(
                "Workspace paths must be relative to the project root."
            )
        parts = pure_path.parts
        if any(part.casefold() in _BLOCKED_PARTS for part in parts):
            raise WorkspaceFileError(
                "This generated, private, or credential path is unavailable to the agent."
            )

        filename = parts[-1]
        lowered_filename = filename.casefold()
        if (
            any(part.casefold().startswith(".env") for part in parts)
            or lowered_filename.endswith(tuple(_BLOCKED_SUFFIXES))
            or "secret" in lowered_filename
            or "credential" in lowered_filename
        ):
            raise WorkspaceFileError(
                "Credential and local data files are unavailable to the agent."
            )
        if any(
            PurePosixPath(part).stem.casefold() in _WINDOWS_RESERVED_NAMES
            for part in parts
        ):
            raise WorkspaceFileError(
                "Workspace path contains a reserved Windows device name."
            )
        if (
            Path(filename).suffix.casefold() not in _ALLOWED_SUFFIXES
            and lowered_filename not in _ALLOWED_EXTENSIONLESS_NAMES
        ):
            raise WorkspaceFileError(
                "Only supported project text files are available to the agent."
            )
        if any(part.rstrip(" .") != part for part in parts):
            raise WorkspaceFileError(
                "Workspace path contains a platform-ambiguous name."
            )

        normalized = "/".join(parts)
        path = self.root.joinpath(*parts)
        current = self.root
        for part in parts:
            current = current / part
            if current.is_symlink():
                raise WorkspaceFileError(
                    "Workspace symlinks are unavailable to the agent."
                )
            if hasattr(current, "is_junction") and current.is_junction():
                raise WorkspaceFileError(
                    "Workspace junctions are unavailable to the agent."
                )

        resolved = path.resolve(strict=False)
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceFileError(
                "Workspace path escapes the configured project root."
            ) from exc
        if not allow_missing and not path.is_file():
            raise WorkspaceFileError("The selected workspace file does not exist.")
        if allow_missing and not path.exists() and not path.parent.is_dir():
            raise WorkspaceFileError(
                "New files can only be created in an existing directory."
            )
        if path.exists():
            file_stat = path.stat()
            if path.is_file() and file_stat.st_nlink > 1:
                raise WorkspaceFileError(
                    "Hard-linked workspace files are unavailable to the agent."
                )
            if file_stat.st_size > self.max_file_bytes:
                raise WorkspaceFileError(
                    "Workspace file exceeds the configured size limit."
                )
        return normalized, path

    def _decode_text(self, raw: bytes) -> str:
        if len(raw) > self.max_file_bytes:
            raise WorkspaceFileError(
                "Workspace file exceeds the configured size limit."
            )
        if b"\x00" in raw:
            raise WorkspaceFileError("Binary files are unavailable to the agent.")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WorkspaceFileError(
                "Only UTF-8 text files are available to the agent."
            ) from exc

    def _encode_text(self, content: str) -> bytes:
        if not isinstance(content, str):
            raise WorkspaceFileError("Workspace changes must contain text.")
        if "\x00" in content:
            raise WorkspaceFileError("Binary content is unavailable to the agent.")
        try:
            encoded = content.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise WorkspaceFileError(
                "Workspace changes must be valid UTF-8 text."
            ) from exc
        if len(encoded) > self.max_file_bytes:
            raise WorkspaceFileError(
                "Workspace change exceeds the configured size limit."
            )
        return encoded
