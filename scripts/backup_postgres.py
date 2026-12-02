"""Create a private custom-format backup of the Compose PostgreSQL database."""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PG_DUMP_COMMAND = (
    'exec pg_dump --format=custom --no-owner --no-acl '
    '--username="$POSTGRES_USER" --dbname="$POSTGRES_DB"'
)
_PG_RESTORE_VALIDATION_COMMAND = (
    "exec pg_restore --list --file=/dev/null"
)


class BackupError(RuntimeError):
    """Raised when a consistent backup cannot be produced safely."""


def build_compose_command(
    *,
    env_file: Path,
    compose_files: tuple[Path, ...] = (),
    project_name: str | None = None,
) -> list[str]:
    """Build the Docker Compose command without loading or exposing credentials."""
    return _build_compose_exec_command(
        env_file=env_file,
        compose_files=compose_files,
        project_name=project_name,
        service_command=_PG_DUMP_COMMAND,
    )


def _build_compose_exec_command(
    *,
    env_file: Path,
    compose_files: tuple[Path, ...],
    project_name: str | None,
    service_command: str,
) -> list[str]:
    command = ["docker", "compose", "--env-file", str(env_file)]
    if project_name:
        command.extend(["--project-name", project_name])
    for compose_file in compose_files:
        command.extend(["--file", str(compose_file)])
    command.extend(
        [
            "exec",
            "--interactive",
            "--no-TTY",
            "postgres",
            "sh",
            "-ec",
            service_command,
        ]
    )
    return command


def build_restore_validation_command(
    *,
    env_file: Path,
    compose_files: tuple[Path, ...] = (),
    project_name: str | None = None,
) -> list[str]:
    """Build a read-only archive validation command for PostgreSQL's pg_restore."""
    return _build_compose_exec_command(
        env_file=env_file,
        compose_files=compose_files,
        project_name=project_name,
        service_command=_PG_RESTORE_VALIDATION_COMMAND,
    )


def _resolve_backup_directory(directory: Path) -> Path:
    resolved = directory.expanduser().resolve()
    project_root = PROJECT_ROOT.resolve()
    try:
        resolved.relative_to(project_root)
    except ValueError:
        return resolved
    raise BackupError("Choose a backup directory outside the Entropy repository.")


def create_database_backup(
    *,
    env_file: Path,
    backup_directory: Path,
    compose_files: tuple[Path, ...] = (),
    project_name: str | None = None,
    timeout_seconds: int = 3600,
    runner=None,
) -> Path:
    """Stream a PostgreSQL custom archive to an exclusive temporary file.

    The database is read through its existing Compose service. No database
    credentials are read by this process or included in command arguments.
    A completed archive is published only after its custom-format header checks.
    """
    env_file = env_file.expanduser().resolve()
    if not env_file.is_file():
        raise BackupError("The selected Compose env file does not exist.")
    resolved_compose_files = tuple(path.expanduser().resolve() for path in compose_files)
    if any(not path.is_file() for path in resolved_compose_files):
        raise BackupError("A selected Compose file does not exist.")
    if timeout_seconds < 1:
        raise BackupError("The backup timeout must be at least one second.")

    destination = _resolve_backup_directory(backup_directory)
    destination.mkdir(parents=True, exist_ok=True)
    if not destination.is_dir():
        raise BackupError("The backup destination is not a directory.")

    command = build_compose_command(
        env_file=env_file,
        compose_files=resolved_compose_files,
        project_name=project_name,
    )
    run = runner or subprocess.run
    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=".entropy-postgres-", suffix=".partial", dir=destination
    )
    temporary_path = Path(temporary_name)
    try:
        try:
            with os.fdopen(file_descriptor, "wb") as output:
                result = run(
                    command,
                    cwd=PROJECT_ROOT,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                    timeout=timeout_seconds,
                    check=False,
                )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BackupError(
                "Docker Compose could not finish pg_dump; no backup was published."
            ) from exc
        if result.returncode != 0:
            raise BackupError(
                "pg_dump failed; verify that the selected Compose PostgreSQL service is healthy."
            )

        with temporary_path.open("rb") as archive:
            if archive.read(5) != b"PGDMP":
                raise BackupError(
                    "pg_dump returned an invalid custom archive; no backup was published."
                )

        validation_command = build_restore_validation_command(
            env_file=env_file,
            compose_files=resolved_compose_files,
            project_name=project_name,
        )
        try:
            with temporary_path.open("rb") as archive:
                validation = run(
                    validation_command,
                    cwd=PROJECT_ROOT,
                    stdin=archive,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=timeout_seconds,
                    check=False,
                )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BackupError(
                "pg_restore could not validate the archive; no backup was published."
            ) from exc
        if validation.returncode != 0:
            raise BackupError(
                "pg_restore rejected the archive; no backup was published."
            )

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = destination / f"entropy-postgres-{timestamp}-{uuid4().hex[:8]}.dump"
        if os.name != "nt":
            temporary_path.chmod(0o600)
        try:
            # Hard-link publication is atomic and fails if a name already exists.
            os.link(temporary_path, backup_path)
        except FileExistsError as exc:
            raise BackupError(
                "The generated backup name already exists; no existing file was overwritten."
            ) from exc
        except OSError as exc:
            raise BackupError(
                "The backup destination does not support safe atomic publication."
            ) from exc
        try:
            temporary_path.unlink()
        except OSError:
            # The final name is already safely published; final cleanup retries.
            pass

        return backup_path
    finally:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Create a PostgreSQL custom-format dump from the selected Docker "
            "Compose project. The output must be stored outside the repository."
        )
    )
    parser.add_argument(
        "--env-file",
        required=True,
        type=Path,
        help="the same private or example Compose env file used to start the stack",
    )
    parser.add_argument(
        "--compose-file",
        action="append",
        default=[],
        type=Path,
        help="Compose file override; may be supplied more than once",
    )
    parser.add_argument("--project-name", help="explicit Compose project name")
    parser.add_argument(
        "--backup-directory",
        type=Path,
        default=Path.home() / "EntropyBackups",
        help="destination outside the repository (default: ~/EntropyBackups)",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        default=3600,
        help="maximum time to wait for pg_dump (default: 3600)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        backup_path = create_database_backup(
            env_file=args.env_file,
            backup_directory=args.backup_directory,
            compose_files=tuple(args.compose_file),
            project_name=args.project_name,
            timeout_seconds=args.timeout_seconds,
        )
    except BackupError as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1
    digest = hashlib.sha256()
    with backup_path.open("rb") as archive:
        for block in iter(lambda: archive.read(1024 * 1024), b""):
            digest.update(block)
    print(
        f"Backup created: {backup_path} ({backup_path.stat().st_size} bytes; "
        f"sha256 {digest.hexdigest()})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
