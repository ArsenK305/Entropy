"""Offline behavior checks for the private Telegram workspace-agent adapter."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from entropy_app.workspace_agent_telegram import (
    WorkspaceAgentTelegramPoller,
    _ActiveTask,
)


class _FakeAgent:
    def __init__(self) -> None:
        self.calls: list[tuple[int, int, str]] = []
        self.reply = "Локальная справка."

    def handle_message(
        self, chat_id: int, sender_id: int, text: str, **_kwargs: Any
    ) -> str:
        self.calls.append((chat_id, sender_id, text))
        return self.reply

    def pending_proposal_id(self, _chat_id: int) -> None:
        return None


class WorkspaceAgentTelegramPollerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_path = Path(self.temp_dir.name) / "state.json"
        self.agent = _FakeAgent()
        self.poller = WorkspaceAgentTelegramPoller(
            "synthetic-private-token",
            frozenset({101, 202}),
            self.agent,  # type: ignore[arg-type]
            state_path=self.state_path,
        )
        self.sent_messages: list[dict[str, Any]] = []
        self.updates: list[dict[str, Any]] = []
        self.poll_requests: list[dict[str, Any]] = []

        def fake_api_call(method: str, payload: dict[str, Any], timeout: int) -> Any:
            if method == "getUpdates":
                self.poll_requests.append(payload)
                return self.updates
            if method == "sendMessage":
                self.sent_messages.append(payload)
                return {"ok": True}
            raise AssertionError(f"Unexpected Telegram method: {method}")

        self.poller._api_call = fake_api_call  # type: ignore[method-assign]

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    @staticmethod
    def _update(
        *, chat_id: int, sender_id: int, text: str, update_id: int = 1,
        chat_type: str = "private",
    ) -> dict[str, Any]:
        return {
            "update_id": update_id,
            "message": {
                "chat": {"id": chat_id, "type": chat_type},
                "from": {"id": sender_id},
                "text": text,
            },
        }

    def test_ignores_groups_and_unallowlisted_messages(self) -> None:
        self.poller._handle_update(
            self._update(chat_id=-1001, sender_id=101, text="/help", chat_type="group")
        )
        self.poller._handle_update(
            self._update(chat_id=303, sender_id=303, text="/help", update_id=2)
        )

        self.assertEqual(self.agent.calls, [])
        self.assertEqual(self.sent_messages, [])

    def test_only_pre_allowlist_command_reveals_the_private_chat_id(self) -> None:
        self.poller._handle_update(
            self._update(chat_id=303, sender_id=303, text="/id", update_id=3)
        )

        self.assertEqual(self.agent.calls, [])
        self.assertEqual(len(self.sent_messages), 1)
        self.assertEqual(self.sent_messages[0]["chat_id"], 303)
        self.assertIn("Private chat ID: 303", self.sent_messages[0]["text"])

    def test_duplicate_update_reuses_cached_reply_without_rehandling(self) -> None:
        update = self._update(chat_id=101, sender_id=101, text="/help", update_id=4)

        self.poller._handle_update(update)
        self.poller._handle_update(update)

        self.assertEqual(self.agent.calls, [(101, 101, "/help")])
        self.assertEqual(len(self.sent_messages), 2)
        self.assertEqual(
            self.sent_messages[0]["text"], self.sent_messages[1]["text"]
        )

    def test_allowed_chat_can_cancel_only_its_own_active_task(self) -> None:
        active = _ActiveTask(
            chat_id=101,
            sender_id=101,
            update_id=5,
            command="/task",
        )
        self.poller._active_task = active

        self.poller._handle_update(
            self._update(chat_id=202, sender_id=202, text="/cancel", update_id=6)
        )
        self.assertFalse(active.cancel_event.is_set())
        self.assertIn("другой задачей", self.sent_messages[-1]["text"])

        self.poller._handle_update(
            self._update(chat_id=101, sender_id=101, text="/cancel", update_id=7)
        )
        self.assertTrue(active.cancel_event.is_set())
        self.assertIn("Отмена запрошена", self.sent_messages[-1]["text"])

    def test_poll_once_checkpoints_next_offset_and_sends_it_on_next_poll(self) -> None:
        self.updates = [
            self._update(
                chat_id=-1001,
                sender_id=101,
                text="ignored group message",
                update_id=40,
                chat_type="supergroup",
            )
        ]

        self.assertEqual(self.poller.poll_once(), 1)
        saved_state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(saved_state["version"], 2)
        self.assertEqual(saved_state["offset"], 41)
        self.assertIsInstance(saved_state["saved_at"], int)
        self.assertEqual(self.sent_messages, [])

        self.updates = []
        self.assertEqual(self.poller.poll_once(), 0)
        self.assertEqual(self.poll_requests[-1]["offset"], 41)


if __name__ == "__main__":
    unittest.main()
