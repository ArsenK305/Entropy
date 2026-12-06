import { API_CONTRACT_HEADER, API_CONTRACT_MISMATCH_MESSAGE, API_CONTRACT_VERSION } from "./api-contract";
import { isDemoPage } from "./demo-mode";
import { requestAuthSessionRecheckForResponse } from "./auth/sessionStorage";

export { API_CONTRACT_HEADER, API_CONTRACT_VERSION } from "./api-contract";

export type Workspace = "general" | "career";
export type Role = "entropy" | "veltrics" | "psyche";
export type TaskStatus = "queued" | "planning" | "running" | "delegated" | "completed" | "failed" | "interrupted";

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationHistoryCursor {
  updated_at: string;
  id: string;
}

export interface ChatMessage {
  // Persisted rows use an integer ID; local pending/error rows use a string key.
  id: string | number;
  conversation_id: string;
  speaker: string;
  body: string;
  created_at?: string;
  task_id?: string | null;
  turn_id?: string | null;
  client_request_id?: string | null;
}

export interface Task {
  id: string;
  conversation_id: string;
  request: string;
  status: TaskStatus;
  created_at: string;
  updated_at?: string;
  result?: string | null;
  review_status?: string | null;
  review_verdict?: string | null;
}

export interface TaskEvent {
  id: number;
  task_id: string;
  actor: string;
  detail: string;
  event_type?: string | null;
  created_at: string;
}

export interface Turn {
  id: string;
  conversation_id: string;
  request: string;
  status: string;
  job_status?: "queued" | "running" | "completed" | "failed" | "interrupted" | null;
  queue_position?: number | null;
  created_at: string;
  updated_at: string;
  task_id: string | null;
  error: string | null;
}

export interface AppSnapshot {
  api_contract_version: number;
  mode: string;
  model?: string | null;
  output_token_caps: Record<Role, number>;
  conversations: Conversation[];
  tasks: Task[];
  turns: Turn[];
  messages: ChatMessage[];
}

export type MemoryWorkspace = "general" | "career";

export interface MemorySource {
  id: string;
  title: string;
  path: string;
  purpose: string;
  content: string;
  available: boolean;
  selected: boolean;
  included: boolean;
  sensitive: boolean;
  truncated: boolean;
  modified_at: string | null;
  included_in: MemoryWorkspace[];
  editable?: boolean;
  content_revision?: string | null;
  editable_limit_bytes?: number | null;
}

export interface DynamicMemorySource {
  id: string;
  title: string;
  enabled: boolean;
  description: string;
  endpoint_configured?: boolean;
  authentication_configured?: boolean;
  connection_verified?: boolean;
}

export interface MemorySnapshot {
  workspace: MemoryWorkspace;
  history_limit: number;
  model_requests_enabled: boolean;
  sources: MemorySource[];
  dynamic_sources: DynamicMemorySource[];
}

export interface MiniAppProduct {
  id: string;
  title: string;
  description: string;
  tag: string;
  cover: string;
}

export interface MiniAppCatalog {
  api_contract_version: number;
  products: MiniAppProduct[];
  telegram_configured: boolean;
  preview_enabled: boolean;
}

export interface MiniAppOrderResult {
  replayed: boolean;
  order: { id: string; product_id: string; product_name: string; status: string; created_at: string };
  workflow: {
    status: "accepted" | "queued" | "not_configured" | "unavailable" | "rejected" | "duplicate";
    configured: boolean;
    message?: string;
    http_status?: number | null;
  };
  payment: { status: "not_implemented" };
}

export interface ObservabilityEvent {
  id: number;
  correlation_id: string | null;
  source: string;
  event_type: string;
  status: string;
  detail: string;
  created_at: string;
}

export interface ObservabilitySnapshot {
  events: ObservabilityEvent[];
  api_contract_version: number;
  runtime_mode: string;
  rag_configured: boolean;
  summary: {
    events_today: number;
    orders_today: number;
    failed_today: number;
    completed_workflows_today: number;
    active_workflows: number;
    active_agents: number;
    latest_order_events?: ObservabilityEvent[];
    latest_order_events_truncated?: boolean;
    active_agent_events?: ObservabilityEvent[];
    latest_component_events?: ObservabilityEvent[];
  };
  n8n_configured: boolean;
  n8n_event_token_configured?: boolean;
  telegram_configured: boolean;
}

export type CareerApplicationStatus = "saved" | "preparing" | "applied" | "interview" | "offer" | "rejected" | "no_response" | "withdrawn" | "archived";

export interface CareerApplication {
  id: string;
  company: string;
  job_title: string;
  job_description: string;
  source_url: string;
  contact_name: string;
  contact_email: string;
  contact_url: string;
  location: string;
  salary_range: string;
  interest_rating: number | null;
  status: CareerApplicationStatus;
  notes: string;
  conversation_id: string | null;
  follow_up_date: string | null;
  created_at: string;
  updated_at: string;
}

export interface CareerApplicationsCursor {
  created_at: string;
  id: string;
}

export type CareerApplicationFilter = CareerApplicationStatus | "all" | "follow_up" | "follow_up_week";

export interface CareerApplicationsFilters {
  search?: string;
  conversation_id?: string;
  limit?: number;
  filter?: CareerApplicationFilter;
  as_of_date?: string;
}

export interface CareerApplicationsPage {
  applications: CareerApplication[];
  has_more: boolean;
  next_cursor: CareerApplicationsCursor | null;
  total_count: number;
}

export interface CareerApplicationSummary {
  total_count: number;
  status_counts: Record<CareerApplicationStatus, number>;
  due_follow_up_count: number;
  upcoming_follow_up_count: number;
  reached_stages?: {
    submitted_count: number;
    interview_count: number;
    offer_count: number;
  };
  as_of_date: string;
}

export interface CareerApplicationActivity {
  id: number;
  event_type: "created" | "status_changed" | "follow_up_changed" | "conversation_linked" | "conversation_unlinked" | "manual_contact" | "manual_interview" | "manual_research" | "manual_follow_up" | "manual_other";
  from_value: string | null;
  to_value: string | null;
  note: string;
  created_at: string;
}

export type CareerActivityType = "contact" | "interview" | "research" | "follow_up" | "other";
export type CareerActionItemStatus = "planned" | "completed" | "cancelled";

export interface CareerApplicationActionItem {
  id: string;
  application_id: string;
  title: string;
  due_date: string;
  status: CareerActionItemStatus;
  created_at: string;
  updated_at: string;
}

export interface CareerApplicationMessageDraft {
  text: string;
  updated_at: string;
}

export interface CareerActionItemsOverviewEntry {
  item: CareerApplicationActionItem;
  application: CareerApplication;
}

export interface CareerActionItemsOverview {
  items: CareerActionItemsOverviewEntry[];
  planned_count: number;
  due_count: number;
  upcoming_count: number;
  as_of_date: string;
}

export type CareerApplicationInput = Partial<Omit<CareerApplication, "id" | "created_at" | "updated_at">> & {
  company: string;
  job_title: string;
};

export class ApiError extends Error {
  readonly status: number;
  readonly requestSaved: boolean | null;
  readonly conversationId: string | null;
  readonly turnFailed: boolean | null;

  constructor(
    message: string,
    status: number,
    requestSaved: boolean | null = null,
    conversationId: string | null = null,
    turnFailed: boolean | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.requestSaved = requestSaved;
    this.conversationId = conversationId;
    this.turnFailed = turnFailed;
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = isDemoPage()
      ? await (await import("./demo/demo-api")).demoFetch(url, init)
      : await fetch(url, { ...init, signal: AbortSignal.timeout(10_000) });
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError") {
      throw new Error("Backend не ответил за 10 секунд. Проверь, что Entropy запущен.");
    }
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new Error("Запрос к backend был отменён.");
    }
    throw new Error("Не удалось связаться с backend. Проверь подключение и работу Entropy.");
  }
  // Native Fetch responses always expose headers. The optional check keeps
  // lightweight test doubles usable while enforcing the version on every real
  // API response, including chat, memory, and tracker mutations.
  if (response.headers) {
    const rawContractVersion = response.headers.get(API_CONTRACT_HEADER);
    assertCurrentApiContract(
      rawContractVersion === String(API_CONTRACT_VERSION)
        ? API_CONTRACT_VERSION
        : null,
    );
  }
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  const errorMessage = typeof data === "object" && data !== null && "error" in data && typeof data.error === "string"
    ? data.error
    : `Запрос не выполнен (${response.status}).`;
  if (!response.ok) {
    if (typeof window !== "undefined") {
      requestAuthSessionRecheckForResponse(window, response);
    }
    const requestSaved = typeof data === "object" && data !== null && "request_saved" in data && typeof data.request_saved === "boolean"
      ? data.request_saved
      : null;
    const conversationId = typeof data === "object" && data !== null && "conversation_id" in data && typeof data.conversation_id === "string"
      ? data.conversation_id
      : null;
    const turnFailed = typeof data === "object" && data !== null && "turn_failed" in data && typeof data.turn_failed === "boolean"
      ? data.turn_failed
      : null;
    throw new ApiError(errorMessage, response.status, requestSaved, conversationId, turnFailed);
  }
  if (data === null) throw new Error("Сервер вернул пустой или некорректный ответ.");
  return data as T;
}

function assertCurrentApiContract(version: unknown): void {
  if (version !== API_CONTRACT_VERSION) {
    throw new Error(API_CONTRACT_MISMATCH_MESSAGE);
  }
}

export const api = {
  state: async () => {
    const snapshot = await request<AppSnapshot>("/api/state", { cache: "no-store" });
    assertCurrentApiContract(snapshot.api_contract_version);
    return snapshot;
  },
  memory: (workspace: MemoryWorkspace) => request<MemorySnapshot>(`/api/memory?workspace=${workspace}`, { cache: "no-store" }),
  setMemorySourcePreference: (workspace: MemoryWorkspace, source_id: string, enabled: boolean) => request<{
    source_id: string;
    selected: boolean;
    included: boolean;
  }>("/api/memory/preferences", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ workspace, source_id, enabled }),
  }),
  saveMemoryContent: (source_id: string, content: string, expected_revision: string) => request<{
    source_id: string;
    content_revision: string;
    byte_length: number;
  }>("/api/memory/content", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source_id, content, expected_revision }),
  }),
  miniappCatalog: async () => {
    const catalog = await request<MiniAppCatalog>("/api/miniapp/catalog", { cache: "no-store" });
    assertCurrentApiContract(catalog.api_contract_version);
    return catalog;
  },
  createMiniAppOrder: (product_id: string, init_data: string, request_id: string) => request<MiniAppOrderResult>("/api/miniapp/orders", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ product_id, init_data, request_id }),
  }),
  observability: async () => {
    const snapshot = await request<ObservabilitySnapshot>(
      `/api/observability/events?utc_offset=${-new Date().getTimezoneOffset()}`,
      { cache: "no-store" },
    );
    assertCurrentApiContract(snapshot.api_contract_version);
    return snapshot;
  },
  careerApplications: (cursor?: CareerApplicationsCursor | null, filters: CareerApplicationsFilters = {}) => {
    const query = new URLSearchParams();
    if (cursor) {
      query.set("before_created_at", cursor.created_at);
      query.set("before_id", cursor.id);
    }
    const search = filters.search?.trim();
    if (search) query.set("search", search);
    if (filters.conversation_id) query.set("conversation_id", filters.conversation_id);
    if (filters.limit) query.set("limit", String(filters.limit));
    if (filters.filter && filters.filter !== "all") query.set("filter", filters.filter);
    if ((filters.filter === "follow_up" || filters.filter === "follow_up_week") && filters.as_of_date) {
      query.set("as_of_date", filters.as_of_date);
    }
    const queryString = query.toString();
    const suffix = queryString ? `?${queryString}` : "";
    return request<CareerApplicationsPage>(`/api/career/applications${suffix}`, { cache: "no-store" });
  },
  careerApplicationSummary: (asOfDate: string) => request<CareerApplicationSummary>(
    `/api/career/applications/summary?${new URLSearchParams({ as_of_date: asOfDate })}`,
    { cache: "no-store" },
  ),
  careerActionItemsOverview: (asOfDate: string, limit = 8) => request<CareerActionItemsOverview>(
    `/api/career/action-items?${new URLSearchParams({ as_of_date: asOfDate, limit: String(limit) })}`,
    { cache: "no-store" },
  ),
  careerApplicationActivity: (id: string) => request<{ events: CareerApplicationActivity[] }>(`/api/career/applications/${encodeURIComponent(id)}/activity`, { cache: "no-store" }),
  careerApplicationActionItems: (id: string) => request<{ items: CareerApplicationActionItem[] }>(
    `/api/career/applications/${encodeURIComponent(id)}/action-items`,
    { cache: "no-store" },
  ),
  createCareerApplicationActionItem: (id: string, payload: { title: string; due_date: string }) => request<{
    item: CareerApplicationActionItem;
  }>(`/api/career/applications/${encodeURIComponent(id)}/action-items`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }),
  updateCareerApplicationActionItemStatus: (
    applicationId: string,
    actionItemId: string,
    status: CareerActionItemStatus,
  ) => request<{ item: CareerApplicationActionItem }>(
    `/api/career/applications/${encodeURIComponent(applicationId)}/action-items/${encodeURIComponent(actionItemId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    },
  ),
  updateCareerApplicationActionItem: (
    applicationId: string,
    actionItemId: string,
    payload: { title: string; due_date: string },
  ) => request<{ item: CareerApplicationActionItem }>(
    `/api/career/applications/${encodeURIComponent(applicationId)}/action-items/${encodeURIComponent(actionItemId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  ),
  addCareerApplicationActivity: (id: string, payload: { activity_type: CareerActivityType; note: string; request_id?: string }) => request<{ event: CareerApplicationActivity }>(
    `/api/career/applications/${encodeURIComponent(id)}/activity`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) },
  ),
  careerApplicationMessageDraft: (id: string) => request<{
    draft: CareerApplicationMessageDraft | null;
  }>(`/api/career/applications/${encodeURIComponent(id)}/message-draft`, { cache: "no-store" }),
  saveCareerApplicationMessageDraft: (id: string, text: string) => request<{
    draft: CareerApplicationMessageDraft;
  }>(`/api/career/applications/${encodeURIComponent(id)}/message-draft`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  }),
  deleteCareerApplicationMessageDraft: (id: string) => request<{ deleted: boolean }>(
    `/api/career/applications/${encodeURIComponent(id)}/message-draft`,
    { method: "DELETE" },
  ),
  createCareerApplication: (payload: CareerApplicationInput) => request<{ application: CareerApplication }>("/api/career/applications", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }),
  importCareerApplications: (rows: Array<{ row_number: number; values: CareerApplicationInput }>) => request<{
    applications: CareerApplication[];
    imported_count: number;
  }>("/api/career/applications/import", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rows }),
  }),
  updateCareerApplication: (id: string, payload: Partial<CareerApplicationInput>) => request<{ application: CareerApplication }>(`/api/career/applications/${encodeURIComponent(id)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }),
  deleteCareerApplication: (id: string) => request<{ deleted: boolean }>(`/api/career/applications/${encodeURIComponent(id)}`, {
    method: "DELETE",
  }),
  messages: (id: string) => request<{ conversation: Conversation; messages: ChatMessage[] }>(`/api/conversations/${encodeURIComponent(id)}`),
  conversationHistory: (workspace: Workspace, before?: ConversationHistoryCursor | null) => {
    const query = new URLSearchParams({ workspace });
    if (before) {
      query.set("before_updated_at", before.updated_at);
      query.set("before_id", before.id);
    }
    return request<{
      conversations: Conversation[];
      has_more: boolean;
      next_cursor: ConversationHistoryCursor | null;
    }>(`/api/conversations/history?${query.toString()}`, { cache: "no-store" });
  },
  task: (id: string) => request<{ task: Task; events: TaskEvent[] }>(`/api/tasks/${encodeURIComponent(id)}`),
  send: (payload: { message: string; conversation_id: string | null; workspace: Workspace; output_token_limits: Record<Role, number>; request_id: string; follow_up_task_id?: string; timezone_offset_minutes?: number }) =>
    request<{ conversation_id: string; turn_id: string }>("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
};
