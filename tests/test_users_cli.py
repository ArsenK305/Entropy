from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from entropy_app.users import reset_password


class UserCliTests(unittest.TestCase):
    def test_password_reset_prompts_twice_and_never_prints_password(self):
        engine = Mock()
        service = Mock()
        output = io.StringIO()

        with (
            patch("entropy_app.users.create_database_engine", return_value=engine),
            patch("entropy_app.users.AuthService", return_value=service),
            patch("builtins.input", return_value=" reset.user "),
            patch(
                "entropy_app.users.getpass.getpass",
                side_effect=["replacement passphrase", "replacement passphrase"],
            ),
            redirect_stdout(output),
        ):
            result = reset_password()

        self.assertEqual(result, 0)
        service.reset_password.assert_called_once_with(
            "reset.user", "replacement passphrase"
        )
        engine.dispose.assert_called_once_with()
        self.assertIn("отозваны", output.getvalue())
        self.assertNotIn("replacement passphrase", output.getvalue())

    def test_password_reset_mismatch_does_not_change_account(self):
        engine = Mock()
        service = Mock()
        output = io.StringIO()

        with (
            patch("entropy_app.users.create_database_engine", return_value=engine),
            patch("entropy_app.users.AuthService", return_value=service),
            patch("builtins.input", return_value="reset.user"),
            patch(
                "entropy_app.users.getpass.getpass",
                side_effect=["replacement passphrase", "different passphrase"],
            ),
            redirect_stdout(output),
        ):
            result = reset_password()

        self.assertEqual(result, 2)
        service.reset_password.assert_not_called()
        engine.dispose.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
