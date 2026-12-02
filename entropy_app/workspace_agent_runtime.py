"""Shared local model and file-agent construction for host-side adapters."""

from __future__ import annotations

import json
import os
import re
import tempfile
import urllib.error
import urllib.request
from collections.abc import Mapping
from http.client import HTTPException
from pathlib import Path

from entropy_app.http_client import open_loopback_without_redirects
from entropy_app.workspace_agent import WorkspaceAgent
from entropy_app.workspace_agent_composer import (
    DEFAULT_CONTEXT_TOKENS,
    DEFAULT_OUTPUT_TOKENS,
    WorkspaceEditComposer,
    validate_local_model_base_url,
)
from entropy_app.workspace_agent_errors import WorkspaceAgentError
from entropy_app.workspace_agent_audit import WorkspaceAgentAuditLog
from entropy_app.workspace_agent_events import event_reporter_from_environment
from entropy_app.workspace_files import WorkspaceFileService

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = "qwen2.5-coder:7b"
MAX_OLLAMA_TAGS_RESPONSE_BYTES = 1_000_000


def local_model_target(
    environment: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """Return the loopback Ollama URL and selected model tag."""
    values = environment if environment is not None else os.environ
    model = values.get("ENTROPY_WORKSPACE_AGENT_MODEL", DEFAULT_MODEL).strip()
    base_url = values.get(
        "ENTROPY_WORKSPACE_AGENT_OLLAMA_URL", "http://127.0.0.1:11434"
    ).strip()
    return base_url, model or DEFAULT_MODEL


def build_workspace_agent(
    allowed_chat_ids: frozenset[int],
    *,
    workspace_root: Path = ROOT,
    environment: Mapping[str, str] | None = None,
) -> WorkspaceAgent:
    """Build the shared bounded agent without starting a transport."""
    values = environment if environment is not None else os.environ
    base_url, model = local_model_target(values)
    try:
        max_output_tokens = int(
            values.get(
                "ENTROPY_WORKSPACE_AGENT_MAX_OUTPUT_TOKENS",
                str(DEFAULT_OUTPUT_TOKENS),
            ).strip()
        )
    except ValueError as exc:
        raise RuntimeError(
            "Workspace-agent output token limit must be an integer."
        ) from exc
    try:
        context_tokens = int(
            values.get(
                "ENTROPY_WORKSPACE_AGENT_CONTEXT_TOKENS",
                str(DEFAULT_CONTEXT_TOKENS),
            ).strip()
        )
    except ValueError as exc:
        raise RuntimeError(
            "Workspace-agent context token limit must be an integer."
        ) from exc

    try:
        composer = WorkspaceEditComposer(
            model,
            max_output_tokens,
            base_url=base_url,
            context_tokens=context_tokens,
        )
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc

    root = workspace_root.resolve()
    try:
        event_reporter = event_reporter_from_environment(values)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    return WorkspaceAgent(
        WorkspaceFileService(root),
        composer,
        allowed_chat_ids,
        WorkspaceAgentAuditLog(root / "data" / "workspace_agent_audit.jsonl"),
        event_reporter,
    )


def smoke_local_workspace_agent(
    environment: Mapping[str, str] | None = None,
) -> str:
    """Exercise one local-model proposal and apply inside an auto-removed temp root."""
    smoke_chat_id = 1
    original_value = "SMOKE_BEFORE"
    expected_value = "SMOKE_AFTER"

    with tempfile.TemporaryDirectory(prefix="entropy-workspace-agent-smoke-") as folder:
        workspace_root = Path(folder)
        sample_path = workspace_root / "smoke.py"
        sample_path.write_text(
            f'value = "{original_value}"\n',
            encoding="utf-8",
            newline="\n",
        )
        agent = build_workspace_agent(
            frozenset({smoke_chat_id}),
            workspace_root=workspace_root,
            environment=environment,
        )

        prepared = agent.handle_message(
            smoke_chat_id,
            smoke_chat_id,
            "/edit smoke.py\n"
            f"Change the value to the exact string {expected_value}. "
            "Preserve valid Python syntax.",
        )
        proposal_match = re.match(r"^Предложение ([a-f0-9]{12}):", prepared)
        if proposal_match is None:
            raise RuntimeError(
                f"Локальная модель не подготовила smoke-правку: {prepared}"
            )

        proposal_id = proposal_match.group(1)
        diff = agent.handle_message(smoke_chat_id, smoke_chat_id, "/diff")
        if original_value not in diff or expected_value not in diff:
            raise RuntimeError(
                "Локальная модель не предложила ожидаемую замену в тестовом diff. "
                "Временный файл не применён."
            )

        applied = agent.handle_message(
            smoke_chat_id, smoke_chat_id, f"/apply {proposal_id}"
        )
        if not applied.startswith("Правка применена к smoke.py."):
            raise RuntimeError(
                "Не удалось применить проверенную правку к временной smoke-копии."
            )

        result = sample_path.read_text(encoding="utf-8")
        if original_value in result or expected_value not in result:
            raise RuntimeError(
                "Временный файл не содержит ожидаемый результат smoke-проверки."
            )

    return (
        "PASS: локальная модель подготовила diff и применила его к синтетическому "
        "файлу. Файл и аудит находились во временном каталоге, который удалён; "
        "файлы проекта и Telegram не затронуты."
    )


def check_local_ollama_model(
    base_url: str,
    model: str,
    *,
    timeout_seconds: int = 3,
) -> tuple[bool, tuple[str, ...]]:
    """Check the selected Ollama model without contacting Telegram."""
    normalized_url = validate_local_model_base_url(base_url)
    selected_model = model.strip()
    if not selected_model or len(selected_model) > 160:
        raise ValueError("A valid local model name is required.")
    if not 1 <= timeout_seconds <= 30:
        raise ValueError("Ollama check timeout must be between 1 and 30 seconds.")

    request = urllib.request.Request(
        f"{normalized_url}/api/tags",
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with open_loopback_without_redirects(
            request, timeout=timeout_seconds
        ) as response:
            raw = response.read(MAX_OLLAMA_TAGS_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        raise WorkspaceAgentError(
            f"Локальная Ollama вернула HTTP {status}; список моделей не получен."
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError, HTTPException, ValueError) as exc:
        raise WorkspaceAgentError(
            f"Не удалось связаться с локальной Ollama ({type(exc).__name__})."
        ) from None
    if len(raw) > MAX_OLLAMA_TAGS_RESPONSE_BYTES:
        raise WorkspaceAgentError("Список моделей Ollama превышает допустимый размер.")
    try:
        response_body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkspaceAgentError(
            f"Ollama вернула некорректный ответ ({type(exc).__name__})."
        ) from None
    models = response_body.get("models") if isinstance(response_body, dict) else None
    if not isinstance(models, list):
        raise WorkspaceAgentError("В ответе Ollama отсутствует список моделей.")

    names = tuple(
        name
        for model_record in models
        if isinstance(model_record, dict)
        for name in (model_record.get("name"), model_record.get("model"))
        if isinstance(name, str) and name
    )
    return selected_model in names, tuple(dict.fromkeys(names))
