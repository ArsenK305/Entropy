"""Errors shared by workspace-agent adapters and proposal workflow."""

from __future__ import annotations


class WorkspaceAgentError(RuntimeError):
    """A safe, user-facing workspace-agent failure."""


class WorkspaceAgentCancelled(WorkspaceAgentError):
    """Raised when the user cancels a proposal before it is prepared."""
