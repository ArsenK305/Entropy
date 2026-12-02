"""Tests for local-console input mapping and proposal exit safeguards."""

from __future__ import annotations

import unittest
from collections.abc import Iterable
from unittest.mock import patch

from entropy_app.workspace_agent_cli import (
    LOCAL_SESSION_ID,
    _prepare_message,
    main,
    run_local_console,
)


class FakeAgent:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.pending_id: str | None = None

    def handle_message(self, chat_id: int, sender_id: int, message: str) -> str:
        self.messages.append(message)
        if message in {"/help", "/start"}:
            return "help"
        if message.startswith(("/edit", "/create", "/task")):
            self.pending_id = "abc123"
            return "Предложение abc123"
        if message == "/discard":
            self.pending_id = None
            return "Предложение удалено."
        if message == "/apply abc123":
            self.pending_id = None
            return "Файл изменён."
        return f"ответ: {message}"

    def pending_proposal_id(self, chat_id: int) -> str | None:
        return self.pending_id


class ApplyInterruptAgent(FakeAgent):
    def handle_message(self, chat_id: int, sender_id: int, message: str) -> str:
        if message.startswith("/apply"):
            raise KeyboardInterrupt
        return super().handle_message(chat_id, sender_id, message)


class InputQueue:
    def __init__(self, lines: Iterable[str]) -> None:
        self._lines = iter(lines)

    def __call__(self, prompt: str) -> str:
        try:
            return next(self._lines)
        except StopIteration as exc:
            raise EOFError from exc


class InterruptingInput:
    def __init__(self, lines: Iterable[str]) -> None:
        self._lines = iter(lines)

    def __call__(self, prompt: str) -> str:
        try:
            value = next(self._lines)
        except StopIteration as exc:
            raise KeyboardInterrupt from exc
        if isinstance(value, BaseException):
            raise value
        return value


class WorkspaceAgentCliTests(unittest.TestCase):
    def test_edit_command_collects_path_and_multiline_description(self) -> None:
        output: list[str] = []
        message = _prepare_message(
            "/edit",
            InputQueue(["README.md", "Clarify local startup", "Add the port map", "."]),
            output.append,
        )

        self.assertEqual(
            message,
            "/edit\nREADME.md\nClarify local startup\nAdd the port map",
        )
        self.assertIn("Опиши правку", output[0])

    def test_exit_is_blocked_until_pending_proposal_is_applied_or_discarded(self) -> None:
        agent = FakeAgent()
        output: list[str] = []
        result = run_local_console(
            agent,
            input_fn=InputQueue(["/task Improve the README", "/exit", "/discard", "/exit"]),
            output_fn=output.append,
        )

        self.assertEqual(result, 0)
        self.assertEqual(agent.messages[-1], "/discard")
        self.assertTrue(any("Сначала примени правку" in line for line in output))
        self.assertTrue(any("Предложение удалено" in line for line in output))
        self.assertIn("Локальная консоль остановлена.", output)

    def test_multiline_task_is_forwarded_as_one_agent_request(self) -> None:
        agent = FakeAgent()
        output: list[str] = []
        run_local_console(
            agent,
            input_fn=InputQueue(
                ["/task", "Add clear operator instructions", "Keep commands safe", ".", "/discard", "/exit"]
            ),
            output_fn=output.append,
        )

        self.assertIn(
            "/task Add clear operator instructions\nKeep commands safe",
            agent.messages,
        )
        self.assertLess(
            output.index("Запрашиваю локальную модель; файл пока не изменяется."),
            output.index("Предложение abc123"),
        )

    def test_eof_reports_that_pending_proposal_was_not_applied(self) -> None:
        agent = FakeAgent()
        output: list[str] = []
        run_local_console(
            agent,
            input_fn=InputQueue(["/task Prepare a harmless proposal"]),
            output_fn=output.append,
        )

        self.assertTrue(any("не применена" in line for line in output))
        self.assertIsNotNone(agent.pending_id)

    def test_interrupt_during_multiline_input_warns_about_pending_diff(self) -> None:
        agent = FakeAgent()
        output: list[str] = []
        result = run_local_console(
            agent,
            input_fn=InterruptingInput(
                ["/task Make a proposal", "/edit", "README.md", KeyboardInterrupt()]
            ),
            output_fn=output.append,
        )

        self.assertEqual(result, 130)
        self.assertTrue(any("не применена" in line for line in output))

    def test_interrupt_during_apply_does_not_claim_the_file_is_unchanged(self) -> None:
        agent = ApplyInterruptAgent()
        agent.pending_id = "abc123"
        output: list[str] = []
        run_local_console(
            agent,
            input_fn=InputQueue(["/apply abc123", "/discard", "/exit"]),
            output_fn=output.append,
        )

        interrupted_reply = next(line for line in output if "Прерывание во время" in line)
        self.assertIn("Файл мог уже измениться", interrupted_reply)
        self.assertNotIn("файл не изменился", interrupted_reply.casefold())

    def test_local_entry_point_does_not_require_telegram_configuration(self) -> None:
        agent = FakeAgent()
        with (
            patch.dict("os.environ", {}, clear=True),
            patch("entropy_app.workspace_agent_cli.load_env_file"),
            patch(
                "entropy_app.workspace_agent_cli.local_model_target",
                return_value=("http://127.0.0.1:11434", "test-model"),
            ),
            patch(
                "entropy_app.workspace_agent_cli.check_local_ollama_model",
                return_value=(True, ("test-model",)),
            ),
            patch(
                "entropy_app.workspace_agent_cli.build_workspace_agent",
                return_value=agent,
            ) as build_agent,
            patch(
                "entropy_app.workspace_agent_cli.run_local_console",
                return_value=0,
            ) as run_console,
        ):
            result = main()

        self.assertEqual(result, 0)
        build_agent.assert_called_once()
        self.assertEqual(build_agent.call_args.args[0], frozenset({LOCAL_SESSION_ID}))
        run_console.assert_called_once_with(agent)


if __name__ == "__main__":
    unittest.main()
