"""Single-instance checks for the private Telegram workspace-agent poller."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from entropy_app.workspace_agent_telegram import _single_telegram_polling_instance


class TelegramPollingLockTests(unittest.TestCase):
    def test_only_one_process_can_poll_the_same_bot(self) -> None:
        token = "synthetic-private-bot-token-for-lock-test"
        child_script = """
import sys
from pathlib import Path
from entropy_app.workspace_agent_errors import WorkspaceAgentError
from entropy_app.workspace_agent_telegram import _single_telegram_polling_instance

try:
    with _single_telegram_polling_instance(sys.argv[1], lock_directory=Path(sys.argv[2])):
        print('ACQUIRED')
except WorkspaceAgentError:
    print('BLOCKED')
"""
        with tempfile.TemporaryDirectory() as directory:
            lock_directory = Path(directory)
            with _single_telegram_polling_instance(
                token, lock_directory=lock_directory
            ):
                result = subprocess.run(
                    [sys.executable, "-c", child_script, token, str(lock_directory)],
                    capture_output=True,
                    check=True,
                    cwd=Path(__file__).resolve().parents[1],
                    text=True,
                )
                self.assertEqual(result.stdout.strip(), "BLOCKED")
                lock_files = tuple(lock_directory.iterdir())
                lock_names = " ".join(path.name for path in lock_files)
                self.assertNotIn(token, lock_names)

            self.assertTrue(
                all(token.encode() not in path.read_bytes() for path in lock_files)
            )
            with _single_telegram_polling_instance(
                token, lock_directory=lock_directory
            ):
                pass

    def test_different_bots_use_independent_locks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            lock_directory = Path(directory)
            with _single_telegram_polling_instance(
                "synthetic-bot-one", lock_directory=lock_directory
            ):
                with _single_telegram_polling_instance(
                    "synthetic-bot-two", lock_directory=lock_directory
                ):
                    self.assertEqual(len(list(lock_directory.glob("*.lock"))), 2)


if __name__ == "__main__":
    unittest.main()
