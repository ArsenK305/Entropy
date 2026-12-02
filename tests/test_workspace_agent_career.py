import json
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event

from entropy_app.workspace_agent_career import (
    WorkspaceCareerChatBridge,
    WorkspaceCareerWaitCancelled,
)
from entropy_app.workspace_agent_errors import WorkspaceAgentError


class _CareerApiState:
    def __init__(self):
        self.post_payload = None
        self.get_count = 0
        self.reply = "Разбор вакансии готов."
        self.statuses = ["thinking", "completed"]
        self.cancel_on_submit: Event | None = None


class WorkspaceAgentCareerBridgeTests(unittest.TestCase):
    def setUp(self):
        self.state = _CareerApiState()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def _send(self, payload, status=200):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                self.server.state.post_payload = json.loads(self.rfile.read(length))
                if self.server.state.cancel_on_submit is not None:
                    self.server.state.cancel_on_submit.set()
                self._send(
                    {
                        "conversation_id": self.server.state.post_payload[
                            "conversation_id"
                        ],
                        "turn_id": str(uuid.UUID(int=1)),
                    },
                    status=202,
                )

            def do_GET(self):
                self.server.state.get_count += 1
                index = min(
                    self.server.state.get_count - 1,
                    len(self.server.state.statuses) - 1,
                )
                status = self.server.state.statuses[index]
                self._send(
                    {
                        "turn_id": str(uuid.UUID(int=1)),
                        "conversation_id": self.server.state.post_payload[
                            "conversation_id"
                        ],
                        "status": status,
                        "reply": self.server.state.reply if status == "completed" else None,
                    }
                )

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.state = self.state
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, timeout=2)
        self.addCleanup(self.server.shutdown)
        self.bridge = WorkspaceCareerChatBridge(
            f"http://127.0.0.1:{self.server.server_port}",
            response_timeout_seconds=30,
            poll_interval_seconds=0.05,
        )

    def test_submits_career_turn_to_local_backend_and_returns_saved_reply(self):
        reply = self.bridge.ask(
            12345,
            99,
            "/career Backend Python вакансии",
            Event(),
        )

        payload = self.state.post_payload
        self.assertEqual(reply, "Разбор вакансии готов.")
        self.assertEqual(payload["message"], "Backend Python вакансии")
        self.assertEqual(payload["workspace"], "career")
        self.assertTrue(payload["conversation_id"].startswith("entropy-career-"))
        self.assertEqual(str(uuid.UUID(payload["request_id"])), payload["request_id"])
        self.assertEqual(self.state.get_count, 2)

    def test_update_retry_uses_the_same_request_and_conversation_ids(self):
        first_conversation = self.bridge._conversation_id(12345)
        first_request = self.bridge._request_id(12345, 99)

        self.assertEqual(first_conversation, self.bridge._conversation_id(12345))
        self.assertEqual(first_request, self.bridge._request_id(12345, 99))
        self.assertNotEqual(first_request, self.bridge._request_id(12345, 100))

    def test_plain_telegram_text_is_forwarded_to_career_without_a_command_prefix(self):
        reply = self.bridge.ask(12345, 100, "Привет, Entropy", Event())

        self.assertEqual(reply, "Разбор вакансии готов.")
        self.assertEqual(self.state.post_payload["message"], "Привет, Entropy")

    def test_cancel_stops_waiting_after_turn_is_accepted(self):
        event = Event()
        self.state.cancel_on_submit = event

        with self.assertRaises(WorkspaceCareerWaitCancelled):
            self.bridge.ask(12345, 99, "/career Разбери вакансию", event)

        self.assertIsNotNone(self.state.post_payload)
        self.assertEqual(self.state.get_count, 0)

    def test_timeout_suggests_checking_shared_web_conversation(self):
        self.state.statuses = ["thinking"]
        self.bridge._response_timeout_seconds = 0

        with self.assertRaisesRegex(
            WorkspaceAgentError,
            "не отправляй тот же текст повторно",
        ):
            self.bridge.ask(12345, 99, "/career Разбери вакансию", Event())

    def test_career_command_requires_a_question(self):
        with self.assertRaisesRegex(WorkspaceAgentError, "после /career"):
            self.bridge.ask(12345, 99, "/career", Event())

    def test_api_url_must_be_plain_loopback_without_path_or_credentials(self):
        for url in (
            "https://127.0.0.1:8765",
            "http://example.com:8765",
            "http://127.0.0.1:8765/proxy",
            "http://user:secret@127.0.0.1:8765",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                WorkspaceCareerChatBridge(url)


if __name__ == "__main__":
    unittest.main()
