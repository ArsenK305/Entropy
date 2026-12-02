"""Errors shared by persistence operations with client request keys."""


class IdempotencyConflict(ValueError):
    """A request ID was reused for a different operation or payload."""
