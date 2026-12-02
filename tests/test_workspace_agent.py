"""Tests for the isolated, reviewable Telegram workspace agent."""

from __future__ import annotations

import io
import json
import os
import contextlib
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

from entropy_app.workspace_agent import (
    MAX_AGENT_EDIT_FILE_BYTES,
    DEFAULT_CONTEXT_TOKENS,
    WorkspaceAgent,
    WorkspaceAgentError,
    WorkspaceEditComposer,
    _apply_exact_text_edits,
    _contains_sensitive_material,
    _extract_output_text,
    parse_allowed_chat_ids,
)
from entropy_app.workspace_agent_audit import (
    WorkspaceAgentAuditError,
    WorkspaceAgentAuditLog,
    sha256_text,
)
from entropy_app.workspace_agent_telegram import (
    MAX_UPDATE_OFFSET_AGE_SECONDS,
    WorkspaceAgentTelegramPoller,
    _configuration_check_summary,
    build_from_environment,
    check_local_ollama_model,
    main as workspace_agent_main,
)
from entropy_app.workspace_files import WorkspaceFileService


class FakeComposer:
    def __init__(self, content: str = "value = 2\n") -> None:
        self.content = content
        self.calls: list[tuple[str, str]] = []
        self.selected_path: str | None = None
        self.selection_calls: list[tuple[str, tuple[str, ...]]] = []
        self.create_calls: list[tuple[str, str]] = []

    def select_target(
        self,
        request_text: str,
        relative_paths: tuple[str, ...],
    ) -> tuple[str | None, str]:
        self.selection_calls.append((request_text, relative_paths))
        if self.selected_path is not None:
            return self.selected_path, "Selected from the provided path list."
        if relative_paths:
            return relative_paths[0], "Selected the only relevant test file."
        return None, "No available path."

    def propose(self, request_text: str, snapshot: object) -> tuple[str, str]:
        self.calls.append((request_text, snapshot.relative_path))
        return "Updated the selected value.", self.content

    def propose_new_file(
        self, request_text: str, relative_path: str
    ) -> tuple[str, str]:
        self.create_calls.append((request_text, relative_path))
        return "Created a small module.", "def answer():\n    return 42\n"


class WorkspaceAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        (self.root / "src").mkdir()
        (self.root / "src" / "example.py").write_text("value = 1\n", encoding="utf-8")
        self.files = WorkspaceFileService(self.root)
        self.composer = FakeComposer()
        self.agent = WorkspaceAgent(self.files, self.composer, frozenset({12345}))

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_status_reports_agent_response_without_a_pending_edit(self) -> None:
        status = self.agent.handle_message(12345, 12345, "/status")

        self.assertIn("Локальный агент отвечает", status)
        self.assertIn("Ожидающей правки нет", status)
        self.assertEqual(self.composer.calls, [])

    def test_help_discloses_local_file_operations_and_local_model_boundary(
        self,
    ) -> None:
        help_text = self.agent.handle_message(12345, 12345, "/help")

        self.assertIn("локально на ПК", help_text)
        self.assertIn("модель Ollama", help_text)
        self.assertIn("локально на ПК", help_text)
        self.assertIn("/create", help_text)

    def test_status_reports_pending_diff_without_changing_the_file(self) -> None:
        prepared = self.agent.handle_message(
            12345, 12345, "/edit src/example.py\nChange the value to 2"
        )
        proposal_id = prepared.split()[1].rstrip(":")

        status = self.agent.handle_message(12345, 12345, "/status")

        self.assertIn("src/example.py", status)
        self.assertIn(proposal_id, status)
        self.assertIn("Файл пока не изменён", status)
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

    def test_edit_proposal_does_not_write_until_matching_apply(self) -> None:
        prepared = self.agent.handle_message(
            12345, 12345, "/edit src/example.py\nChange the value to 2"
        )
        self.assertIn("Предложение", prepared)
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

        proposal_id = prepared.split()[1].rstrip(":")
        diff = self.agent.handle_message(12345, 12345, "/diff")
        self.assertIn("-value = 1", diff)
        self.assertIn("+value = 2", diff)
        self.assertIn(
            "не совпадает",
            self.agent.handle_message(12345, 12345, "/apply deadbeefdead"),
        )
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

        result = self.agent.handle_message(12345, 12345, f"/apply {proposal_id}")
        self.assertIn("Правка применена", result)
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 2\n",
        )
        self.assertIn(
            "Ожидающей правки нет", self.agent.handle_message(12345, 12345, "/diff")
        )

    def test_audit_log_tracks_proposal_and_apply_without_prompt_or_diff_content(self) -> None:
        audit_path = self.root / "data" / "workspace_agent_audit.jsonl"
        agent = WorkspaceAgent(
            self.files,
            self.composer,
            frozenset({12345}),
            WorkspaceAgentAuditLog(audit_path),
        )
        task = "Change the example value to 2."
        prepared = agent.handle_message(
            12345, 12345, f"/edit src/example.py\n{task}"
        )
        proposal_id = prepared.split()[1].rstrip(":")
        diff = agent.handle_message(12345, 12345, "/diff")
        agent.handle_message(12345, 12345, f"/apply {proposal_id}")

        records = [
            json.loads(line)
            for line in audit_path.read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(
            [record["event"] for record in records],
            ["prepared", "apply_started", "applied"],
        )
        self.assertEqual(records[0]["command"], "edit")
        self.assertEqual(records[0]["path"], "src/example.py")
        self.assertEqual(records[0]["proposal_id"], proposal_id)
        self.assertEqual(records[0]["request_sha256"], sha256_text(task))
        self.assertEqual(records[0]["diff_sha256"], sha256_text(diff.split("\n\n", 1)[1]))
        self.assertEqual(records[-1]["file_sha256"], sha256_text("value = 2\n"))
        self.assertEqual(records[-1]["checks_run"], [])
        audit_text = audit_path.read_text(encoding="utf-8")
        self.assertNotIn(task, audit_text)
        self.assertNotIn("-value = 1", audit_text)
        self.assertNotIn("+value = 2", audit_text)

    def test_optional_event_reporter_records_local_task_and_review_lifecycle(self) -> None:
        events: list[tuple[str, str, str]] = []
        agent = WorkspaceAgent(
            self.files,
            self.composer,
            frozenset({12345}),
            event_reporter=lambda *event: events.append(event) or True,
        )

        prepared = agent.handle_message(
            12345, 12345, "/edit src/example.py\nChange the value to 2"
        )
        proposal_id = prepared.split()[1].rstrip(":")
        agent.handle_message(12345, 12345, f"/apply {proposal_id}")

        self.assertEqual(
            [event_type for _, event_type, _ in events],
            [
                "workspace_agent.task.started",
                "workspace_agent.proposal.prepared",
                "workspace_agent.proposal.applied",
            ],
        )
        self.assertEqual(len({correlation_id for correlation_id, _, _ in events}), 1)
        self.assertEqual({command for _, _, command in events}, {"edit"})
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 2\n",
        )

    def test_history_reports_latest_outcome_without_prompt_or_diff(self) -> None:
        audit_path = self.root / "data" / "workspace_agent_audit.jsonl"
        agent = WorkspaceAgent(
            self.files,
            self.composer,
            frozenset({12345}),
            WorkspaceAgentAuditLog(audit_path),
        )
        task = "A private request to change the example value."
        prepared = agent.handle_message(
            12345, 12345, f"/edit src/example.py\n{task}"
        )
        proposal_id = prepared.split()[1].rstrip(":")
        agent.handle_message(12345, 12345, f"/apply {proposal_id}")

        history = agent.handle_message(12345, 12345, "/history")

        self.assertIn("src/example.py", history)
        self.assertIn("применено", history)
        self.assertNotIn(task, history)
        self.assertNotIn("-value = 1", history)
        self.assertNotIn(proposal_id, history)

    def test_history_marks_prepared_diff_unavailable_after_agent_restart(self) -> None:
        audit_path = self.root / "data" / "workspace_agent_audit.jsonl"
        audit_log = WorkspaceAgentAuditLog(audit_path)
        first_agent = WorkspaceAgent(
            self.files, self.composer, frozenset({12345}), audit_log
        )
        prepared = first_agent.handle_message(
            12345, 12345, "/edit src/example.py\nChange the value."
        )
        proposal_id = prepared.split()[1].rstrip(":")
        restarted_agent = WorkspaceAgent(
            self.files, self.composer, frozenset({12345}), audit_log
        )

        history = restarted_agent.handle_message(12345, 12345, "/history")

        self.assertIn("предложение подготовлено", history)
        self.assertIn("diff не хранится после остановки процесса", history)
        self.assertNotIn(proposal_id, history)

    def test_audit_history_refuses_hard_linked_file(self) -> None:
        audit_path = self.root / "data" / "workspace_agent_audit.jsonl"
        audit_log = WorkspaceAgentAuditLog(audit_path)
        audit_log.record(
            event="prepared",
            command="edit",
            request_sha256=sha256_text("private request"),
            proposal_id="a1b2c3d4e5f6",
            relative_path="src/example.py",
        )
        external_path = self.root / "outside-audit.jsonl"
        try:
            os.link(audit_path, external_path)
        except OSError as exc:
            self.skipTest(f"hard links are unavailable: {type(exc).__name__}")

        with self.assertRaises(WorkspaceAgentAuditError):
            audit_log.recent_proposals()

    def test_audit_history_skips_malformed_rows_without_crashing(self) -> None:
        audit_path = self.root / "data" / "workspace_agent_audit.jsonl"
        audit_log = WorkspaceAgentAuditLog(audit_path)
        audit_log.record(
            event="prepared",
            command="edit",
            request_sha256=sha256_text("private request"),
            proposal_id="a1b2c3d4e5f6",
            relative_path="src/example.py",
        )
        with audit_path.open("a", encoding="utf-8") as handle:
            handle.write('{"event":[],"command":{},"proposal_id":"bad"}\n')

        entries = audit_log.recent_proposals()

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].relative_path, "src/example.py")

    def test_audit_failure_prevents_apply_and_preserves_pending_diff(self) -> None:
        class FailingAuditLog:
            def record(self, **_kwargs: Any) -> None:
                raise WorkspaceAgentAuditError("synthetic audit failure")

        prepared = self.agent.handle_message(
            12345, 12345, "/edit src/example.py\nChange the value."
        )
        proposal_id = prepared.split()[1].rstrip(":")
        self.agent._audit_log = FailingAuditLog()

        result = self.agent.handle_message(12345, 12345, f"/apply {proposal_id}")

        self.assertIn("Файл не изменён", result)
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )
        self.assertEqual(self.agent.pending_proposal_id(12345), proposal_id)

    def test_edit_requires_exactly_one_existing_selected_path(self) -> None:
        self.assertIn(
            "Формат команды",
            self.agent.handle_message(12345, 12345, "/edit src/example.py"),
        )
        self.assertIn(
            "не подготовлена",
            self.agent.handle_message(12345, 12345, "/edit .env\nPrint the key"),
        )
        self.assertEqual(self.composer.calls, [])

    def test_create_proposal_shows_new_file_diff_and_writes_only_after_apply(
        self,
    ) -> None:
        target = self.root / "src" / "new_module.py"
        prepared = self.agent.handle_message(
            12345,
            12345,
            "/create src/new_module.py\nCreate a tiny module that returns 42.",
        )

        self.assertIn("Новый файл: src/new_module.py", prepared)
        self.assertFalse(target.exists())
        self.assertEqual(
            self.composer.create_calls,
            [("Create a tiny module that returns 42.", "src/new_module.py")],
        )
        proposal_id = prepared.split()[1].rstrip(":")
        diff = self.agent.handle_message(12345, 12345, "/diff")
        self.assertIn("/dev/null", diff)
        self.assertIn("+def answer():", diff)

        result = self.agent.handle_message(12345, 12345, f"/apply {proposal_id}")

        self.assertIn("Файл создан: src/new_module.py", result)
        self.assertEqual(
            target.read_text(encoding="utf-8"), "def answer():\n    return 42\n"
        )

    def test_create_rejects_existing_and_blocked_paths_before_model_call(self) -> None:
        existing = self.agent.handle_message(
            12345, 12345, "/create src/example.py\nReplace the current file."
        )
        blocked = self.agent.handle_message(
            12345, 12345, "/create .env\nCreate a settings file."
        )

        self.assertIn("already exists", existing)
        self.assertIn("unavailable", blocked)
        self.assertEqual(self.composer.create_calls, [])
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

    def test_create_requires_path_and_description(self) -> None:
        result = self.agent.handle_message(12345, 12345, "/create src/new.py")

        self.assertIn("Формат команды", result)
        self.assertEqual(self.composer.create_calls, [])

    def test_task_selects_one_existing_file_from_the_workspace_index(self) -> None:
        prepared = self.agent.handle_message(
            12345, 12345, "/task Change the value from one to two"
        )

        self.assertIn("Предложение", prepared)
        self.assertIn("src/example.py", prepared)
        self.assertIn("Почему выбрал файл", prepared)
        self.assertEqual(len(self.composer.selection_calls), 1)
        self.assertIn("src/example.py", self.composer.selection_calls[0][1])
        self.assertEqual(
            self.composer.calls,
            [("Change the value from one to two", "src/example.py")],
        )
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

    def test_task_cannot_read_a_model_selected_path_outside_the_index(self) -> None:
        self.composer.selected_path = "../outside.py"
        result = self.agent.handle_message(12345, 12345, "/task Change a value")

        self.assertIn("вне разрешённого списка", result)
        self.assertEqual(self.composer.calls, [])

    def test_unapproved_chat_or_sender_cannot_read_or_request_an_edit(self) -> None:
        result = self.agent.handle_message(
            12345, 99999, "/edit src/example.py\nChange the value"
        )
        self.assertIn("не включён", result)
        self.assertEqual(self.composer.calls, [])
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

    def test_stale_file_conflict_discards_the_proposal_without_overwriting(
        self,
    ) -> None:
        prepared = self.agent.handle_message(
            12345, 12345, "/edit src/example.py\nChange the value"
        )
        proposal_id = prepared.split()[1].rstrip(":")
        target = self.root / "src" / "example.py"
        target.write_text("value = 3\n", encoding="utf-8")

        result = self.agent.handle_message(12345, 12345, f"/apply {proposal_id}")

        self.assertIn("файл изменился", result.lower())
        self.assertEqual(target.read_text(encoding="utf-8"), "value = 3\n")

    def test_expired_proposal_cannot_be_applied(self) -> None:
        with patch("entropy_app.workspace_agent.time.monotonic", return_value=100):
            prepared = self.agent.handle_message(
                12345, 12345, "/edit src/example.py\nChange the value"
            )
        proposal_id = prepared.split()[1].rstrip(":")
        with patch(
            "entropy_app.workspace_agent.time.monotonic", return_value=100 + 901
        ):
            result = self.agent.handle_message(12345, 12345, f"/apply {proposal_id}")

        self.assertIn("истекло", result)
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

    def test_discard_removes_proposal_without_writing(self) -> None:
        self.agent.handle_message(
            12345, 12345, "/edit src/example.py\nChange the value"
        )
        self.assertIn("удалено", self.agent.handle_message(12345, 12345, "/discard"))
        self.assertEqual(
            (self.root / "src" / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )


class WorkspaceAgentTelegramTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        (root / "example.py").write_text("value = 1\n", encoding="utf-8")
        files = WorkspaceFileService(root)
        agent = WorkspaceAgent(files, FakeComposer(), frozenset({12345}))
        self.poller = WorkspaceAgentTelegramPoller(
            "123:secret",
            frozenset({12345}),
            agent,
            timeout_seconds=1,
            state_path=root / "workspace-agent-state.json",
        )

    def tearDown(self) -> None:
        self.poller.close()
        self.temp_dir.cleanup()

    def _update(self, update_id: int, text: str) -> dict:
        return {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "chat": {"id": 12345, "type": "private"},
                "from": {"id": 12345},
                "text": text,
            },
        }

    def test_poll_once_advances_offset_after_each_update(self) -> None:
        calls = []

        def fake_api(method: str, payload: dict, timeout: int) -> list:
            calls.append((method, payload.copy(), timeout))
            return [{"update_id": 4}, {"update_id": True}, {"update_id": 7}]

        with patch.object(self.poller, "_api_call", side_effect=fake_api):
            self.assertEqual(self.poller.poll_once(), 3)
            self.poller.poll_once()

        self.assertNotIn("offset", calls[0][1])
        self.assertEqual(calls[1][1]["offset"], 8)
        self.assertEqual(calls[1][1]["allowed_updates"], ["message"])

    def test_poll_offset_survives_a_worker_restart(self) -> None:
        with patch.object(
            self.poller,
            "_api_call",
            side_effect=[[{"update_id": 41}], []],
        ) as api_call:
            self.poller.poll_once()
            self.assertEqual(api_call.call_args_list[0].args[1].get("offset"), None)

        resumed = WorkspaceAgentTelegramPoller(
            "123:secret",
            frozenset({12345}),
            self.poller._agent,
            timeout_seconds=1,
            state_path=self.poller._state_path,
        )
        self.poller.close()
        self.poller = resumed

        with patch.object(self.poller, "_api_call", return_value=[]) as api_call:
            self.poller.poll_once()

        self.assertEqual(api_call.call_args.args[1]["offset"], 42)

    def test_invalid_poll_checkpoint_fails_closed(self) -> None:
        self.poller._state_path.write_text(
            '{"version": 2, "offset": true, "saved_at": 0}',
            encoding="utf-8",
        )

        with self.assertRaisesRegex(WorkspaceAgentError, "Checkpoint Telegram"):
            WorkspaceAgentTelegramPoller(
                "123:secret",
                frozenset({12345}),
                self.poller._agent,
                timeout_seconds=1,
                state_path=self.poller._state_path,
            )

    def test_stale_poll_checkpoint_resets_after_a_week_idle(self) -> None:
        stale_checkpoint = int(time.time()) - MAX_UPDATE_OFFSET_AGE_SECONDS
        self.poller._state_path.write_text(
            json.dumps({"version": 2, "offset": 9_999, "saved_at": stale_checkpoint}),
            encoding="utf-8",
        )

        resumed = WorkspaceAgentTelegramPoller(
            "123:secret",
            frozenset({12345}),
            self.poller._agent,
            timeout_seconds=1,
            state_path=self.poller._state_path,
        )
        self.poller.close()
        self.poller = resumed

        with patch.object(self.poller, "_api_call", return_value=[]) as api_call:
            self.poller.poll_once()

        self.assertNotIn("offset", api_call.call_args.args[1])

    def test_running_poller_expires_offset_after_a_week_without_updates(self) -> None:
        with patch.object(self.poller, "_api_call", return_value=[{"update_id": 41}]):
            self.poller.poll_once()
        self.assertEqual(self.poller._offset, 42)

        expired_time = self.poller._offset_saved_at + MAX_UPDATE_OFFSET_AGE_SECONDS
        with (
            patch("entropy_app.workspace_agent_telegram.time.time", return_value=expired_time),
            patch.object(self.poller, "_api_call", return_value=[]) as api_call,
        ):
            self.poller.poll_once()

        self.assertNotIn("offset", api_call.call_args.args[1])

    def test_duplicate_telegram_update_resends_cached_reply_without_second_model_call(
        self,
    ) -> None:
        update = self._update(10, "/task Change a value")
        final_sent = threading.Event()

        def send(method: str, payload: dict, timeout: int) -> None:
            if "Предложение" in payload.get("text", ""):
                final_sent.set()

        with patch.object(self.poller, "_api_call", side_effect=send) as api_call:
            self.poller._handle_update(update)
            self.assertTrue(final_sent.wait(2))
            self.poller._handle_update(update)

        self.assertEqual(len(self.poller._agent._composer.selection_calls), 1)
        self.assertEqual(api_call.call_count, 3)
        self.assertEqual(
            api_call.call_args_list[1].args[1]["text"],
            api_call.call_args_list[2].args[1]["text"],
        )

    def test_group_messages_are_ignored(self) -> None:
        with patch.object(self.poller, "_api_call") as api_call:
            self.poller._handle_update(
                {
                    "message": {
                        "chat": {"id": -12345, "type": "group"},
                        "from": {"id": 12345},
                        "text": "/files",
                    }
                }
            )

        api_call.assert_not_called()

    def test_career_command_uses_shared_bridge_and_does_not_request_a_file_edit(self):
        completed = threading.Event()
        calls = []
        sent = []

        class CareerBridge:
            def ask(self, chat_id, update_id, text, cancel_event):
                calls.append((chat_id, update_id, text, cancel_event))
                return "Подтверждённый карьерный разбор."

        self.poller._career_chat = CareerBridge()

        def send(method: str, payload: dict, timeout: int):
            del timeout
            sent.append((method, payload.copy()))
            if "Подтверждённый карьерный разбор" in payload.get("text", ""):
                completed.set()

        with patch.object(self.poller, "_api_call", side_effect=send):
            self.poller._handle_update(
                self._update(70, "/career Backend-разработчик: Python, FastAPI")
            )
            self.assertTrue(completed.wait(2))

        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0:3], (
            12345,
            70,
            "/career Backend-разработчик: Python, FastAPI",
        ))
        self.assertIn("передан в карьерный диалог", sent[0][1]["text"])
        self.assertIn("файлы проекта не меняются", sent[0][1]["text"])
        self.assertIn("В live-режиме текст может быть передан OpenAI", sent[0][1]["text"])
        self.assertIsNone(self.poller._agent.pending_proposal_id(12345))

    def test_career_command_without_text_shows_usage_without_starting_task(self):
        with patch.object(self.poller, "_api_call") as api_call:
            self.poller._handle_update(self._update(71, "/career"))

        api_call.assert_called_once()
        self.assertIn("Используй /career", api_call.call_args.args[1]["text"])
        self.assertIsNone(self.poller._active_task)

    def test_private_bot_help_discloses_career_history_and_live_provider(self):
        self.poller._career_chat = object()

        with patch.object(self.poller, "_api_call") as api_call:
            self.poller._handle_update(self._update(73, "/help"))

        reply = api_call.call_args.args[1]["text"]
        self.assertIn("сохраняются в карьерной истории", reply)
        self.assertIn("в live-режиме текст может быть передан OpenAI", reply)

    def test_plain_private_message_uses_the_career_bridge(self):
        completed = threading.Event()
        calls = []

        class CareerBridge:
            def ask(self, chat_id, update_id, text, cancel_event):
                calls.append((chat_id, update_id, text, cancel_event))
                return "Ответ из карьерного диалога."

        self.poller._career_chat = CareerBridge()

        def send(_method: str, payload: dict, timeout: int):
            del timeout
            if "Ответ из карьерного диалога" in payload.get("text", ""):
                completed.set()

        with patch.object(self.poller, "_api_call", side_effect=send):
            self.poller._handle_update(self._update(72, "Привет, Entropy"))
            self.assertTrue(completed.wait(2))

        self.assertEqual(calls[0][0:3], (12345, 72, "Привет, Entropy"))

    def test_unapproved_account_is_silent_except_for_id_discovery(self) -> None:
        with patch.object(self.poller, "_api_call") as api_call:
            self.poller._handle_update(
                {
                    "message": {
                        "chat": {"id": 22222, "type": "private"},
                        "from": {"id": 22222},
                        "text": "/files",
                    }
                }
            )
            api_call.assert_not_called()

            self.poller._handle_update(
                {
                    "message": {
                        "chat": {"id": 22222, "type": "private"},
                        "from": {"id": 22222},
                        "text": "/id",
                    }
                }
            )

        self.assertEqual(api_call.call_count, 1)
        self.assertEqual(api_call.call_args.args[0], "sendMessage")
        self.assertIn("22222", api_call.call_args.args[1]["text"])

    def test_forwarded_group_sender_cannot_use_allowlisted_chat(self) -> None:
        with patch.object(self.poller, "_api_call") as api_call:
            self.poller._handle_update(
                {
                    "message": {
                        "chat": {"id": 12345, "type": "private"},
                        "from": {"id": 54321},
                        "text": "/files",
                    }
                }
            )

        api_call.assert_not_called()

    def test_authorized_edit_gets_a_status_before_the_proposal_reply(self) -> None:
        final_sent = threading.Event()

        def send(method: str, payload: dict, timeout: int) -> None:
            if "Предложение" in payload.get("text", ""):
                final_sent.set()

        with patch.object(self.poller, "_api_call", side_effect=send) as api_call:
            self.poller._handle_update(
                {
                    "message": {
                        "chat": {"id": 12345, "type": "private"},
                        "from": {"id": 12345},
                        "text": "/edit example.py\nChange the value",
                    }
                }
            )
            self.assertTrue(final_sent.wait(2))

        self.assertEqual(api_call.call_count, 2)
        first_message = api_call.call_args_list[0].args[1]["text"]
        final_message = api_call.call_args_list[1].args[1]["text"]
        self.assertIn("пока не меняется", first_message)
        self.assertIn("Готово", final_message)
        self.assertIn("Предложение", final_message)

    def test_authorized_create_runs_in_background_and_returns_reviewable_diff(
        self,
    ) -> None:
        final_sent = threading.Event()
        replies: list[str] = []

        def send(method: str, payload: dict, timeout: int) -> None:
            reply = payload.get("text", "")
            replies.append(reply)
            if "Предложение" in reply:
                final_sent.set()

        with patch.object(self.poller, "_api_call", side_effect=send):
            self.poller._handle_update(
                self._update(
                    16,
                    "/create new_module.py\nCreate a small utility module.",
                )
            )
            self.assertTrue(final_sent.wait(2))

        self.assertEqual(len(replies), 2)
        self.assertIn("Задача запущена", replies[0])
        self.assertIn("Готово", replies[1])
        self.assertIn("Новый файл: new_module.py", replies[1])
        self.assertFalse((Path(self.temp_dir.name) / "new_module.py").exists())

    def test_authorized_task_gets_a_status_before_target_selection(self) -> None:
        final_sent = threading.Event()

        def send(method: str, payload: dict, timeout: int) -> None:
            if "Предложение" in payload.get("text", ""):
                final_sent.set()

        with patch.object(self.poller, "_api_call", side_effect=send) as api_call:
            self.poller._handle_update(
                {
                    "message": {
                        "chat": {"id": 12345, "type": "private"},
                        "from": {"id": 12345},
                        "text": "/task Fix a simple value in the project",
                    }
                }
            )
            self.assertTrue(final_sent.wait(2))

        self.assertEqual(api_call.call_count, 2)
        self.assertIn(
            "файл пока не меняется", api_call.call_args_list[0].args[1]["text"]
        )
        self.assertIn("Предложение", api_call.call_args_list[1].args[1]["text"])

    def test_task_rejection_is_reported_as_failure_not_success(self) -> None:
        self.poller._agent._composer.selected_path = "../outside.py"
        failed_reply_sent = threading.Event()
        replies: list[str] = []

        def send(method: str, payload: dict, timeout: int) -> None:
            reply = payload.get("text", "")
            replies.append(reply)
            if reply.startswith("Не выполнено."):
                failed_reply_sent.set()

        with patch.object(self.poller, "_api_call", side_effect=send):
            self.poller._handle_update(self._update(18, "/task Change a value"))
            self.assertTrue(failed_reply_sent.wait(2))

        self.assertTrue(any("вне разрешённого списка" in reply for reply in replies))
        self.assertIsNone(self.poller._agent.pending_proposal_id(12345))

    def test_task_status_and_cancel_are_available_while_model_selection_is_running(
        self,
    ) -> None:
        selection_started = threading.Event()
        release_selection = threading.Event()
        cancel_acknowledged = threading.Event()
        final_sent = threading.Event()
        outbound_texts: list[str] = []
        composer = self.poller._agent._composer
        original_selection = composer.select_target

        def blocked_selection(
            request_text: str, paths: tuple[str, ...]
        ) -> tuple[str, str]:
            selection = original_selection(request_text, paths)
            selection_started.set()
            if not release_selection.wait(2):
                raise AssertionError("test did not release target selection")
            return selection

        composer.select_target = blocked_selection

        def send(method: str, payload: dict, timeout: int) -> None:
            text = payload.get("text", "")
            outbound_texts.append(text)
            if "Отмена запрошена" in text:
                cancel_acknowledged.set()
            if "Задача отменена" in text:
                final_sent.set()

        with (
            patch.object(self.poller, "_api_call", side_effect=send),
            patch.object(self.poller._agent._files, "read_text") as read_text,
        ):
            update = self._update(20, "/task Change a value")
            self.poller._handle_update(update)
            self.assertTrue(selection_started.wait(2))
            self.poller._handle_update(self._update(21, "/status"))
            self.poller._handle_update(self._update(22, "/task another change"))
            self.poller._handle_update(self._update(23, "/cancel"))
            self.assertTrue(cancel_acknowledged.wait(2))
            release_selection.set()
            self.assertTrue(final_sent.wait(2))
            self.poller._handle_update(update)

        read_text.assert_not_called()
        self.assertEqual(len(composer.selection_calls), 1)
        self.assertTrue(any("running" in text for text in outbound_texts))
        self.assertTrue(
            any("Одна задача уже выполняется" in text for text in outbound_texts)
        )
        self.assertFalse(self.poller._agent._has_live_proposal(12345))
        self.assertEqual(
            (Path(self.temp_dir.name) / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

    def test_cancel_without_active_task_is_reported(self) -> None:
        with patch.object(self.poller, "_api_call") as api_call:
            self.poller._handle_update(self._update(30, "/cancel"))

        self.assertIn("нет задачи", api_call.call_args.args[1]["text"])

    def test_failed_start_acknowledgement_does_not_leave_a_stuck_active_task(
        self,
    ) -> None:
        with (
            patch.object(
                self.poller,
                "_api_call",
                side_effect=WorkspaceAgentError("Telegram is unavailable."),
            ),
            self.assertRaises(WorkspaceAgentError),
        ):
            self.poller._handle_update(self._update(35, "/task Change a value"))

        self.assertIsNone(self.poller._active_task)

    def test_cancel_during_file_generation_discards_the_model_result(self) -> None:
        generation_started = threading.Event()
        release_generation = threading.Event()
        cancel_acknowledged = threading.Event()
        final_sent = threading.Event()
        composer = self.poller._agent._composer

        def blocked_proposal(request_text: str, snapshot: object) -> tuple[str, str]:
            generation_started.set()
            if not release_generation.wait(2):
                raise AssertionError("test did not release model generation")
            return "Updated the selected value.", "value = 2\n"

        composer.propose = blocked_proposal

        def send(method: str, payload: dict, timeout: int) -> None:
            text = payload.get("text", "")
            if "Отмена запрошена" in text:
                cancel_acknowledged.set()
            if "Задача отменена" in text:
                final_sent.set()

        with patch.object(self.poller, "_api_call", side_effect=send):
            self.poller._handle_update(
                self._update(40, "/edit example.py\nChange the value")
            )
            self.assertTrue(generation_started.wait(2))
            self.poller._handle_update(self._update(41, "/cancel"))
            self.assertTrue(cancel_acknowledged.wait(2))
            release_generation.set()
            self.assertTrue(final_sent.wait(2))

        self.assertIsNone(self.poller._agent.pending_proposal_id(12345))
        self.assertEqual(
            (Path(self.temp_dir.name) / "example.py").read_text(encoding="utf-8"),
            "value = 1\n",
        )

    def test_cancel_does_not_discard_an_older_pending_proposal(self) -> None:
        proposal = self.poller._agent.handle_message(
            12345, 12345, "/edit example.py\nChange the value"
        )
        existing_id = proposal.split()[1].rstrip(":")
        handler_started = threading.Event()
        release_handler = threading.Event()
        cancel_acknowledged = threading.Event()
        final_sent = threading.Event()
        original_handle = self.poller._agent.handle_message

        def blocked_handler(*args: Any, **kwargs: Any) -> str:
            handler_started.set()
            if not release_handler.wait(2):
                raise AssertionError("test did not release the agent handler")
            return original_handle(*args, **kwargs)

        self.poller._agent.handle_message = blocked_handler

        def send(method: str, payload: dict, timeout: int) -> None:
            text = payload.get("text", "")
            if "Отмена запрошена" in text:
                cancel_acknowledged.set()
            if "Задача отменена" in text:
                final_sent.set()

        with patch.object(self.poller, "_api_call", side_effect=send):
            self.poller._handle_update(self._update(50, "/task a second change"))
            self.assertTrue(handler_started.wait(2))
            self.poller._handle_update(self._update(51, "/cancel"))
            self.assertTrue(cancel_acknowledged.wait(2))
            release_handler.set()
            self.assertTrue(final_sent.wait(2))

        self.assertEqual(self.poller._agent.pending_proposal_id(12345), existing_id)
        self.assertIn(
            "-value = 1", self.poller._agent.handle_message(12345, 12345, "/diff")
        )

    def test_telegram_http_error_does_not_expose_bot_token_or_response_body(
        self,
    ) -> None:
        import urllib.error

        with patch(
            "entropy_app.workspace_agent_telegram.open_without_redirects",
            side_effect=urllib.error.HTTPError(
                "https://api.telegram.org/bot123:secret-token/getUpdates",
                401,
                "unauthorized secret-token",
                {},
                None,
            ),
        ):
            with self.assertRaises(WorkspaceAgentError) as caught:
                self.poller._api_call("getUpdates", {}, 1)

        self.assertIn("HTTP 401", str(caught.exception))
        self.assertNotIn("secret-token", str(caught.exception))


class WorkspaceAgentConfigurationTests(unittest.TestCase):
    def test_workspace_agent_smoke_runs_without_telegram_configuration(self) -> None:
        output = io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(sys, "argv", ["workspace-agent", "--smoke-model"]),
            patch("entropy_app.workspace_agent_telegram.load_env_file"),
            patch(
                "entropy_app.workspace_agent_telegram.smoke_local_workspace_agent",
                return_value="PASS: synthetic local smoke",
            ) as smoke,
            patch(
                "entropy_app.workspace_agent_telegram.build_from_environment"
            ) as build,
            contextlib.redirect_stdout(output),
        ):
            workspace_agent_main()

        smoke.assert_called_once_with()
        build.assert_not_called()
        self.assertIn("PASS: synthetic local smoke", output.getvalue())

    def test_ollama_model_check_is_local_and_does_not_require_telegram(self) -> None:
        output = io.StringIO()
        ollama_response = io.BytesIO(
            json.dumps({"models": [{"name": "qwen2.5-coder:7b"}]}).encode("utf-8")
        )
        with (
            patch.dict(
                os.environ,
                {
                    "ENTROPY_WORKSPACE_AGENT_OLLAMA_URL": "http://127.0.0.1:11434",
                    "ENTROPY_WORKSPACE_AGENT_MODEL": "qwen2.5-coder:7b",
                },
                clear=True,
            ),
            patch.object(sys, "argv", ["workspace-agent", "--check-model"]),
            patch("entropy_app.workspace_agent_telegram.load_env_file"),
            patch(
                "entropy_app.workspace_agent_telegram.build_from_environment"
            ) as build,
            patch(
                "entropy_app.workspace_agent_runtime.open_loopback_without_redirects",
                return_value=ollama_response,
            ) as open_local,
            contextlib.redirect_stdout(output),
        ):
            workspace_agent_main()

        build.assert_not_called()
        request = open_local.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/tags")
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertIn("PASS", output.getvalue())
        self.assertIn("qwen2.5-coder:7b", output.getvalue())

    def test_ollama_model_check_reports_missing_tag_with_nonzero_exit(self) -> None:
        output = io.StringIO()
        ollama_response = io.BytesIO(
            json.dumps({"models": [{"name": "another-model:latest"}]}).encode(
                "utf-8"
            )
        )
        with (
            patch.dict(
                os.environ,
                {
                    "ENTROPY_WORKSPACE_AGENT_OLLAMA_URL": "http://127.0.0.1:11434",
                    "ENTROPY_WORKSPACE_AGENT_MODEL": "qwen2.5-coder:7b",
                },
                clear=True,
            ),
            patch.object(sys, "argv", ["workspace-agent", "--check-model"]),
            patch("entropy_app.workspace_agent_telegram.load_env_file"),
            patch(
                "entropy_app.workspace_agent_runtime.open_loopback_without_redirects",
                return_value=ollama_response,
            ),
            contextlib.redirect_stdout(output),
            self.assertRaises(SystemExit) as caught,
        ):
            workspace_agent_main()

        self.assertEqual(caught.exception.code, 1)
        self.assertIn("FAIL", output.getvalue())
        self.assertIn("another-model:latest", output.getvalue())

    def test_ollama_model_check_rejects_non_loopback_before_request(self) -> None:
        with patch(
            "entropy_app.workspace_agent_runtime.open_loopback_without_redirects"
        ) as open_local:
            with self.assertRaisesRegex(ValueError, "loopback"):
                check_local_ollama_model("http://example.com:11434", "test-model")
        open_local.assert_not_called()

    def test_configuration_check_distinguishes_locked_and_active_modes(self) -> None:
        bootstrap = _configuration_check_summary(frozenset())
        active = _configuration_check_summary(frozenset({12345, 67890}))
        disabled = _configuration_check_summary(frozenset(), enabled=False)
        disabled_without_token = _configuration_check_summary(
            frozenset(), enabled=False, token_configured=False
        )

        self.assertIn("locked bootstrap mode", bootstrap)
        self.assertIn("no model request is made", bootstrap)
        self.assertIn("does not contact Telegram", bootstrap)
        self.assertIn("does not contact Telegram or Ollama", active)
        self.assertIn("2 allowlisted private chat(s)", active)
        self.assertIn("does not contact Telegram", active)
        self.assertIn("agent remains disabled", disabled)
        self.assertIn("ENTROPY_WORKSPACE_AGENT_ENABLED=1", disabled)
        self.assertIn("private Telegram bot token is not configured", disabled_without_token)

    def test_config_check_exits_without_polling_or_printing_credentials(self) -> None:
        poller = Mock()
        output = io.StringIO()
        secret = "123:synthetic-token-do-not-print"
        configuration = {
            "ENTROPY_WORKSPACE_AGENT_ENABLED": "1",
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN": secret,
            "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS": "",
        }
        with (
            patch.dict(os.environ, configuration, clear=True),
            patch.object(sys, "argv", ["workspace-agent", "--check-config"]),
            patch("entropy_app.workspace_agent_telegram.load_env_file"),
            patch(
                "entropy_app.workspace_agent_telegram.build_from_environment",
                return_value=poller,
            ),
            contextlib.redirect_stdout(output),
        ):
            workspace_agent_main()

        self.assertIn("locked bootstrap mode", output.getvalue())
        self.assertNotIn(secret, output.getvalue())
        poller.poll_once.assert_not_called()

    def test_disabled_agent_configuration_can_be_checked_without_starting(self) -> None:
        poller = Mock()
        output = io.StringIO()
        configuration = {
            "ENTROPY_WORKSPACE_AGENT_ENABLED": "0",
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN": "123:synthetic-token",
            "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS": "",
        }
        with (
            patch.dict(os.environ, configuration, clear=True),
            patch.object(sys, "argv", ["workspace-agent", "--check-config"]),
            patch("entropy_app.workspace_agent_telegram.load_env_file"),
            patch(
                "entropy_app.workspace_agent_telegram.build_from_environment",
                return_value=poller,
            ) as build,
            contextlib.redirect_stdout(output),
        ):
            workspace_agent_main()

        build.assert_called_once_with(allow_disabled=True)
        self.assertIn("agent remains disabled", output.getvalue())
        self.assertNotIn("123:synthetic-token", output.getvalue())
        poller.poll_once.assert_not_called()

    def test_disabled_agent_config_check_allows_private_bot_to_be_created_later(self) -> None:
        output = io.StringIO()
        configuration = {
            "ENTROPY_WORKSPACE_AGENT_ENABLED": "0",
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN": "",
            "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS": "",
        }
        with (
            patch.dict(os.environ, configuration, clear=True),
            patch.object(sys, "argv", ["workspace-agent", "--check-config"]),
            patch("entropy_app.workspace_agent_telegram.load_env_file"),
            contextlib.redirect_stdout(output),
        ):
            workspace_agent_main()

        self.assertIn("agent remains disabled", output.getvalue())
        self.assertIn("private Telegram bot token is not configured", output.getvalue())
        self.assertNotIn("Traceback", output.getvalue())

    def test_invalid_config_check_reports_a_short_error_without_traceback(self) -> None:
        error_output = io.StringIO()
        with (
            patch.dict(
                os.environ,
                {"ENTROPY_WORKSPACE_AGENT_ENABLED": "1"},
                clear=True,
            ),
            patch.object(sys, "argv", ["workspace-agent", "--check-config"]),
            patch("entropy_app.workspace_agent_telegram.load_env_file"),
            contextlib.redirect_stderr(error_output),
            self.assertRaises(SystemExit) as caught,
        ):
            workspace_agent_main()

        self.assertEqual(caught.exception.code, 2)
        self.assertIn(
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN is required",
            error_output.getvalue(),
        )
        self.assertNotIn("Traceback", error_output.getvalue())

    def test_allowlist_requires_positive_numeric_private_chat_ids(self) -> None:
        self.assertEqual(
            parse_allowed_chat_ids("12345,67890"), frozenset({12345, 67890})
        )
        for value in (
            "",
            "0",
            "-123",
            "abc",
            "1," + ",".join(str(i) for i in range(2, 12)),
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_allowed_chat_ids(value)

    def test_agent_is_disabled_by_default(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "disabled"):
                build_from_environment()

    def test_disabled_agent_can_be_built_for_offline_configuration_check(self) -> None:
        configuration = {
            "ENTROPY_WORKSPACE_AGENT_ENABLED": "0",
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN": "123:synthetic-token",
            "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS": "",
            "ENTROPY_WORKSPACE_AGENT_MODEL": "test-model",
            "ENTROPY_WORKSPACE_AGENT_MAX_OUTPUT_TOKENS": "500",
        }
        with patch.dict(os.environ, configuration, clear=True):
            poller = build_from_environment(allow_disabled=True)

        self.assertEqual(poller._allowed_chat_ids, frozenset())

    def test_empty_allowlist_builds_locked_bootstrap_poller(self) -> None:
        configuration = {
            "ENTROPY_WORKSPACE_AGENT_ENABLED": "1",
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN": "123:synthetic-token",
            "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS": "",
            "ENTROPY_WORKSPACE_AGENT_MODEL": "test-model",
            "ENTROPY_WORKSPACE_AGENT_MAX_OUTPUT_TOKENS": "500",
        }
        with patch.dict(os.environ, configuration, clear=True):
            poller = build_from_environment()

        self.assertIsInstance(poller, WorkspaceAgentTelegramPoller)
        self.assertEqual(poller._allowed_chat_ids, frozenset())

    def test_allowlisted_agent_uses_loopback_model_without_an_openai_key(self) -> None:
        configuration = {
            "ENTROPY_WORKSPACE_AGENT_ENABLED": "1",
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN": "123:synthetic-token",
            "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS": "12345",
            "ENTROPY_WORKSPACE_AGENT_MODEL": "test-model",
            "ENTROPY_WORKSPACE_AGENT_OLLAMA_URL": "http://127.0.0.1:11434",
            "OPENAI_API_KEY": "sk-synthetic-main-key",
            "ENTROPY_WORKSPACE_AGENT_MAX_OUTPUT_TOKENS": "500",
            "ENTROPY_WORKSPACE_AGENT_CONTEXT_TOKENS": "16384",
        }
        with patch.dict(os.environ, configuration, clear=True):
            poller = build_from_environment()

        self.assertIsInstance(poller._agent._composer, WorkspaceEditComposer)
        self.assertEqual(poller._agent._composer._base_url, "http://127.0.0.1:11434")
        self.assertEqual(poller._agent._composer._context_tokens, 16384)
        self.assertFalse(hasattr(poller._agent._composer, "_api_key"))

    def test_workspace_agent_rejects_non_integer_context_setting(self) -> None:
        configuration = {
            "ENTROPY_WORKSPACE_AGENT_ENABLED": "1",
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN": "123:private-token",
            "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS": "12345",
            "ENTROPY_WORKSPACE_AGENT_MODEL": "test-model",
            "ENTROPY_WORKSPACE_AGENT_CONTEXT_TOKENS": "many",
        }
        with patch.dict(os.environ, configuration, clear=True):
            with self.assertRaisesRegex(RuntimeError, "context token limit"):
                build_from_environment()

    def test_workspace_agent_rejects_the_public_telegram_bot_token(self) -> None:
        public_token = "123:synthetic-public-token"
        configuration = {
            "ENTROPY_WORKSPACE_AGENT_ENABLED": "1",
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN": public_token,
            "TELEGRAM_BOT_TOKEN": public_token,
            "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS": "",
            "ENTROPY_WORKSPACE_AGENT_MODEL": "test-model",
            "ENTROPY_WORKSPACE_AGENT_MAX_OUTPUT_TOKENS": "500",
        }
        with patch.dict(os.environ, configuration, clear=True):
            with self.assertRaisesRegex(
                RuntimeError, "separate private Telegram bot"
            ) as caught:
                build_from_environment()

        self.assertNotIn(public_token, str(caught.exception))

    def test_workspace_agent_rejects_non_loopback_model_urls(self) -> None:
        configuration = {
            "ENTROPY_WORKSPACE_AGENT_ENABLED": "1",
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN": "123:private-token",
            "ENTROPY_WORKSPACE_AGENT_ALLOWED_CHAT_IDS": "12345",
            "ENTROPY_WORKSPACE_AGENT_OLLAMA_URL": "https://model.example/api",
            "ENTROPY_WORKSPACE_AGENT_MODEL": "test-model",
            "ENTROPY_WORKSPACE_AGENT_MAX_OUTPUT_TOKENS": "500",
        }
        with patch.dict(os.environ, configuration, clear=True):
            with self.assertRaisesRegex(
                RuntimeError, "loopback HTTP URL"
            ) as caught:
                build_from_environment()

        self.assertNotIn("model.example", str(caught.exception))

    def test_composer_refuses_non_loopback_model_before_any_request(self) -> None:
        for base_url in (
            "https://api.example.com",
            "http://192.168.1.10:11434",
            "http://127.0.0.1:11434/proxy",
        ):
            with self.subTest(base_url=base_url):
                with self.assertRaisesRegex(ValueError, "loopback"):
                    WorkspaceEditComposer("test-model", 500, base_url=base_url)

    def test_composer_rejects_context_outside_supported_range(self) -> None:
        for context_tokens in (4095, 32769):
            with self.subTest(context_tokens=context_tokens):
                with self.assertRaisesRegex(ValueError, "context tokens"):
                    WorkspaceEditComposer(
                        "test-model", 500, context_tokens=context_tokens
                    )

    def test_composer_uses_structured_output_and_validates_response(self) -> None:
        provider_response = {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(
                                {
                                    "summary": "Change value",
                                    "edits": [
                                        {
                                            "old_text": "value = 1",
                                            "new_text": "value = 2",
                                        }
                                    ],
                                }
                            ),
                        }
                    ],
                }
            ],
        }
        response_body = {"done": True, "message": {"role": "assistant", "content": provider_response["output"][0]["content"][0]["text"]}}
        response = io.BytesIO(json.dumps(response_body).encode("utf-8"))
        composer = WorkspaceEditComposer("test-model", 500)
        root = Path(tempfile.mkdtemp())
        try:
            target = root / "example.py"
            target.write_text("value = 1\n", encoding="utf-8")
            snapshot = WorkspaceFileService(root).read_text("example.py")
            with patch(
                "entropy_app.workspace_agent_composer.open_loopback_without_redirects",
                return_value=response,
            ) as open_response:
                summary, content = composer.propose("Change the value", snapshot)

            self.assertEqual(summary, "Change value")
            self.assertEqual(content.replace("\r\n", "\n"), "value = 2\n")
            request = open_response.call_args.args[0]
            request_body = json.loads(request.data.decode("utf-8"))
            self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
            self.assertNotIn("Authorization", request.headers)
            edit_schema = request_body["format"]["properties"]["edits"]
            self.assertEqual(edit_schema["minItems"], 1)
            self.assertEqual(edit_schema["maxItems"], 20)
            self.assertEqual(request_body["options"]["num_predict"], 500)
            self.assertEqual(
                request_body["options"]["num_ctx"], DEFAULT_CONTEXT_TOKENS
            )
            payload = json.loads(request_body["messages"][1]["content"])
            self.assertEqual(payload["current_file_content"].count("value = 1"), 1)
        finally:
            import shutil

            shutil.rmtree(root)

    def test_composer_creates_one_bounded_text_file_from_structured_output(
        self,
    ) -> None:
        provider_response = {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(
                                {
                                    "summary": "Create a small helper.",
                                    "content": "def answer():\n    return 42\n",
                                }
                            ),
                        }
                    ],
                }
            ],
        }
        response_body = {"done": True, "message": {"role": "assistant", "content": provider_response["output"][0]["content"][0]["text"]}}
        response = io.BytesIO(json.dumps(response_body).encode("utf-8"))
        composer = WorkspaceEditComposer("test-model", 500)

        with patch(
            "entropy_app.workspace_agent_composer.open_loopback_without_redirects",
            return_value=response,
        ) as open_response:
            summary, content = composer.propose_new_file(
                "Create a tiny answer helper.", "src/answer.py"
            )

        self.assertEqual(summary, "Create a small helper.")
        self.assertEqual(content, "def answer():\n    return 42\n")
        request_body = json.loads(open_response.call_args.args[0].data.decode("utf-8"))
        self.assertEqual(request_body["format"]["type"], "object")
        self.assertEqual(
            request_body["format"]["required"], ["summary", "content"]
        )
        payload = json.loads(request_body["messages"][1]["content"])
        self.assertEqual(payload["task"], "Create a tiny answer helper.")
        self.assertEqual(payload["new_file_path"], "src/answer.py")

    def test_composer_rejects_secret_like_content_for_a_new_file(self) -> None:
        secret_value = "sk-proj-" + ("b" * 40)
        provider_response = {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(
                                {
                                    "summary": "Create config.",
                                    "content": f'api_key = "{secret_value}"\n',
                                }
                            ),
                        }
                    ],
                }
            ],
        }
        response_body = {"done": True, "message": {"role": "assistant", "content": provider_response["output"][0]["content"][0]["text"]}}
        response = io.BytesIO(json.dumps(response_body).encode("utf-8"))
        composer = WorkspaceEditComposer("test-model", 500)

        with patch(
            "entropy_app.workspace_agent_composer.open_loopback_without_redirects",
            return_value=response,
        ):
            with self.assertRaisesRegex(
                WorkspaceAgentError, "похожее на секрет"
            ) as caught:
                composer.propose_new_file("Create config", "src/config.py")

        self.assertNotIn(secret_value, str(caught.exception))

    def test_exact_text_edits_allow_large_files_with_a_small_model_response(
        self,
    ) -> None:
        provider_response = {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(
                                {
                                    "summary": "Change the selected setting.",
                                    "edits": [
                                        {
                                            "old_text": "target_value = 1",
                                            "new_text": "target_value = 2",
                                        }
                                    ],
                                }
                            ),
                        }
                    ],
                }
            ],
        }
        response_body = {"done": True, "message": {"role": "assistant", "content": provider_response["output"][0]["content"][0]["text"]}}
        response = io.BytesIO(json.dumps(response_body).encode("utf-8"))
        composer = WorkspaceEditComposer("test-model", 500)
        root = Path(tempfile.mkdtemp())
        try:
            original = "line = 0\n" * 5_000 + "target_value = 1\n"
            target = root / "large.py"
            target.write_text(original, encoding="utf-8")
            snapshot = WorkspaceFileService(root).read_text("large.py")
            with patch(
                "entropy_app.workspace_agent_composer.open_loopback_without_redirects",
                return_value=response,
            ) as open_response:
                summary, content = composer.propose(
                    "Change the selected setting", snapshot
                )

            self.assertEqual(summary, "Change the selected setting.")
            self.assertLess(
                len(json.loads(open_response.call_args.args[0].data)["messages"][1]["content"]),
                65_536,
            )
            self.assertTrue(
                content.replace("\r\n", "\n").endswith("target_value = 2\n")
            )
            self.assertEqual(content.count("line = 0"), 5_000)
        finally:
            import shutil

            shutil.rmtree(root)

    def test_exact_text_edits_reject_ambiguous_or_overlapping_context(self) -> None:
        with self.assertRaisesRegex(WorkspaceAgentError, "ровно один раз"):
            _apply_exact_text_edits(
                "value = 1\nvalue = 1\n",
                [
                    {"old_text": "value = 1", "new_text": "value = 2"},
                ],
            )
        with self.assertRaisesRegex(WorkspaceAgentError, "перекрываются"):
            _apply_exact_text_edits(
                "setting = True\n",
                [
                    {"old_text": "setting", "new_text": "option"},
                    {"old_text": "setting = True", "new_text": "option = False"},
                ],
            )

    def test_composer_rejects_a_patch_that_introduces_secret_like_text(self) -> None:
        secret_value = "sk-proj-" + ("b" * 40)
        provider_response = {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(
                                {
                                    "summary": "Add a setting.",
                                    "edits": [
                                        {
                                            "old_text": "target = 1",
                                            "new_text": f"api_key = '{secret_value}'",
                                        }
                                    ],
                                }
                            ),
                        }
                    ],
                }
            ],
        }
        response_body = {"done": True, "message": {"role": "assistant", "content": provider_response["output"][0]["content"][0]["text"]}}
        response = io.BytesIO(json.dumps(response_body).encode("utf-8"))
        composer = WorkspaceEditComposer("test-model", 500)
        snapshot = type(
            "Snapshot",
            (),
            {"relative_path": "sample.py", "content": "target = 1\n"},
        )()
        with patch(
            "entropy_app.workspace_agent_composer.open_loopback_without_redirects",
            return_value=response,
        ):
            with self.assertRaisesRegex(
                WorkspaceAgentError, "похожее на секрет"
            ) as caught:
                composer.propose("Add a setting", snapshot)

        self.assertNotIn(secret_value, str(caught.exception))

    def test_composer_selects_only_from_the_given_path_allowlist(self) -> None:
        provider_response = {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(
                                {
                                    "path": "entropy_app/chat_service.py",
                                    "reason": "This file handles chat orchestration.",
                                }
                            ),
                        }
                    ],
                }
            ],
        }
        response_body = {"done": True, "message": {"role": "assistant", "content": provider_response["output"][0]["content"][0]["text"]}}
        response = io.BytesIO(json.dumps(response_body).encode("utf-8"))
        composer = WorkspaceEditComposer("test-model", 500)
        paths = ("entropy_app/chat_service.py", "tests/test_chat_service.py")
        with patch(
            "entropy_app.workspace_agent_composer.open_loopback_without_redirects",
            return_value=response,
        ) as open_response:
            selected_path, reason = composer.select_target(
                "Improve chat handling", paths
            )

        self.assertEqual(selected_path, paths[0])
        self.assertIn("orchestration", reason)
        request_body = json.loads(open_response.call_args.args[0].data.decode("utf-8"))
        self.assertEqual(request_body["format"]["required"], ["path", "reason"])
        self.assertEqual(
            json.loads(request_body["messages"][1]["content"])["available_paths"],
            list(paths),
        )

    def test_composer_rejects_target_outside_allowlist(self) -> None:
        provider_response = {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(
                                {"path": "../.env", "reason": "Secret file."}
                            ),
                        }
                    ],
                }
            ],
        }
        response_body = {"done": True, "message": {"role": "assistant", "content": provider_response["output"][0]["content"][0]["text"]}}
        response = io.BytesIO(json.dumps(response_body).encode("utf-8"))
        composer = WorkspaceEditComposer("test-model", 500)
        with patch(
            "entropy_app.workspace_agent_composer.open_loopback_without_redirects",
            return_value=response,
        ):
            with self.assertRaisesRegex(WorkspaceAgentError, "вне разрешённого списка"):
                composer.select_target("Inspect the secrets", ("README.md", "app.py"))

    def test_composer_rejects_invalid_output_and_refusal(self) -> None:
        self.assertEqual(
            _extract_output_text(
                {"done": True, "message": {"content": '{"ok":true}'}}
            ),
            '{"ok":true}',
        )
        with self.assertRaisesRegex(WorkspaceAgentError, "оборвался"):
            _extract_output_text(
                {"done": False, "message": {"content": '{"ok":true}'}}
            )
        with self.assertRaises(WorkspaceAgentError):
            _extract_output_text({"status": "incomplete", "output": []})
        with self.assertRaises(WorkspaceAgentError):
            _extract_output_text(
                {
                    "status": "completed",
                    "output": [{"type": "message", "content": [{"type": "refusal"}]}],
                }
            )

    def test_composer_never_sends_detected_secret_like_source_to_ollama(self) -> None:
        composer = WorkspaceEditComposer("test-model", 500)
        secret_examples = (
            "sk-proj-" + ("a" * 40),
            "sk-ant-" + ("b" * 32),
            "sk_live_" + ("c" * 24),
            "Authorization: Bearer " + ("d" * 32),
            "ghp_" + ("d" * 36),
            "github_pat_" + ("e" * 30),
            "glpat-" + ("f" * 24),
            "AKIA" + ("A1" * 8),
            "AIza" + ("G" * 35),
            "xoxb-" + ("123456-" * 4),
            "SG." + ("h" * 24) + "." + ("i" * 24),
            "postgresql+psycopg://entropy_app:" + ("p" * 32) + "@127.0.0.1:5432/entropy_dev",
            "https://bot:" + ("x" * 32) + "@api.example.test",
            "-----BEGIN OPENSSH PRIVATE KEY-----",
        )
        for secret in secret_examples:
            with self.subTest(secret_prefix=secret[:12]):
                snapshot = type(
                    "Snapshot",
                    (),
                    {"relative_path": "sample.py", "content": f"value = {secret!r}\n"},
                )()
                with patch(
                    "entropy_app.workspace_agent_composer.open_loopback_without_redirects"
                ) as open_response:
                    with self.assertRaisesRegex(
                        WorkspaceAgentError, "похожее на секрет"
                    ):
                        composer.propose("Edit this file", snapshot)
                open_response.assert_not_called()

    def test_secret_detector_does_not_flag_short_placeholders_or_normal_text(self) -> None:
        self.assertFalse(_contains_sensitive_material("api_key = 'replace-me'\n"))
        self.assertFalse(_contains_sensitive_material("Authorization: Bearer demo"))
        self.assertFalse(_contains_sensitive_material("Discuss GitHub and Slack integration."))
        self.assertFalse(_contains_sensitive_material("https://127.0.0.1:8787/api/state"))

    def test_secret_detector_catches_driver_qualified_database_url(self) -> None:
        database_url = (
            "DATABASE_URL='postgresql+psycopg://entropy_app:"
            + ("p" * 32)
            + "@127.0.0.1:5432/entropy_dev'"
        )

        self.assertTrue(_contains_sensitive_material(database_url))

    def test_composer_rejects_selected_file_over_context_limit_before_api_call(
        self,
    ) -> None:
        composer = WorkspaceEditComposer("test-model", 500)
        snapshot = type(
            "Snapshot",
            (),
            {
                "relative_path": "large.py",
                "content": "x" * (MAX_AGENT_EDIT_FILE_BYTES + 1),
            },
        )()
        with patch(
            "entropy_app.workspace_agent_composer.open_loopback_without_redirects"
        ) as open_response:
            with self.assertRaisesRegex(WorkspaceAgentError, "слишком велик"):
                composer.propose("Edit this file", snapshot)
        open_response.assert_not_called()

    def test_empty_allowlist_bootstrap_mode_cannot_access_files(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        root = Path(temp_dir.name)
        (root / "example.py").write_text("value = 1\n", encoding="utf-8")
        agent = WorkspaceAgent(WorkspaceFileService(root), FakeComposer(), frozenset())
        self.assertIn("не включён", agent.handle_message(12345, 12345, "/files"))

    def test_composer_does_not_include_http_error_details_or_url_in_user_error(
        self,
    ) -> None:
        composer = WorkspaceEditComposer("test-model", 500)
        with patch(
            "entropy_app.workspace_agent_composer.open_loopback_without_redirects",
            side_effect=__import__("urllib.error", fromlist=["HTTPError"]).HTTPError(
                "http://127.0.0.1:11434/api/chat?token=hidden",
                401,
                "Unauthorized",
                {},
                None,
            ),
        ):
            with self.assertRaises(WorkspaceAgentError) as caught:
                composer.propose(
                    "Do something",
                    type(
                        "Snapshot", (), {"relative_path": "x.py", "content": "x = 1"}
                    )(),
                )
        self.assertIn("HTTP 401", str(caught.exception))
        self.assertNotIn("hidden", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
