"""Bounded, atomic editing for the two user-owned context files."""

from __future__ import annotations

import hashlib
import errno
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path


PRIVATE_CONTEXT_FILES = {
    "continuity-memory": ("entropy_memory.md", 8_000),
    "career-profile": ("career_profile.md", 12_000),
}
EMPTY_REVISION = hashlib.sha256(b"").hexdigest()
_REVISION_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class PrivateContextError(ValueError):
    """The requested context edit is invalid or unsafe."""


class PrivateContextConflict(PrivateContextError):
    """The source changed since the editor loaded it."""


@dataclass(frozen=True)
class PrivateContextWriteResult:
    source_id: str
    content_revision: str
    byte_length: int


class PrivateContextService:
    """Edit two allowlisted user context files with conflict checks."""

    def __init__(self, root: Path) -> None:
        try:
            self.root = Path(root).resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise PrivateContextError("Папка личного контекста недоступна.") from exc
        if not self.root.is_dir():
            raise PrivateContextError("Путь личного контекста не является папкой.")

    def write(
        self,
        source_id: str,
        content: str,
        expected_revision: str,
    ) -> PrivateContextWriteResult:
        if source_id not in PRIVATE_CONTEXT_FILES:
            raise PrivateContextError("Этот источник нельзя редактировать здесь.")
        if not isinstance(content, str):
            raise PrivateContextError("Текст контекста должен быть строкой.")
        if not isinstance(expected_revision, str) or not _REVISION_PATTERN.fullmatch(
            expected_revision
        ):
            raise PrivateContextError("Версия исходного файла некорректна.")

        filename, max_bytes = PRIVATE_CONTEXT_FILES[source_id]
        try:
            encoded = content.encode("utf-8", errors="strict")
        except UnicodeError as exc:
            raise PrivateContextError("Текст контекста должен быть корректным UTF-8.") from exc
        if b"\x00" in encoded:
            raise PrivateContextError("Текст контекста не может содержать нулевые байты.")
        if len(encoded) > max_bytes:
            raise PrivateContextError(
                f"Текст превышает ограничение {max_bytes} байт."
            )

        path = self.root / filename
        if path.is_symlink():
            raise PrivateContextError("Файлы по символическим ссылкам нельзя редактировать.")
        try:
            if path.exists():
                if not path.is_file():
                    raise PrivateContextError("Путь контекста указывает не на обычный файл.")
                with path.open("rb") as context_file:
                    if os.fstat(context_file.fileno()).st_nlink > 1:
                        raise PrivateContextError(
                            "Файлы личного контекста с несколькими hard links нельзя редактировать."
                        )
                    current = context_file.read()
                current.decode("utf-8-sig", errors="strict")
            else:
                current = b""
        except UnicodeError as exc:
            raise PrivateContextError("Существующий файл контекста содержит некорректный UTF-8.") from exc
        except OSError as exc:
            raise PrivateContextError("Не удалось прочитать существующий файл контекста.") from exc

        if len(current) > max_bytes:
            raise PrivateContextError(
                "Файл слишком большой для безопасного редактирования через сайт."
            )
        if hashlib.sha256(current).hexdigest() != expected_revision:
            raise PrivateContextConflict(
                "Файл изменился после открытия. Скопируй свои правки, перечитай актуальный файл и внеси их заново."
            )

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=self.root,
                prefix=f".{filename}.",
                suffix=".tmp",
                delete=False,
            ) as temp_file:
                temp_path = Path(temp_file.name)
                temp_file.write(encoded)
                temp_file.flush()
                os.fsync(temp_file.fileno())
            if path.is_symlink():
                raise PrivateContextError(
                    "Путь контекста стал символической ссылкой перед сохранением."
                )
            try:
                os.replace(temp_path, path)
            except OSError as error:
                # A Docker single-file bind mount cannot be replaced with rename.
                # Keep the host bind narrow and update that mounted file in place.
                if error.errno != errno.EBUSY:
                    raise
                self._write_mounted_file(path, current, encoded, expected_revision)
                temp_path.unlink(missing_ok=True)
            temp_path = None
        except OSError as exc:
            raise PrivateContextError("Не удалось сохранить файл личного контекста.") from exc
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

        return PrivateContextWriteResult(
            source_id=source_id,
            content_revision=hashlib.sha256(encoded).hexdigest(),
            byte_length=len(encoded),
        )

    @staticmethod
    def _write_mounted_file(
        path: Path,
        original: bytes,
        encoded: bytes,
        expected_revision: str,
    ) -> None:
        """Write a mounted file in place, restoring its snapshot on write errors."""
        if path.is_symlink():
            raise PrivateContextError(
                "Файл контекста стал символической ссылкой перед сохранением."
            )
        try:
            with path.open("r+b") as context_file:
                if os.fstat(context_file.fileno()).st_nlink > 1:
                    raise PrivateContextError(
                        "Примонтированный файл контекста имеет несколько hard links."
                    )
                latest = context_file.read()
                if hashlib.sha256(latest).hexdigest() != expected_revision:
                    raise PrivateContextConflict(
                        "Файл изменился перед сохранением. Перечитай актуальную версию."
                    )
                context_file.seek(0)
                try:
                    context_file.write(encoded)
                    context_file.truncate()
                    context_file.flush()
                    os.fsync(context_file.fileno())
                except OSError as write_error:
                    try:
                        context_file.seek(0)
                        context_file.write(original)
                        context_file.truncate()
                        context_file.flush()
                        os.fsync(context_file.fileno())
                    except OSError as restore_error:
                        raise PrivateContextError(
                            "Не удалось завершить или восстановить файл контекста. "
                            "Проверь его содержимое перед дальнейшим использованием."
                        ) from restore_error
                    raise write_error
        except PrivateContextConflict:
            raise
        except OSError as error:
            raise PrivateContextError(
                "Не удалось безопасно записать примонтированный файл контекста."
            ) from error
