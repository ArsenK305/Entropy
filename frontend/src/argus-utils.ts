import type { ObservabilityEvent } from "./api";

export type EventGroup = {
  key: string;
  correlationId: string | null;
  events: ObservabilityEvent[];
};

const agentSources = new Set(["entropy", "psyche", "ophira", "veltrics", "workspace_agent"]);
const orderDispatchEvents = new Set([
  "workflow.dispatch_queued",
  "workflow.dispatch_retry",
  "workflow.dispatched",
  "workflow.dispatch_failed",
]);

/** Return the newest outbox lifecycle event instead of a stale retry record. */
export function latestOrderDispatchEvent(events: ObservabilityEvent[]): ObservabilityEvent | null {
  let latest: ObservabilityEvent | null = null;
  for (const event of events) {
    if (!orderDispatchEvents.has(event.event_type)) continue;
    if (!latest || event.id > latest.id) latest = event;
  }
  return latest;
}

export function isSameLocalCalendarDay(value: string, reference: Date): boolean {
  const date = new Date(value);
  return date.getFullYear() === reference.getFullYear()
    && date.getMonth() === reference.getMonth()
    && date.getDate() === reference.getDate();
}

/** Orders belong to the day their `order.created` record was written, not later workflow updates. */
export function groupHasOrderCreatedOnDay(group: EventGroup, reference: Date): boolean {
  return group.events.some((event) =>
    event.event_type === "order.created"
    && isSameLocalCalendarDay(event.created_at, reference),
  );
}

/** Match the backend summary: an agent branch is unresolved while its latest record says it is running. */
export function activeAgentEventIds(events: ObservabilityEvent[]): Set<number> {
  const latestByBranch = new Map<string, ObservabilityEvent>();
  for (const event of events) {
    if (!agentSources.has(event.source)) continue;
    const correlationId = event.correlation_id || event.source;
    const key = `${event.source}\u0000${correlationId}`;
    const previous = latestByBranch.get(key);
    if (!previous || event.id > previous.id) latestByBranch.set(key, event);
  }

  return new Set(
    [...latestByBranch.values()]
      .filter((event) => event.status === "running" || event.status === "started")
      .map((event) => event.id),
  );
}

/** Include backend-reported status rows when they predate the recent journal page. */
export function includeObservabilityStatusEvents(
  recentEvents: ObservabilityEvent[],
  statusEvents: ObservabilityEvent[],
): ObservabilityEvent[] {
  const byId = new Map(recentEvents.map((event) => [event.id, event]));
  for (const event of statusEvents) {
    if (!byId.has(event.id)) byId.set(event.id, event);
  }
  return [...byId.values()];
}

/** Group lifecycle records for one correlated operation while keeping each event visible. */
export function groupObservabilityEvents(events: ObservabilityEvent[]): EventGroup[] {
  const groups = new Map<string, EventGroup>();
  for (const event of events) {
    const key = event.correlation_id ? `correlation:${event.correlation_id}` : `event:${event.id}`;
    const group = groups.get(key) ?? { key, correlationId: event.correlation_id, events: [] };
    group.events.push(event);
    groups.set(key, group);
  }
  return [...groups.values()].sort((left, right) =>
    new Date(right.events[0].created_at).getTime() - new Date(left.events[0].created_at).getTime(),
  );
}

/** Keep the latest order trace available even when its events age out of the recent journal page. */
export function latestOrderEventGroup(
  recentEvents: ObservabilityEvent[],
  latestOrderEvents: ObservabilityEvent[] = [],
): EventGroup | null {
  const traceEvents = latestOrderEvents.length ? latestOrderEvents : recentEvents;
  return groupObservabilityEvents(traceEvents).find((group) =>
    group.events.some((event) => event.event_type === "order.created"),
  ) ?? null;
}
