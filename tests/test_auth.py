from __future__ import annotations

import unittest
from unittest.mock import patch

from sqlalchemy import text

from entropy_app.auth import AuthError, AuthService, hash_password, verify_password
from entropy_app.database import create_database_engine
from tests.database_support import copy_migrated_database, temporary_test_directory


class AuthServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = temporary_test_directory("auth-service-")
        self.database_path = copy_migrated_database(self.temp_dir.name, "users.db")
        self.engine = create_database_engine(f"sqlite:///{self.database_path.as_posix()}")
        self.auth = AuthService(self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_password_hash_is_salted_and_verifiable(self):
        first = hash_password("a sufficiently long passphrase")
        second = hash_password("a sufficiently long passphrase")
        self.assertNotEqual(first, second)
        self.assertTrue(verify_password("a sufficiently long passphrase", first))
        self.assertFalse(verify_password("different passphrase", first))

    def test_login_creates_an_opaque_session_and_logout_revokes_it(self):
        created = self.auth.create_user("Painter.One", "correct horse battery", ["angel_paint"])
        login = self.auth.login("PAINTER.ONE", "correct horse battery")
        self.assertIsNotNone(login)
        token, user = login
        self.assertNotEqual(token, user["id"])
        self.assertEqual(user["skills"], ["angel_paint"])
        self.assertEqual(self.auth.session(token), created)
        self.auth.logout(token)
        self.assertIsNone(self.auth.session(token))

    def test_username_is_unique_without_case_sensitivity(self):
        self.auth.create_user("Painter.One", "correct horse battery", [])
        with self.assertRaisesRegex(AuthError, "уже существует"):
            self.auth.create_user("PAINTER.ONE", "another long passphrase", [])

    def test_email_address_can_be_used_as_a_case_insensitive_login(self):
        created = self.auth.create_user(
            "artist@example.com", "sample-user-password-for-tests", ["angel_paint"]
        )
        login = self.auth.login("ARTIST@EXAMPLE.COM", "sample-user-password-for-tests")

        self.assertIsNotNone(login)
        self.assertEqual(login[1]["id"], created["id"])
        self.assertEqual(login[1]["username"], "artist@example.com")

    def test_skills_are_validated_and_admin_assignments_cannot_be_reduced(self):
        admin = self.auth.create_user("admin", "correct horse battery", [], is_admin=True)
        user = self.auth.create_user("artist", "another long passphrase", ["angel_paint"])
        listed_users = {item["username"]: item for item in self.auth.list_users()}
        self.assertEqual(listed_users["artist"]["skills"], ["angel_paint"])
        self.assertIn("career", listed_users["admin"]["skills"])
        with self.assertRaisesRegex(AuthError, "неизвестный модуль"):
            self.auth.update_skills(user["id"], ["shell"])
        with self.assertRaisesRegex(AuthError, "отдельному аккаунту"):
            self.auth.update_skills(user["id"], ["career"])
        with self.assertRaisesRegex(AuthError, "администратора"):
            self.auth.update_skills(admin["id"], ["angel_paint"])
        self.auth.update_skills(user["id"], ["angel_paint"])
        found = next(item for item in self.auth.list_users() if item["id"] == user["id"])
        self.assertEqual(found["skills"], ["angel_paint"])

    def test_password_and_username_validation(self):
        with self.assertRaises(AuthError):
            self.auth.create_user("xy", "short", [])
        with self.assertRaises(AuthError):
            self.auth.create_user("../admin", "a sufficiently long passphrase", [])
        with self.assertRaises(AuthError):
            self.auth.create_user("not-an-email@", "a sufficiently long passphrase", [])

    def test_password_reset_changes_password_and_revokes_every_existing_session(self):
        created = self.auth.create_user(
            "reset.user", "original passphrase for account", ["angel_paint"]
        )
        first_login = self.auth.login("reset.user", "original passphrase for account")
        second_login = self.auth.login("RESET.USER", "original passphrase for account")
        self.assertIsNotNone(first_login)
        self.assertIsNotNone(second_login)

        first_token, _ = first_login
        second_token, _ = second_login
        self.assertIsNotNone(self.auth.session(first_token))
        self.assertIsNotNone(self.auth.session(second_token))

        self.auth.reset_password("RESET.USER", "replacement passphrase for account")

        self.assertIsNone(self.auth.session(first_token))
        self.assertIsNone(self.auth.session(second_token))
        self.assertIsNone(self.auth.login("reset.user", "original passphrase for account"))
        replacement_login = self.auth.login(
            "reset.user", "replacement passphrase for account"
        )
        self.assertIsNotNone(replacement_login)
        self.assertEqual(replacement_login[1]["id"], created["id"])
        self.assertEqual(replacement_login[1]["skills"], ["angel_paint"])

    def test_account_password_change_verifies_current_password_and_revokes_sessions(self):
        user = self.auth.create_user(
            "change.user", "original passphrase for account", ["angel_paint"]
        )
        first_login = self.auth.login("change.user", "original passphrase for account")
        second_login = self.auth.login("change.user", "original passphrase for account")
        self.assertIsNotNone(first_login)
        self.assertIsNotNone(second_login)
        first_token, _ = first_login
        second_token, _ = second_login

        changed = self.auth.change_password(
            user["id"],
            "original passphrase for account",
            "replacement passphrase for account",
        )

        self.assertTrue(changed)
        self.assertIsNone(self.auth.session(first_token))
        self.assertIsNone(self.auth.session(second_token))
        self.assertIsNone(
            self.auth.login("change.user", "original passphrase for account")
        )
        replacement_login = self.auth.login(
            "change.user", "replacement passphrase for account"
        )
        self.assertIsNotNone(replacement_login)
        self.assertEqual(replacement_login[1]["id"], user["id"])
        self.assertEqual(replacement_login[1]["skills"], ["angel_paint"])

    def test_account_password_change_rejects_wrong_current_password_without_revoking_session(self):
        user = self.auth.create_user(
            "change.user", "original passphrase for account", ["angel_paint"]
        )
        login = self.auth.login("change.user", "original passphrase for account")
        self.assertIsNotNone(login)
        token, _ = login

        changed = self.auth.change_password(
            user["id"], "incorrect old passphrase", "replacement passphrase for account"
        )

        self.assertFalse(changed)
        self.assertIsNotNone(self.auth.session(token))
        self.assertIsNotNone(
            self.auth.login("change.user", "original passphrase for account")
        )
        self.assertIsNone(
            self.auth.login("change.user", "replacement passphrase for account")
        )

    def test_account_password_change_validates_new_password(self):
        user = self.auth.create_user("change.user", "original passphrase for account", [])

        with self.assertRaises(AuthError):
            self.auth.change_password(
                user["id"], "original passphrase for account", "too short"
            )

    def test_password_reset_rejects_invalid_or_inactive_users_without_changing_password(self):
        created = self.auth.create_user("reset.user", "original passphrase for account", [])

        with self.assertRaisesRegex(AuthError, "не найден"):
            self.auth.reset_password("missing.user", "replacement passphrase for account")
        with self.assertRaises(AuthError):
            self.auth.reset_password("reset.user", "short")

        with self.engine.begin() as db:
            db.execute(
                text("UPDATE users SET enabled=FALSE WHERE id=:id"),
                {"id": created["id"]},
            )
        with self.assertRaisesRegex(AuthError, "не найден"):
            self.auth.reset_password("reset.user", "replacement passphrase for account")
        with self.engine.begin() as db:
            db.execute(
                text("UPDATE users SET enabled=TRUE WHERE id=:id"),
                {"id": created["id"]},
            )

        self.assertIsNotNone(
            self.auth.login("reset.user", "original passphrase for account")
        )

    def test_password_reset_between_verification_and_session_insert_cannot_resurrect_login(self):
        self.auth.create_user("reset.race", "original passphrase for account", [])
        original_verifier = verify_password

        def reset_after_valid_password(password: str, encoded: str) -> bool:
            verified = original_verifier(password, encoded)
            self.auth.reset_password(
                "reset.race", "replacement passphrase for account"
            )
            return verified

        with patch("entropy_app.auth.verify_password", side_effect=reset_after_valid_password):
            stale_login = self.auth.login("reset.race", "original passphrase for account")

        self.assertIsNone(stale_login)
        self.assertIsNone(
            self.auth.login("reset.race", "original passphrase for account")
        )
        self.assertIsNotNone(
            self.auth.login("reset.race", "replacement passphrase for account")
        )


if __name__ == "__main__":
    unittest.main()
