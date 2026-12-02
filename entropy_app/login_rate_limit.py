"""Bounded in-memory rate limiting for authentication attempts."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Hashable
from dataclasses import dataclass
from threading import Lock
from typing import Literal, TypeVar


_Key = TypeVar("_Key", bound=Hashable)
AttemptOutcome = Literal["failed", "succeeded", "cancelled"]


@dataclass(slots=True, eq=False)
class LoginAttempt:
    """A one-shot reservation that counts concurrent authentication work."""

    client_ip: str
    identity: tuple[str, str]
    _limiter: LoginAttemptLimiter
    _finished: bool = False

    def finish(self, outcome: AttemptOutcome, *, now: float | None = None) -> bool:
        return self._limiter.finish_attempt(self, outcome, now=now)


class LoginAttemptLimiter:
    """Track authentication failures with bounded keys and atomic reservations.

    This is process-local protection for the current single-backend deployment.
    A multi-replica deployment needs a shared limiter at the proxy or datastore.
    """

    def __init__(
        self,
        *,
        window_seconds: float = 900,
        identity_limit: int = 6,
        client_limit: int = 30,
        max_tracked_keys: int = 10_000,
        cleanup_interval_seconds: float = 60,
    ) -> None:
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        if identity_limit <= 0 or client_limit <= 0:
            raise ValueError("attempt limits must be positive")
        if max_tracked_keys <= 0 or cleanup_interval_seconds <= 0:
            raise ValueError("key capacity and cleanup interval must be positive")
        self.window_seconds = window_seconds
        self.identity_limit = identity_limit
        self.client_limit = client_limit
        self.max_tracked_keys = max_tracked_keys
        self.cleanup_interval_seconds = cleanup_interval_seconds
        self._identity_attempts: dict[tuple[str, str], deque[float]] = {}
        self._client_attempts: dict[str, deque[float]] = {}
        self._pending_identities: dict[tuple[str, str], int] = {}
        self._pending_clients: dict[str, int] = {}
        self._last_cleanup_at: float | None = None
        self._lock = Lock()

    def begin_attempt(self, client_ip: str, username: str, *, now: float | None = None) -> LoginAttempt | None:
        """Reserve both per-identity and per-client capacity atomically."""
        moment = time.monotonic() if now is None else now
        identity = (client_ip, self._normalize_username(username))
        with self._lock:
            self._cleanup_if_due(moment)
            identity_attempts = self._prune_key(
                self._identity_attempts,
                identity,
                moment,
                preserve_empty=self._pending_identities.get(identity, 0) > 0,
            )
            client_attempts = self._prune_key(
                self._client_attempts,
                client_ip,
                moment,
                preserve_empty=self._pending_clients.get(client_ip, 0) > 0,
            )

            # Fail closed for new keys when capacity is exhausted. Existing
            # tracked accounts can still use their entry until its failures expire.
            if identity not in self._identity_attempts and len(self._identity_attempts) >= self.max_tracked_keys:
                return None
            if client_ip not in self._client_attempts and len(self._client_attempts) >= self.max_tracked_keys:
                return None
            if len(identity_attempts) + self._pending_identities.get(identity, 0) >= self.identity_limit:
                return None
            if len(client_attempts) + self._pending_clients.get(client_ip, 0) >= self.client_limit:
                return None

            self._identity_attempts.setdefault(identity, deque())
            self._client_attempts.setdefault(client_ip, deque())
            self._pending_identities[identity] = self._pending_identities.get(identity, 0) + 1
            self._pending_clients[client_ip] = self._pending_clients.get(client_ip, 0) + 1
            return LoginAttempt(client_ip=client_ip, identity=identity, _limiter=self)

    def finish_attempt(
        self,
        attempt: LoginAttempt,
        outcome: AttemptOutcome,
        *,
        now: float | None = None,
    ) -> bool:
        """Release a reservation and record only failed credentials."""
        if attempt._limiter is not self or attempt._finished:
            return False
        moment = time.monotonic() if now is None else now
        with self._lock:
            if attempt._limiter is not self or attempt._finished:
                return False
            attempt._finished = True
            self._decrement(self._pending_identities, attempt.identity)
            self._decrement(self._pending_clients, attempt.client_ip)

            identity_attempts = self._prune_key(
                self._identity_attempts,
                attempt.identity,
                moment,
                preserve_empty=True,
            )
            client_attempts = self._prune_key(
                self._client_attempts,
                attempt.client_ip,
                moment,
                preserve_empty=True,
            )
            if outcome == "failed":
                identity_attempts.append(moment)
                client_attempts.append(moment)
            elif outcome == "succeeded":
                # Match the existing behavior: success clears failures for this
                # login name, while the client-wide failure budget remains.
                identity_attempts.clear()

            self._discard_empty_bucket(
                self._identity_attempts,
                attempt.identity,
                keep=self._pending_identities.get(attempt.identity, 0) > 0,
            )
            self._discard_empty_bucket(
                self._client_attempts,
                attempt.client_ip,
                keep=self._pending_clients.get(attempt.client_ip, 0) > 0,
            )
            return True

    def _cleanup_if_due(self, now: float) -> None:
        if (
            self._last_cleanup_at is not None
            and now - self._last_cleanup_at < self.cleanup_interval_seconds
        ):
            return
        self._last_cleanup_at = now
        for key in list(self._identity_attempts):
            self._prune_key(
                self._identity_attempts,
                key,
                now,
                preserve_empty=self._pending_identities.get(key, 0) > 0,
            )
        for key in list(self._client_attempts):
            self._prune_key(
                self._client_attempts,
                key,
                now,
                preserve_empty=self._pending_clients.get(key, 0) > 0,
            )

    def _prune_key(
        self,
        buckets: dict[_Key, deque[float]],
        key: _Key,
        now: float,
        *,
        preserve_empty: bool = False,
    ) -> deque[float]:
        attempts = buckets.get(key)
        if attempts is None:
            return deque()
        cutoff = now - self.window_seconds
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()
        if not attempts and not preserve_empty:
            buckets.pop(key, None)
            return deque()
        return attempts

    @staticmethod
    def _decrement(counts: dict[_Key, int], key: _Key) -> None:
        remaining = counts.get(key, 0) - 1
        if remaining > 0:
            counts[key] = remaining
        else:
            counts.pop(key, None)

    @staticmethod
    def _discard_empty_bucket(
        buckets: dict[_Key, deque[float]],
        key: _Key,
        *,
        keep: bool,
    ) -> None:
        attempts = buckets.get(key)
        if attempts is not None and not attempts and not keep:
            buckets.pop(key, None)

    @staticmethod
    def _normalize_username(username: str) -> str:
        return username.strip().lower()[:32]
