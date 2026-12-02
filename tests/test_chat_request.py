"""Contract tests for pure chat request parsing and identity construction."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from entropy_app.chat_request import ChatRequestValidationError, parse_chat_request


AGENTS = SimpleNamespace(
    entropy_output_tokens=1200,
    veltrics_output_tokens=800,
    psyche_output_tokens=600,
)
CAREER_CONVERSATION_ID = "entropy-career-workspace"


class ChatRequestParsingTests(unittest.TestCase):
    def parse(self, payload: object):
        return parse_chat_request(payload, AGENTS, CAREER_CONVERSATION_ID)

    def assert_invalid(self, payload: object, status: int = 400) -> None:
        with self.assertRaises(ChatRequestValidationError) as raised:
            self.parse(payload)
        self.assertEqual(raised.exception.status, status)

    def test_general_request_normalizes_workspace_and_clamps_token_limits(self) -> None:
        request = self.parse({
            "message": "  Продолжи проект  ",
            "workspace": " GENERAL ",
            "output_token_limits": {
                "entropy": 9999,
                "veltrics": 16,
                "psyche": 1,
            },
        })

        self.assertEqual(request.message, "Продолжи проект")
        self.assertEqual(request.workspace, "general")
        self.assertEqual(request.entropy_output_tokens, 1200)
        self.assertEqual(request.veltrics_output_tokens, 300)
        self.assertEqual(request.psyche_output_tokens, 300)
        self.assertEqual(request.job_identity["workspace"], "general")
        self.assertEqual(
            request.job_identity["output_token_limits"],
            {"entropy": 1200, "veltrics": 300, "psyche": 300},
        )

    def test_request_id_produces_stable_conversation_identity(self) -> None:
        request_id = "11111111-1111-4111-8111-111111111111"
        first = self.parse({"message": "Hello", "request_id": request_id})
        retry = self.parse({"message": "Hello", "request_id": request_id})

        self.assertEqual(first.client_request_id, request_id)
        self.assertEqual(first.conversation_id, retry.conversation_id)

    def test_timezone_offset_is_optional_bounded_and_part_of_retry_identity(self) -> None:
        self.assertIsNone(self.parse({"message": "Hello"}).timezone_offset_minutes)
        for offset in (None, -840, -300, 0, 480, 840):
            with self.subTest(offset=offset):
                request = self.parse({"message": "Hello", "timezone_offset_minutes": offset})
                self.assertEqual(request.timezone_offset_minutes, offset)
                self.assertEqual(request.job_identity["timezone_offset_minutes"], offset)
        for offset in (True, False, -841, 841, 1.5, "-300", [], {}):
            with self.subTest(invalid_offset=offset):
                self.assert_invalid({"message": "Hello", "timezone_offset_minutes": offset})

    def test_career_request_requires_a_career_conversation_id(self) -> None:
        request = self.parse({
            "message": "Разбери вакансию",
            "workspace": "career",
            "conversation_id": CAREER_CONVERSATION_ID,
        })

        self.assertEqual(request.workspace, "career")
        self.assertEqual(request.conversation_id, CAREER_CONVERSATION_ID)
        self.assert_invalid({"message": "Разбери вакансию", "workspace": "career"})
        dynamic_id = "entropy-career-123e4567-e89b-42d3-a456-426614174000"
        self.assertEqual(
            self.parse({
                "message": "Разбери вакансию",
                "workspace": "career",
                "conversation_id": dynamic_id,
            }).conversation_id,
            dynamic_id,
        )
        self.assert_invalid({
            "message": "Разбери вакансию",
            "workspace": "career",
            "conversation_id": "another-conversation",
        })

    def test_rejects_malformed_request_shapes_and_limits(self) -> None:
        self.assert_invalid(None)
        self.assert_invalid({"message": 12})
        self.assert_invalid({"message": "   "})
        self.assert_invalid({"message": "Hello", "workspace": "unknown"})
        self.assert_invalid({"message": "x" * 8001}, status=413)
        self.assert_invalid({"message": "Hello", "request_id": "not-a-uuid"})
        self.assert_invalid({"message": "Hello", "output_token_limits": []})
        self.assert_invalid({
            "message": "Hello",
            "output_token_limits": {"entropy": True},
        })
        self.assert_invalid({"message": "Hello", "follow_up_task_id": "x" * 65})


if __name__ == "__main__":
    unittest.main()
