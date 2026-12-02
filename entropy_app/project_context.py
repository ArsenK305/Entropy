"""Build model context from the project's explicitly selected local files."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from entropy_app.private_context import PRIVATE_CONTEXT_FILES


def project_context_sources(
    root: Path,
    workspace: str = "general",
    preferences: dict[str, bool] | None = None,
    private_context_root: Path | None = None,
) -> list[dict]:
    """Return the fixed, reviewable local files used to build model context."""
    if workspace not in {"general", "career"}:
        raise ValueError("Workspace must be 'general' or 'career'.")
    preferences = preferences or {}
    private_context_root = private_context_root or root / "data"

    reference_files = (
        root / "AGENTS.md",
        root / "docs" / "CHARTER.md",
        root / "docs" / "MVP.md",
    )
    specifications = [
        {
            "id": (
                "project-rules" if path.name == "AGENTS.md"
                else "project-charter" if path.name == "CHARTER.md"
                else "mvp-scope"
            ),
            "title": (
                "Правила проекта" if path.name == "AGENTS.md"
                else "Цели Entropy" if path.name == "CHARTER.md"
                else "Границы MVP"
            ),
            "path": path.relative_to(root).as_posix(),
            "purpose": "Общий проектный контекст для рабочих областей Entropy и поиска работы.",
            "limit": 8_000,
            "prompt_heading": f"## Reference: {path.relative_to(root).as_posix()}",
            "path_object": path,
            "workspaces": ["general", "career"],
        }
        for path in reference_files
    ]
    specifications.append(
        {
            "id": "learning-state",
            "title": "Текущее состояние обучения и проекта",
            "path": "LEARNING.md",
            "purpose": (
                "Краткая непрерывность проекта и обучения; дорожная карта целиком "
                "не загружается."
            ),
            "limit": 4_000,
            "prompt_heading": "## Learning state: LEARNING.md",
            "path_object": root / "LEARNING.md",
            "workspaces": ["general", "career"],
            "transform": lambda content: content.split("\n## Дорожная карта", 1)[0],
        }
    )
    specifications.append(
        {
            "id": "continuity-memory",
            "title": "Локальная память Kars",
            "path": "data/entropy_memory.md",
            "purpose": (
                "Устойчивые договорённости и предпочтения; добавляется в обе "
                "рабочие области, если файл не пуст."
            ),
            "limit": 8_000,
            "prompt_heading": "## User memory (private local file)",
            "path_object": private_context_root / "entropy_memory.md",
            "workspaces": ["general", "career"],
            "editable": True,
        }
    )
    specifications.append(
        {
            "id": "career-profile",
            "title": "Карьерный профиль",
            "path": "data/career_profile.md",
            "purpose": (
                "Личный профиль для разбора вакансий; общий диалог может "
                "использовать его только после явного включения."
            ),
            "limit": 12_000,
            "prompt_heading": "## Career profile (private local file)",
            "path_object": private_context_root / "career_profile.md",
            "workspaces": ["general", "career"],
            "default_workspaces": ["career"],
            "sensitive": True,
            "editable": True,
        }
    )

    sources = []
    for spec in specifications:
        path = spec["path_object"]
        missing = False
        oversized = False
        raw_bytes = b""
        try:
            edit_limit = (
                PRIVATE_CONTEXT_FILES[spec["id"]][1]
                if spec.get("editable", False)
                else None
            )
            if edit_limit is None:
                raw_bytes = path.read_bytes()
            else:
                with path.open("rb") as context_file:
                    raw_bytes = context_file.read(edit_limit + 1)
                oversized = len(raw_bytes) > edit_limit
                if oversized:
                    raw_bytes = raw_bytes[:edit_limit]
            raw_content = raw_bytes.decode(
                "utf-8-sig",
                errors="ignore" if oversized else "strict",
            )
            available = True
            content_revision = None if oversized else sha256(raw_bytes).hexdigest()
            modified_at = datetime.fromtimestamp(
                path.stat().st_mtime, timezone.utc
            ).isoformat(timespec="seconds")
        except FileNotFoundError:
            raw_content = ""
            available = False
            missing = path.parent.is_dir()
            content_revision = sha256(b"").hexdigest()
            modified_at = None
        except (OSError, UnicodeError):
            raw_content = ""
            available = False
            content_revision = sha256(b"").hexdigest()
            modified_at = None
        transform = spec.get("transform")
        prepared_content = transform(raw_content) if transform else raw_content
        limit = spec["limit"]
        content = prepared_content[:limit]
        default_workspaces = spec.get("default_workspaces", spec["workspaces"])
        selected = preferences.get(spec["id"], workspace in default_workspaces)
        sources.append(
            {
                "id": spec["id"],
                "title": spec["title"],
                "path": spec["path"],
                "purpose": spec["purpose"],
                "content": content,
                "available": available,
                "selected": selected,
                "included": selected and available and bool(content),
                "sensitive": bool(spec.get("sensitive", False)),
                "truncated": oversized or len(prepared_content) > limit,
                "editable": bool(spec.get("editable", False))
                and (available or missing)
                and not oversized
                and len(prepared_content) <= limit
                and len(raw_bytes) <= PRIVATE_CONTEXT_FILES[spec["id"]][1],
                "content_revision": (
                    content_revision
                    if spec.get("editable", False) and (available or missing)
                    else None
                ),
                "editable_limit_bytes": (
                    PRIVATE_CONTEXT_FILES[spec["id"]][1]
                    if spec.get("editable", False)
                    else None
                ),
                "modified_at": modified_at,
                "included_in": spec["workspaces"],
                "prompt_heading": spec["prompt_heading"],
            }
        )
    return sources


def load_project_context(
    root: Path,
    workspace: str = "general",
    preferences: dict[str, bool] | None = None,
    private_context_root: Path | None = None,
) -> str:
    """Load only available files selected for the requested workspace."""
    return "\n\n---\n\n".join(
        f"{source['prompt_heading']}\n{source['content']}"
        for source in project_context_sources(
            root, workspace, preferences, private_context_root
        )
        if source["included"]
    )
