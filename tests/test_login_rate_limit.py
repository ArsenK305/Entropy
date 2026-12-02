from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import unittest

from entropy_app.login_rate_limit import LoginAttemptLimiter


class LoginAttemptLimiterTests(unittest.TestCase):
    def test_limits_identity_and_client_independently(self):
        limiter = LoginAttemptLimiter()
        for attempt_number in range(6):
            attempt = limiter.begin_attempt("192.0.2.1", "Kars", now=attempt_number)
            self.assertIsNotNone(attempt)
            attempt.finish("failed", now=attempt_number)

        self.assertIsNone(limiter.begin_attempt("192.0.2.1", "kars", now=6))
        other_identity = limiter.begin_attempt("192.0.2.1", "other", now=6)
        self.assertIsNotNone(other_identity)
        other_identity.finish("cancelled", now=6)

    def test_client_limit_covers_attempts_across_usernames(self):
        limiter = LoginAttemptLimiter()
        for attempt_number in range(30):
            username = f"user-{attempt_number}"
            attempt = limiter.begin_attempt("192.0.2.2", username, now=attempt_number)
            self.assertIsNotNone(attempt)
            attempt.finish("failed", now=attempt_number)

        self.assertIsNone(limiter.begin_attempt("192.0.2.2", "another-user", now=31))
        other_client = limiter.begin_attempt("192.0.2.3", "another-user", now=31)
        self.assertIsNotNone(other_client)
        other_client.finish("cancelled", now=31)

    def test_success_clears_identity_failures_but_keeps_client_budget(self):
        limiter = LoginAttemptLimiter()
        for attempt_number in range(5):
            attempt = limiter.begin_attempt("192.0.2.4", "kars", now=attempt_number)
            self.assertIsNotNone(attempt)
            attempt.finish("failed", now=attempt_number)

        success = limiter.begin_attempt("192.0.2.4", "KARS", now=5)
        self.assertIsNotNone(success)
        success.finish("succeeded", now=5)
        for attempt_number in range(6, 12):
            attempt = limiter.begin_attempt("192.0.2.4", "kars", now=attempt_number)
            self.assertIsNotNone(attempt)
            attempt.finish("failed", now=attempt_number)
        self.assertIsNone(limiter.begin_attempt("192.0.2.4", "kars", now=12))

    def test_concurrent_requests_reserve_capacity_before_password_check(self):
        limiter = LoginAttemptLimiter()
        start = Barrier(24)

        def reserve(_):
            start.wait(timeout=5)
            return limiter.begin_attempt("192.0.2.5", "parallel", now=0)

        with ThreadPoolExecutor(max_workers=24) as executor:
            reservations = list(executor.map(reserve, range(24)))

        accepted = [reservation for reservation in reservations if reservation is not None]
        self.assertEqual(len(accepted), 6)
        for reservation in accepted:
            self.assertTrue(reservation.finish("failed", now=0))
        self.assertIsNone(limiter.begin_attempt("192.0.2.5", "parallel", now=0))

    def test_cancelled_attempt_releases_reservation_without_counting_failure(self):
        limiter = LoginAttemptLimiter()
        cancelled = limiter.begin_attempt("192.0.2.6", "cancelled", now=0)
        self.assertIsNotNone(cancelled)
        self.assertTrue(cancelled.finish("cancelled", now=0))

        for attempt_number in range(1, 7):
            attempt = limiter.begin_attempt("192.0.2.6", "cancelled", now=attempt_number)
            self.assertIsNotNone(attempt)
            attempt.finish("failed", now=attempt_number)
        self.assertIsNone(limiter.begin_attempt("192.0.2.6", "cancelled", now=7))

    def test_reservation_can_only_be_finished_once(self):
        limiter = LoginAttemptLimiter()
        attempt = limiter.begin_attempt("192.0.2.6", "one-shot", now=0)
        self.assertIsNotNone(attempt)

        self.assertTrue(attempt.finish("failed", now=0))
        self.assertFalse(attempt.finish("failed", now=1))
        self.assertEqual(len(limiter._identity_attempts[("192.0.2.6", "one-shot")]), 1)

    def test_stale_keys_are_removed_and_capacity_recovers(self):
        limiter = LoginAttemptLimiter(max_tracked_keys=1, cleanup_interval_seconds=5)
        expired = limiter.begin_attempt("192.0.2.7", "old", now=0)
        self.assertIsNotNone(expired)
        expired.finish("failed", now=0)

        self.assertIsNone(limiter.begin_attempt("192.0.2.8", "new", now=1))
        current = limiter.begin_attempt("192.0.2.8", "new", now=901)
        self.assertIsNotNone(current)
        current.finish("cancelled", now=901)
        self.assertNotIn(("192.0.2.7", "old"), limiter._identity_attempts)
        self.assertNotIn("192.0.2.7", limiter._client_attempts)
        self.assertLessEqual(len(limiter._identity_attempts), 1)
        self.assertLessEqual(len(limiter._client_attempts), 1)


if __name__ == "__main__":
    unittest.main()
