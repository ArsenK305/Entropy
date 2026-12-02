import type { ObservabilityEvent, Task, TaskEvent } from "./api";
import { observabilityActorLabel, observabilityEventDetail } from "./observability-utils";

export interface WorkspaceActivityItem {
  key: string;
  actor: string;
  detail: string;
  created_at: string;
  taskId: string | null;
  eventId: number | null;
}

export type WorkspaceActivitySource = {
  taskActivity: { task: Task; events: TaskEvent[] } | null;
  systemEvents: ObservabilityEvent[];
  tasks: Task[];
};

const WORKSPACE_ACTIVITY_LIMIT = 12;

/** Merge safe task history and Argus summaries into the recent activity view. */
export function buildWorkspaceActivityItems({
  taskActivity,
  systemEvents,
  tasks,
}: WorkspaceActivitySource): WorkspaceActivityItem[] {
  const taskId = taskActivity?.task.id ?? null;
  const knownTaskIds = new Set(tasks.map((task) => task.id));
  const taskEvents = (taskActivity?.events ?? []).map((event, index) => ({
    key: `task-${taskId}-${index}`,
    actor: event.actor,
    detail: event.detail,
    created_at: event.created_at,
    taskId,
    eventId: null,
  }));
  const filteredSystemEvents = systemEvents
    .filter((event) => !taskActivity || event.correlation_id === taskId)
    .map((event) => ({
      key: `system-${event.id}`,
      actor: observabilityActorLabel(event.source),
      detail: observabilityEventDetail(event),
      created_at: event.created_at,
      taskId: event.correlation_id && knownTaskIds.has(event.correlation_id)
        ? event.correlation_id
        : taskActivity && event.correlation_id === taskId ? taskId : null,
      eventId: event.id,
    }));

  return [...taskEvents, ...filteredSystemEvents]
    .sort((left, right) => left.created_at.localeCompare(right.created_at))
    .slice(-WORKSPACE_ACTIVITY_LIMIT);
}
