"""Tests for shared host-local workspace-agent construction."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from entropy_app.workspace_agent_composer import WorkspaceEditComposer
from entropy_app.workspace_agent_runtime import (
    DEFAULT_CONTEXT_TOKENS,
    DEFAULT_MODEL,
    build_workspace_agent,
    local_model_target,
    smoke_local_workspace_agent,
)


class WorkspaceAgentRuntimeTests(unittest.TestCase):
    def test_builder_uses_practical_default_context_when_not_overridden(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            agent = build_workspace_agent(
                frozenset({0}),
                workspace_root=Path(temporary_directory),
                environment={},
            )

        self.assertEqual(DEFAULT_CONTEXT_TOKENS, 16_384)
        self.assertEqual(agent._composer._context_tokens, DEFAULT_CONTEXT_TOKENS)

    def test_model_target_uses_local_defaults_and_accepts_overrides(self) -> None:
        self.assertEqual(
            local_model_target({}),
            ("http://127.0.0.1:11434", DEFAULT_MODEL),
        )
        self.assertEqual(
            local_model_target(
                {
                    "ENTROPY_WORKSPACE_AGENT_OLLAMA_URL": "http://127.0.0.1:11435",
                    "ENTROPY_WORKSPACE_AGENT_MODEL": "custom-coder:latest",
                }
            ),
            ("http://127.0.0.1:11435", "custom-coder:latest"),
        )

    def test_builder_uses_shared_allowlist_and_context_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            agent = build_workspace_agent(
                frozenset({0}),
                workspace_root=root,
                environment={
                    "ENTROPY_WORKSPACE_AGENT_MODEL": "custom-coder:latest",
                    "ENTROPY_WORKSPACE_AGENT_CONTEXT_TOKENS": "16384",
                    "ENTROPY_WORKSPACE_AGENT_MAX_OUTPUT_TOKENS": "800",
                },
            )

        self.assertIsInstance(agent._composer, WorkspaceEditComposer)
        self.assertEqual(agent._composer._context_tokens, 16384)
        self.assertEqual(agent._composer._model, "custom-coder:latest")
        self.assertEqual(agent._allowed_chat_ids, frozenset({0}))

    def test_builder_rejects_invalid_context_without_exposing_environment(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            with self.assertRaisesRegex(RuntimeError, "context token limit"):
                build_workspace_agent(
                    frozenset({0}),
                    workspace_root=Path(temporary_directory),
                    environment={
                        "ENTROPY_WORKSPACE_AGENT_CONTEXT_TOKENS": "secret-value",
                    },
                )

    def test_model_smoke_applies_only_the_expected_edit_in_a_temporary_root(self) -> None:
        captured: dict[str, Path] = {}

        class FakeAgent:
            def handle_message(self, chat_id: int, sender_id: int, message: str) -> str:
                if message.startswith("/edit "):
                    return "Предложение 012345abcdef: synthetic smoke edit"
                if message == "/diff":
                    return '-value = "SMOKE_BEFORE"\n+value = "SMOKE_AFTER"'
                if message == "/apply 012345abcdef":
                    sample = captured["root"] / "smoke.py"
                    sample.write_text('value = "SMOKE_AFTER"\n', encoding="utf-8")
                    return "Правка применена к smoke.py."
                raise AssertionError(f"Unexpected smoke command: {message}")

        def build_fake_agent(
            allowed_chat_ids: frozenset[int],
            *,
            workspace_root: Path,
            environment: dict[str, str] | None = None,
        ) -> FakeAgent:
            self.assertEqual(allowed_chat_ids, frozenset({1}))
            self.assertEqual(environment, {"ENTROPY_WORKSPACE_AGENT_MODEL": "test"})
            captured["root"] = workspace_root
            return FakeAgent()

        with patch(
            "entropy_app.workspace_agent_runtime.build_workspace_agent",
            side_effect=build_fake_agent,
        ):
            summary = smoke_local_workspace_agent(
                {"ENTROPY_WORKSPACE_AGENT_MODEL": "test"}
            )

        self.assertIn("временном каталоге", summary)
        self.assertFalse(captured["root"].exists())

    def test_model_smoke_does_not_apply_an_unexpected_diff(self) -> None:
        class FakeAgent:
            apply_called = False

            def handle_message(self, chat_id: int, sender_id: int, message: str) -> str:
                if message.startswith("/edit "):
                    return "Предложение 012345abcdef: synthetic smoke edit"
                if message == "/diff":
                    return "-value = 1\n+value = 2"
                if message.startswith("/apply "):
                    self.apply_called = True
                raise AssertionError(f"Unexpected smoke command: {message}")

        fake_agent = FakeAgent()
        captured_root: list[Path] = []

        def build_fake_agent(*_args, workspace_root: Path, **_kwargs) -> FakeAgent:
            captured_root.append(workspace_root)
            return fake_agent

        with patch(
            "entropy_app.workspace_agent_runtime.build_workspace_agent",
            side_effect=build_fake_agent,
        ):
            with self.assertRaisesRegex(RuntimeError, "ожидаемую замену"):
                smoke_local_workspace_agent({})

        self.assertFalse(fake_agent.apply_called)
        self.assertEqual(len(captured_root), 1)
        self.assertFalse(captured_root[0].exists())


if __name__ == "__main__":
    unittest.main()
