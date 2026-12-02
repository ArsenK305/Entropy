"""Tests for optional loopback-only metadata reporting to Argus."""

from __future__ import annotations

import json
import unittest
from urllib.error import URLError
from unittest.mock import patch

from entropy_app.workspace_agent_events import (
    EVENT_PATH,
    EVENT_TOKEN_ENV,
    EVENT_URL_ENV,
    WorkspaceAgentEventError,
    WorkspaceAgentEventReporter,
    event_reporter_from_environment,
)


class _Response:
    status = 201

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class WorkspaceAgentEventTests(unittest.TestCase):
    def test_reporting_is_disabled_when_both_values_are_empty(self) -> None:
        self.assertIsNone(event_reporter_from_environment({}))

    def test_url_and_token_must_be_configured_together(self) -> None:
        with self.assertRaisesRegex(WorkspaceAgentEventError, "configured together"):
            event_reporter_from_environment({EVENT_URL_ENV: "http://127.0.0.1:8765" + EVENT_PATH})

    def test_event_token_cannot_be_reused_for_other_integrations(self) -> None:
        token = "a" * 40
        for key in (
            "ENTROPY_N8N_EVENT_TOKEN",
            "ENTROPY_RAG_WEBHOOK_TOKEN",
            "TELEGRAM_BOT_TOKEN",
            "ENTROPY_WORKSPACE_AGENT_TELEGRAM_TOKEN",
        ):
            with self.subTest(key=key), self.assertRaisesRegex(
                WorkspaceAgentEventError, "must be different"
            ):
                event_reporter_from_environment(
                    {
                        EVENT_URL_ENV: "http://127.0.0.1:8765" + EVENT_PATH,
                        EVENT_TOKEN_ENV: token,
                        key: token,
                    }
                )

    def test_reporter_accepts_only_the_exact_loopback_http_endpoint(self) -> None:
        for target in (
            "https://entropy.example" + EVENT_PATH,
            "http://192.0.2.1:8765" + EVENT_PATH,
            "http://127.0.0.1:8765/api/observability/events",
            "http://127.0.0.1:8765" + EVENT_PATH + "?forward=1",
            " http://127.0.0.1:8765" + EVENT_PATH,
            "http://127.0.0.1:8765" + EVENT_PATH + "\n",
        ):
            with self.subTest(target=target), self.assertRaises(WorkspaceAgentEventError):
                WorkspaceAgentEventReporter(target, "a" * 40)

    def test_reporter_posts_only_fixed_prompt_free_metadata(self) -> None:
        reporter = WorkspaceAgentEventReporter(
            "http://127.0.0.1:8786" + EVENT_PATH,
            "a" * 40,
        )
        with patch(
            "entropy_app.workspace_agent_events.open_loopback_without_redirects",
            return_value=_Response(),
        ) as open_request:
            delivered = reporter(
                "b" * 32, "workspace_agent.task.started", "task"
            )

        self.assertTrue(delivered)
        request = open_request.call_args.args[0]
        payload = json.loads(request.data.decode("ascii"))
        self.assertEqual(
            set(payload), {"correlation_id", "event_id", "event_type", "command"}
        )
        self.assertEqual(payload["correlation_id"], "b" * 32)
        self.assertEqual(request.get_header("X-entropy-workspace-agent-token"), "a" * 40)
        self.assertEqual(open_request.call_args.kwargs["timeout"], 0.75)

    def test_delivery_failure_is_best_effort(self) -> None:
        reporter = WorkspaceAgentEventReporter(
            "http://127.0.0.1:8765" + EVENT_PATH,
            "a" * 40,
        )
        with patch(
            "entropy_app.workspace_agent_events.open_loopback_without_redirects",
            side_effect=URLError("unavailable"),
        ):
            self.assertFalse(
                reporter("b" * 32, "workspace_agent.task.started", "task")
            )

    def test_token_must_be_a_long_url_safe_value(self) -> None:
        with self.assertRaisesRegex(WorkspaceAgentEventError, EVENT_TOKEN_ENV):
            WorkspaceAgentEventReporter(
                "http://127.0.0.1:8765" + EVENT_PATH,
                "short",
            )


if __name__ == "__main__":
    unittest.main()
