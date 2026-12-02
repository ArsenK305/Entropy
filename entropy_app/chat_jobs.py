"""Recovery and dispatch for durable chat-turn jobs."""

from __future__ import annotations

import json
from concurrent.futures import Executor
from typing import Callable

from entropy_app.agent_limits import ChatAgentLimits, requested_output_limit
from entropy_app.chat_request import validate_timezone_offset_minutes
from entropy_app.store import Store


def chat_runtime_identity(agents: ChatAgentLimits) -> dict[str, str | None]:
    """Identify the model configuration that owns a persisted queued job."""
    return {
        "mode": getattr(agents, "mode", None),
        "entropy_model": getattr(agents, "model", None),
        "veltrics_model": getattr(agents, "veltrics_model", None),
        "reasoning_effort": getattr(agents, "reasoning_effort", None),
    }


def dispatch_queued_chat_turn_jobs(
    store: Store,
    agents: ChatAgentLimits,
    workers: Executor,
    run_chat_turn: Callable[..., None],
    claim_turn: Callable[[str], str | None],
    release_turn: Callable[[str], None],
) -> int:
    """Resume only accepted jobs that were durably queued but never started."""
    dispatched = 0
    required_keys = {
        "version",
        "workspace",
        "output_token_limits",
        "follow_up_task_id",
        "runtime",
    }
    for job in store.list_queued_chat_turn_jobs():
        turn_id = str(job["turn_id"])
        try:
            payload = json.loads(job["payload"])
            version = payload.get("version") if isinstance(payload, dict) else None
            expected_keys = required_keys | (
                {"timezone_offset_minutes"} if version == 2 else set()
            )
            if (
                not isinstance(payload, dict)
                or type(version) is not int
                or version not in {1, 2}
                or set(payload) != expected_keys
            ):
                raise ValueError("Invalid queued chat job schema.")
            timezone_offset_minutes = validate_timezone_offset_minutes(
                payload.get("timezone_offset_minutes")
            )
            if payload["runtime"] != chat_runtime_identity(agents):
                store.interrupt_queued_chat_turn_job(turn_id, "RuntimeConfigurationChanged")
                continue
            workspace = payload["workspace"]
            if workspace not in {"general", "career"}:
                raise ValueError("Invalid workspace in queued chat job.")
            follow_up_task_id = payload["follow_up_task_id"]
            if follow_up_task_id is not None and (
                not isinstance(follow_up_task_id, str) or not follow_up_task_id
                or len(follow_up_task_id) > 64
            ):
                raise ValueError("Invalid follow-up task in queued chat job.")
            requested_limits = payload["output_token_limits"]
            if not isinstance(requested_limits, dict) or set(requested_limits) != {
                "entropy", "veltrics", "psyche"
            }:
                raise ValueError("Invalid output limits in queued chat job.")
            output_limits = (
                requested_output_limit(requested_limits["entropy"], agents.entropy_output_tokens),
                requested_output_limit(requested_limits["veltrics"], agents.veltrics_output_tokens),
                requested_output_limit(requested_limits["psyche"], agents.psyche_output_tokens),
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            store.interrupt_queued_chat_turn_job(turn_id, "InvalidPersistedChatJob")
            continue

        conversation_id = str(job["conversation_id"])
        admission_failure = claim_turn(conversation_id)
        if admission_failure == "capacity_full":
            break
        if admission_failure == "conversation_busy":
            continue
        try:
            future = workers.submit(
                run_chat_turn,
                turn_id,
                conversation_id,
                str(job["request"]),
                workspace,
                *output_limits,
                follow_up_task_id,
                # Retain the legacy worker call for persisted v1 jobs.
                *([timezone_offset_minutes] if version == 2 else []),
            )
        except RuntimeError as error:
            store.fail_chat_turn_before_start(
                turn_id,
                conversation_id,
                type(error).__name__,
                task_id=follow_up_task_id,
            )
            release_turn(conversation_id)
            continue
        future.add_done_callback(
            lambda _future, conversation_id=conversation_id: release_turn(conversation_id)
        )
        dispatched += 1
    return dispatched
