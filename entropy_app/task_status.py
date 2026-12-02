"""Allowed task status transitions shared by persistence workflows."""

TASK_TRANSITIONS = {
    "queued": {"planning", "failed", "interrupted"},
    "planning": {"running", "failed", "interrupted"},
    "running": {"completed", "failed", "interrupted"},
    "delegated": {"running", "completed", "failed", "interrupted"},
    "interrupted": set(),
    "completed": set(),
    "failed": set(),
}
