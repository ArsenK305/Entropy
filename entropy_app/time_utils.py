"""Shared timestamp helpers for persisted UTC event times."""

from __future__ import annotations

from datetime import datetime, timezone


def now() -> str:
    """Return a lexically sortable, timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")
