"""Shared limits for model-backed agent responses."""

from __future__ import annotations

from typing import Protocol


MIN_OUTPUT_TOKEN_LIMIT = 300


class ChatAgentLimits(Protocol):
    """Configured output ceilings exposed by the active agent provider."""

    entropy_output_tokens: int
    veltrics_output_tokens: int
    psyche_output_tokens: int


def requested_output_limit(value: object, hard_cap: int) -> int:
    """Clamp a per-request token limit to the configured provider ceiling."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError("Token limits must be integers.")
    limit = int(value)
    minimum = min(MIN_OUTPUT_TOKEN_LIMIT, hard_cap)
    return min(max(limit, minimum), hard_cap)
