"""Persist metadata-only audit events for the host workspace agent."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal


AuditCommand = Literal["task", "edit", "create"]
AuditResult = Literal[
    "prepared",
    "apply_started",
    "applied",
    "discarded",
    "conflicted",
    "failed",
]
_SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")
_PROPOSAL_ID_PATTERN = re.compile(r"^[a-f0-9]{12}$")
_AUDIT_COMMANDS = frozenset({"task", "edit", "create"})
_AUDIT_RESULTS = frozenset(
    {"prepared", "apply_started", "applied", "discarded", "conflicted", "failed"}
)
MAX_AUDIT_HISTORY_BYTES = 1_000_000


@dataclass(frozen=True)
class WorkspaceAgentAuditEntry:
    """Safe proposal metadata returned by the local history view."""

    recorded_at: str
    event: AuditResult
    command: AuditCommand
    proposal_id: str
    relative_path: str


class WorkspaceAgentAuditError(RuntimeError):
    """A local audit record could not be safely persisted."""


class WorkspaceAgentAuditLog:
    """Append compact JSONL records without storing prompts or file contents."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def record(
        self,
        *,
        event: AuditResult,
        command: AuditCommand,
        request_sha256: str,
        proposal_id: str | None = None,
        relative_path: str | None = None,
        diff_sha256: str | None = None,
        file_sha256: str | None = None,
        error_type: str | None = None,
    ) -> None:
        """Store only bounded identifiers, hashes, and an exception class name."""
        if command not in _AUDIT_COMMANDS or event not in _AUDIT_RESULTS:
            raise WorkspaceAgentAuditError("The audit event has an unsupported type.")
        if not _SHA256_PATTERN.fullmatch(request_sha256):
            raise WorkspaceAgentAuditError("The audit request fingerprint is invalid.")
        if proposal_id is not None and not _PROPOSAL_ID_PATTERN.fullmatch(proposal_id):
            raise WorkspaceAgentAuditError("The audit proposal ID is invalid.")
        for digest in (diff_sha256, file_sha256):
            if digest is not None and not _SHA256_PATTERN.fullmatch(digest):
                raise WorkspaceAgentAuditError("The audit file fingerprint is invalid.")
        if relative_path is not None and (
            not isinstance(relative_path, str)
            or not relative_path
            or len(relative_path) > 1_000
            or "\x00" in relative_path
        ):
            raise WorkspaceAgentAuditError("The audit workspace path is invalid.")
        if error_type is not None and (
            not isinstance(error_type, str)
            or not error_type.isidentifier()
            or len(error_type) > 100
        ):
            raise WorkspaceAgentAuditError("The audit error type is invalid.")

        record = {
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": event,
            "command": command,
            "proposal_id": proposal_id,
            "path": relative_path,
            "request_sha256": request_sha256,
            "diff_sha256": diff_sha256,
            "file_sha256": file_sha256,
            "error_type": error_type,
            "checks_run": [],
        }
        serialized = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        self._append(serialized)

    def recent_proposals(self, limit: int = 5) -> tuple[WorkspaceAgentAuditEntry, ...]:
        """Read the latest proposal outcomes without exposing prompts or file text."""
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError("Audit history limit must be between 1 and 10.")
        raw, truncated = self._read_tail()
        try:
            lines = raw.decode("utf-8").splitlines()
        except UnicodeDecodeError as exc:
            raise WorkspaceAgentAuditError(
                f"The local audit history is invalid ({type(exc).__name__})."
            ) from None
        if truncated and lines:
            lines = lines[1:]

        latest: list[WorkspaceAgentAuditEntry] = []
        seen: set[str] = set()
        for line in reversed(lines):
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                # A process can stop during the last append; ignore that partial row.
                continue
            if not isinstance(value, dict):
                continue
            event = value.get("event")
            command = value.get("command")
            proposal_id = value.get("proposal_id")
            relative_path = value.get("path")
            recorded_at = value.get("recorded_at")
            if (
                not isinstance(event, str)
                or event not in _AUDIT_RESULTS
                or not isinstance(command, str)
                or command not in _AUDIT_COMMANDS
                or not isinstance(proposal_id, str)
                or not _PROPOSAL_ID_PATTERN.fullmatch(proposal_id)
                or not isinstance(relative_path, str)
                or not relative_path
                or len(relative_path) > 1_000
                or not isinstance(recorded_at, str)
                or len(recorded_at) > 64
            ):
                continue
            try:
                timestamp = datetime.fromisoformat(recorded_at)
            except ValueError:
                continue
            if timestamp.tzinfo is None:
                continue
            if proposal_id in seen:
                continue
            safe_path = "".join(
                character for character in relative_path
                if character >= " " and character != "\x7f"
            )
            if not safe_path:
                continue
            seen.add(proposal_id)
            latest.append(
                WorkspaceAgentAuditEntry(
                    recorded_at=recorded_at,
                    event=event,
                    command=command,
                    proposal_id=proposal_id,
                    relative_path=safe_path,
                )
            )
            if len(latest) >= limit:
                break
        return tuple(latest)

    def _read_tail(self) -> tuple[bytes, bool]:
        try:
            self._reject_link(self._path.parent)
            self._reject_link(self._path)
            link_info = os.lstat(self._path)
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
            flags |= getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            return b"", False
        except WorkspaceAgentAuditError:
            raise
        except OSError as exc:
            raise WorkspaceAgentAuditError(
                f"The local audit history could not be read ({type(exc).__name__})."
            ) from None

        try:
            opened_info = os.fstat(descriptor)
            if (
                not stat.S_ISREG(opened_info.st_mode)
                or opened_info.st_nlink > 1
                or not os.path.samestat(link_info, opened_info)
            ):
                raise WorkspaceAgentAuditError(
                    "The local audit history must be a regular file without links."
                )
            truncated = opened_info.st_size > MAX_AUDIT_HISTORY_BYTES
            offset = max(0, opened_info.st_size - MAX_AUDIT_HISTORY_BYTES)
            os.lseek(descriptor, offset, os.SEEK_SET)
            chunks = bytearray()
            while len(chunks) <= MAX_AUDIT_HISTORY_BYTES:
                chunk = os.read(
                    descriptor,
                    min(65_536, MAX_AUDIT_HISTORY_BYTES + 1 - len(chunks)),
                )
                if not chunk:
                    break
                chunks.extend(chunk)
            return bytes(chunks), truncated
        except WorkspaceAgentAuditError:
            raise
        except OSError as exc:
            raise WorkspaceAgentAuditError(
                f"The local audit history could not be read ({type(exc).__name__})."
            ) from None
        finally:
            os.close(descriptor)

    @staticmethod
    def _reject_link(path: Path) -> None:
        if path.is_symlink() or (
            hasattr(path, "is_junction") and path.is_junction()
        ):
            raise WorkspaceAgentAuditError(
                "The local audit history cannot be read through a link."
            )

    def _append(self, serialized: bytes) -> None:
        parent = self._path.parent
        try:
            parent.mkdir(parents=True, exist_ok=True)
            if parent.is_symlink() or (
                hasattr(parent, "is_junction") and parent.is_junction()
            ):
                raise WorkspaceAgentAuditError("The audit directory cannot be a link.")
            if self._path.is_symlink() or (
                hasattr(self._path, "is_junction") and self._path.is_junction()
            ):
                raise WorkspaceAgentAuditError("The audit file cannot be a link.")

            with self._lock:
                flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
                flags |= getattr(os, "O_NOFOLLOW", 0)
                descriptor = os.open(self._path, flags, 0o600)
                try:
                    pending = memoryview(serialized)
                    while pending:
                        written = os.write(descriptor, pending)
                        if written <= 0:
                            raise OSError("Audit record was not fully written.")
                        pending = pending[written:]
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
        except WorkspaceAgentAuditError:
            raise
        except OSError as exc:
            raise WorkspaceAgentAuditError(
                f"The local audit record could not be saved ({type(exc).__name__})."
            ) from None


def sha256_text(value: str) -> str:
    """Fingerprint request or diff text without persisting its contents."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
