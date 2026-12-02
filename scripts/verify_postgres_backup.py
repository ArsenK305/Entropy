"""Verify a PostgreSQL archive by restoring it into a disposable local container."""

from __future__ import annotations

import argparse
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4


POSTGRES_IMAGE = (
    "postgres:16-alpine@sha256:"
    "f377d590e5474681d4d7838635031a2b50647923b7abfa803ce9b5ff35d5c663"
)
VERIFY_USER = "entropy_restore_check"
VERIFY_DATABASE = "entropy_restore_check"
READINESS_INTERVAL_SECONDS = 1
DEFAULT_TIMEOUT_SECONDS = 3600


class RestoreVerificationError(RuntimeError):
    """Raised when an isolated restore check cannot be completed."""


def verify_postgres_backup(
    archive_path: Path,
    *,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    docker_executable: str | None = None,
    runner=None,
) -> None:
    """Restore an archive into a network-isolated, tmpfs-backed container.

    The container has no published ports or host mounts. Its database files and
    temporary archive copy live only for the lifetime of the container.
    """
    if timeout_seconds < 1:
        raise RestoreVerificationError("The verification timeout must be positive.")

    try:
        archive = archive_path.expanduser().resolve(strict=True)
        if not archive.is_file():
            raise RestoreVerificationError("The selected archive is not a regular file.")
        with archive.open("rb") as source:
            if source.read(5) != b"PGDMP":
                raise RestoreVerificationError(
                    "The selected file is not a PostgreSQL custom-format archive."
                )
    except OSError as exc:
        raise RestoreVerificationError("The selected archive cannot be read.") from exc

    docker = docker_executable or shutil.which("docker")
    if not docker:
        raise RestoreVerificationError("Docker CLI is not installed or not on PATH.")

    container_name = f"entropy-restore-check-{uuid4().hex[:16]}"
    container_archive = "/tmp/entropy-postgres-backup.dump"
    password = secrets.token_urlsafe(32)
    run = runner or subprocess.run
    deadline = time.monotonic() + timeout_seconds
    container_created = False

    def execute(
        arguments: list[str],
        *,
        action: str,
        timeout: int | None = None,
    ) -> subprocess.CompletedProcess:
        remaining = max(1, int(deadline - time.monotonic()))
        command = [docker, *arguments]
        try:
            result = run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=min(timeout or remaining, remaining),
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RestoreVerificationError(
                "Docker could not complete the isolated restore check."
            ) from exc
        if result.returncode != 0:
            raise RestoreVerificationError(
                f"{action} failed; verify Docker is running and the pinned image is available."
            )
        return result

    failure: BaseException | None = None
    try:
        # Attempt cleanup even if Docker partially creates the named container
        # before returning an error or timing out.
        container_created = True
        execute(
            [
                "create",
                "--name",
                container_name,
                "--network",
                "none",
                "--tmpfs",
                "/var/lib/postgresql/data:rw",
                "--env",
                f"POSTGRES_USER={VERIFY_USER}",
                "--env",
                f"POSTGRES_DB={VERIFY_DATABASE}",
                "--env",
                f"POSTGRES_PASSWORD={password}",
                POSTGRES_IMAGE,
            ],
            action="Could not create the temporary PostgreSQL container",
            timeout=120,
        )
        execute(
            ["start", container_name],
            action="Could not start the temporary PostgreSQL container",
            timeout=120,
        )

        while True:
            if time.monotonic() >= deadline:
                raise RestoreVerificationError(
                    "The temporary PostgreSQL server did not become ready before timeout."
                )
            try:
                ready = run(
                    [
                        docker,
                        "exec",
                        container_name,
                        "pg_isready",
                        "--quiet",
                        "--username",
                        VERIFY_USER,
                        "--dbname",
                        VERIFY_DATABASE,
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=min(10, max(1, int(deadline - time.monotonic()))),
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RestoreVerificationError(
                    "Docker could not check the temporary PostgreSQL server."
                ) from exc
            if ready.returncode == 0:
                break
            time.sleep(min(READINESS_INTERVAL_SECONDS, max(0, deadline - time.monotonic())))

        execute(
            ["cp", str(archive), f"{container_name}:{container_archive}"],
            action="Could not copy the archive into the temporary container",
        )
        execute(
            [
                "exec",
                "--user",
                "postgres",
                container_name,
                "pg_restore",
                "--no-owner",
                "--no-acl",
                "--exit-on-error",
                "--username",
                VERIFY_USER,
                "--dbname",
                VERIFY_DATABASE,
                container_archive,
            ],
            action="PostgreSQL could not restore this archive",
        )
    except BaseException as exc:
        failure = exc
        raise
    finally:
        if container_created:
            try:
                cleanup = run(
                    [docker, "rm", "--force", "--volumes", container_name],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=120,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                if failure is not None:
                    failure.add_note(
                        "Docker cleanup could not be confirmed; inspect for a "
                        f"temporary container named {container_name}."
                    )
                else:
                    raise RestoreVerificationError(
                        "The restore passed, but Docker could not remove the temporary container. "
                        f"Inspect container {container_name}."
                    ) from exc
            else:
                if cleanup.returncode != 0:
                    if failure is not None:
                        failure.add_note(
                            "Docker cleanup could not be confirmed; inspect for a "
                            f"temporary container named {container_name}."
                        )
                    else:
                        raise RestoreVerificationError(
                            "The restore passed, but Docker could not remove the temporary container. "
                            f"Inspect container {container_name}."
                        )


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Verify a PostgreSQL custom-format backup by restoring it into a "
            "temporary container with no network or host mounts."
        )
    )
    parser.add_argument("archive", type=Path, help="path to the .dump archive")
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="maximum duration for readiness and restore (default: 3600)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        verify_postgres_backup(args.archive, timeout_seconds=args.timeout_seconds)
    except RestoreVerificationError as exc:
        print(f"Restore verification failed: {exc}", file=sys.stderr)
        return 1
    print(
        "PASS: PostgreSQL archive restored successfully in a temporary "
        "network-isolated container; the container was removed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
