/** A browser-only synthetic workspace. This module never calls fetch or a model. */
import { API_CONTRACT_HEADER, API_CONTRACT_VERSION } from "../api-contract";
import { DEMO_SCENARIO_STORAGE_KEY } from "../demo-mode";
import type {
  AppSnapshot, CareerApplication, CareerApplicationActionItem,
  CareerApplicationActivity, CareerApplicationMessageDraft, ChatMessage,
  Conversation, MemorySource, ObservabilityEvent, Task, TaskEvent, Turn,
} from "../api";

const statuses = ["saved", "preparing", "applied", "interview", "offer", "rejected", "no_response", "withdrawn", "archived"] as const;
const closed = new Set(["offer", "rejected", "no_response", "withdrawn", "archived"]);
const uuid = () => crypto.randomUUID();
const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;
const reply = (value: unknown, status = 200) => new Response(JSON.stringify(value), {
  status,
  headers: {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
    [API_CONTRACT_HEADER]: String(API_CONTRACT_VERSION),
    "X-Entropy-Demo": "browser-only",
  },
});

function localDay(value: Date): string {
  return [value.getFullYear(), String(value.getMonth() + 1).padStart(2, "0"), String(value.getDate()).padStart(2, "0")].join("-");
}

export function createDemoApi(
  clock: () => Date = () => new Date(),
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem">,
) {
  const day = (offset = 0) => {
    const value = new Date(clock().getTime());
    value.setDate(value.getDate() + offset);
    return localDay(value);
  };
  const stamp = () => clock().toISOString();
  const applications: CareerApplication[] = [
    ["Northstar Demo", "Python / AI Engineer", "interview", 5, day(2)],
    ["Orbit Demo", "Backend Engineer", "applied", 4, day(-1)],
    ["Fieldnote Demo", "LLM Application Engineer", "preparing", 3, null],
  ].map(([company, title, status, rating, followUp], index) => ({
    id: "00000000-0000-4000-8000-" + String(index + 1).padStart(12, "0"),
    company: String(company), job_title: String(title), status: status as CareerApplication["status"],
    job_description: "Вымышленная вакансия для демонстрации: Python, API, PostgreSQL, тестирование и интеграция LLM. Это не предложение работы.",
    source_url: "", contact_name: "", contact_email: "", contact_url: "",
    location: "Синтетические данные", salary_range: "", interest_rating: Number(rating),
    notes: "Демо: компания, этап и результаты вымышлены. Реальный отклик не отправлялся.",
    conversation_id: null, follow_up_date: followUp as string | null,
    created_at: stamp(), updated_at: stamp(),
  }));
  const actions: CareerApplicationActionItem[] = [
    { id: uuid(), application_id: applications[0].id, title: "Подготовить два примера для технического интервью", due_date: day(1), status: "planned", created_at: stamp(), updated_at: stamp() },
    { id: uuid(), application_id: applications[1].id, title: "Проверить черновик follow-up", due_date: day(), status: "planned", created_at: stamp(), updated_at: stamp() },
  ];
  const activities = new Map<string, CareerApplicationActivity[]>(applications.map((item, index) => [
    item.id, [{ id: index + 1, event_type: "created", from_value: null, to_value: null, note: "Синтетическая карточка для публичного демо.", created_at: stamp() }],
  ]));
  const drafts = new Map<string, CareerApplicationMessageDraft>();
  const conversations: Conversation[] = [];
  const messages: ChatMessage[] = [];
  const tasks: Task[] = [];
  const turns: Turn[] = [];
  const taskEvents = new Map<string, TaskEvent[]>();
  const events: ObservabilityEvent[] = [{
    id: 1, source: "entropy", correlation_id: null, event_type: "demo_started",
    status: "completed", detail: "Открыт синтетический сценарий в браузере. Сервер и модель не вызываются.", created_at: stamp(),
  }];
  const requests = new Map<string, { identity: string; accepted: { conversation_id: string; turn_id: string } }>();
  const orders = new Map<string, { productId: string; result: Record<string, unknown> }>();
  const preferences = { general: new Map<string, boolean>(), career: new Map<string, boolean>() };
  const memory = new Map([
    ["continuity-memory", "Синтетическая память: проверять факты, сохранять следующий шаг и спрашивать разрешение перед внешним действием."],
    ["career-profile", "Вымышленный кандидат: Python, FastAPI, PostgreSQL, React, интеграции API и тестирование. Коммерческий опыт и достижения не подтверждаются этим демо."],
  ]);
  const revisions = new Map([...memory.keys()].map((id) => [id, "demo-1"]));
  // Only this synthetic tab's namespace is restored. Never read working storage.
  const lists = { applications, actions, conversations, messages, tasks, turns, events };
  const maps = { activities, drafts, taskEvents, requests, orders, memory, revisions,
    generalPreferences: preferences.general, careerPreferences: preferences.career };
  const record = (value: unknown): value is Record<string, unknown> =>
    Boolean(value && typeof value === "object" && !Array.isArray(value));
  try {
    const raw = storage?.getItem(DEMO_SCENARIO_STORAGE_KEY);
    if (raw && raw.length <= 2_000_000) {
      const saved: unknown = JSON.parse(raw);
      if (!record(saved) || saved.version !== 1 || !record(saved.lists) || !record(saved.maps)) throw new Error("Invalid demo state");
      for (const name of Object.keys(lists)) {
        const items = saved.lists[name];
        if (!Array.isArray(items) || items.length > 200 || !items.every(record)) throw new Error("Invalid demo list");
      }
      for (const name of Object.keys(maps)) {
        const entries = saved.maps[name];
        if (!Array.isArray(entries) || entries.length > 200 || !entries.every((entry) =>
          Array.isArray(entry) && entry.length === 2 && typeof entry[0] === "string")) throw new Error("Invalid demo map");
      }
      // Parsing and shape checks finish before replacing any initial data.
      for (const [name, list] of Object.entries(lists)) {
        list.splice(0, list.length, ...saved.lists[name] as never[]);
      }
      for (const [name, map] of Object.entries(maps)) {
        map.clear();
        for (const [key, value] of saved.maps[name] as [string, never][]) map.set(key, value);
      }
    }
  } catch {
    try { storage?.removeItem(DEMO_SCENARIO_STORAGE_KEY); } catch { /* Optional storage. */ }
  }
  const openApplications = () => applications.filter((item) => !closed.has(item.status));
  const addEvent = (source: string, type: string, detail: string, correlation: string | null = null) => {
    events.unshift({ id: Math.max(0, ...events.map((item) => item.id)) + 1, source, correlation_id: correlation, event_type: type, status: "completed", detail, created_at: stamp() });
    if (events.length > 100) events.pop();
  };
  const addActivity = (id: string, type: CareerApplicationActivity["event_type"], from: string | null = null, to: string | null = null, note = "") => {
    const list = activities.get(id) ?? [];
    list.push({ id: Math.max(99, ...list.map((item) => item.id)) + 1, event_type: type, from_value: from, to_value: to, note, created_at: stamp() });
    if (list.length > 100) list.shift();
    activities.set(id, list);
  };
  const products = [
    { id: "entropy-box", title: "Entropy Box", description: "Демонстрация каталога. Платежи и поставки не реализованы.", tag: "Концепция", cover: "box" },
    { id: "career-module-candidate", title: "Карьерный модуль", description: "Сценарий поиска работы, трекера и следующего действия.", tag: "Прототип", cover: "career" },
    { id: "knowledge-module-candidate", title: "Модуль знаний", description: "Демонстрационный кандидат расширения.", tag: "Идея", cover: "knowledge" },
  ];

  function memorySources(workspace: "general" | "career"): MemorySource[] {
    const sources: MemorySource[] = [...memory].map(([id, content]) => {
      const selected = preferences[workspace].get(id) ?? (workspace === "career" && id === "career-profile");
      return {
        id, title: id === "career-profile" ? "Демонстрационный профиль" : "Демонстрационная память",
        path: "Только браузер · синтетические данные", purpose: "Изменения остаются в текущем демо-сценарии.",
        content, available: true, selected, included: selected, sensitive: true, truncated: false,
        modified_at: stamp(), included_in: ["general", "career"], editable: true,
        content_revision: revisions.get(id), editable_limit_bytes: 8000,
      };
    });
    if (workspace === "career") {
      const selected = preferences.career.get("career-tracker") ?? false;
      sources.push({
        id: "career-tracker", title: "Следующие шаги из карьерного трекера", path: "Демо-трекер в браузере",
        purpose: "Синтетический снимок. Данные рабочего аккаунта и модель не используются.",
        content: JSON.stringify({
          as_of_date: day(), actions: actions.filter((item) => item.status === "planned" && openApplications().some((app) => app.id === item.application_id)).slice(0, 8),
          follow_ups: openApplications().filter((item) => item.follow_up_date).map((item) => ({
            company: item.company, job_title: item.job_title, follow_up_date: item.follow_up_date,
          })).slice(0, 8), more_actions: false, more_follow_ups: false,
        }, null, 2),
        available: true, selected, included: selected, sensitive: true, truncated: false,
        modified_at: stamp(), included_in: ["career"], editable: false,
      });
    }
    return sources;
  }

  function demoAnswer(message: string, workspace: string): string {
    const heading = "Демонстрационный ответ · модель не вызывается.\n\n";
    if (workspace === "career") {
      if (/след|дальше|план|next|сегодня/iu.test(message)) {
        const list = actions.filter((item) => item.status === "planned" && openApplications().some((app) => app.id === item.application_id))
          .sort((a, b) => a.due_date.localeCompare(b.due_date));
        return heading + "В этом синтетическом сценарии следующий шаг:\n\n" +
          list.map((item) => "- " + item.title + " — " + item.due_date + ".").join("\n") +
          "\n\nОткрой карточку в «Откликах», проверь черновик и отметь выполненное действие. Письма и отклики не отправляются.";
      }
      return heading + "Пример разбора вакансии:\n\n**Совпадения:** Python, API и PostgreSQL есть в демонстрационном профиле.\n\n**Что проверить:** конкретные достижения, глубину LLM-интеграций и условия вакансии. Демо не подтверждает реальный опыт кандидата.\n\n**Черновик:** «Здравствуйте! Меня заинтересовала вакансия. Мой опыт связан с Python-сервисами, API и PostgreSQL. Буду рад обсудить задачи команды».\n\nПроверь факты и отредактируй текст перед самостоятельным использованием. Можно сохранить вакансию кнопкой «В отклики».";
    }
    return heading + "Задачу можно разложить на три проверяемых шага:\n\n1. Сформулировать ожидаемый результат.\n2. Подготовить ограниченное решение.\n3. Проверить результат и выбрать следующий шаг.\n\nДля технического запроса демо покажет карточку передачи Veltrics и пример проверки Psyche. Код и файлы не изменяются.";
  }

  async function fetchDemo(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
    if (init.signal?.aborted) throw new DOMException("Запрос отменён.", "AbortError");
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw, "https://demo.invalid");
    if (url.origin !== "https://demo.invalid" || !url.pathname.startsWith("/api/")) {
      return reply({ error: "Демо обрабатывает только локальные демонстрационные API-запросы." }, 403);
    }
    const path = url.pathname;
    const method = init.method?.toUpperCase() ?? "GET";
    let data: Record<string, unknown> = {};
    if (typeof init.body === "string") {
      if (init.body.length > 512_000) return reply({ error: "Слишком большой запрос для демо." }, 413);
      try { data = JSON.parse(init.body) as Record<string, unknown>; }
      catch { return reply({ error: "Некорректный JSON." }, 400); }
      if (!data || typeof data !== "object" || Array.isArray(data)) return reply({ error: "Ожидается JSON-объект." }, 400);
    }
    const asOf = url.searchParams.get("as_of_date") ?? day();
    const nextWeekDate = new Date(asOf + "T12:00:00");
    nextWeekDate.setDate(nextWeekDate.getDate() + 7);
    const nextWeek = Number.isNaN(nextWeekDate.getTime()) ? day(7) : localDay(nextWeekDate);

    if (method === "GET" && path === "/api/auth/session") return reply({
      auth_enabled: false, authenticated: true,
      user: { id: "public-demo", username: "Демо", is_admin: true, skills: ["chat", "career", "applications", "tasks", "memory", "argus", "miniapp", "angel_paint"] },
    });
    if (path.startsWith("/api/auth/")) return reply({ error: "Управление реальными аккаунтами недоступно в демо." }, 403);
    if (method === "GET" && path === "/api/state") {
      const snapshot: AppSnapshot = {
        api_contract_version: API_CONTRACT_VERSION, mode: "local-demo", model: null,
        output_token_caps: { entropy: 1200, veltrics: 800, psyche: 600 },
        conversations, tasks, turns, messages: [],
      };
      return reply(snapshot);
    }
    if (method === "GET" && path === "/api/memory") {
      const workspace = url.searchParams.get("workspace") === "career" ? "career" : "general";
      return reply({ workspace, history_limit: 12, model_requests_enabled: false, sources: memorySources(workspace), dynamic_sources: [] });
    }
    if (method === "POST" && path === "/api/memory/preferences") {
      const workspace = data.workspace === "career" ? "career" : "general";
      const id = String(data.source_id);
      if (!memorySources(workspace).some((item) => item.id === id)) return reply({ error: "Источник демо не найден." }, 404);
      preferences[workspace].set(id, data.enabled === true);
      return reply({ source_id: id, selected: data.enabled === true, included: data.enabled === true });
    }
    if (method === "POST" && path === "/api/memory/content") {
      const id = String(data.source_id);
      if (!memory.has(id)) return reply({ error: "Источник демо не редактируется." }, 403);
      if (data.expected_revision !== revisions.get(id)) return reply({ error: "Содержимое изменилось. Обнови источник." }, 409);
      const content = String(data.content ?? "");
      if (new TextEncoder().encode(content).length > 8000) return reply({ error: "Лимит демо — 8000 байт." }, 413);
      memory.set(id, content);
      const revision = "demo-" + uuid();
      revisions.set(id, revision);
      return reply({ source_id: id, content_revision: revision, byte_length: new TextEncoder().encode(content).length });
    }
    if (method === "GET" && path === "/api/career/applications/summary") return reply({
      total_count: applications.length,
      status_counts: Object.fromEntries(statuses.map((status) => [status, applications.filter((item) => item.status === status).length])),
      due_follow_up_count: openApplications().filter((item) => item.follow_up_date && item.follow_up_date <= asOf).length,
      upcoming_follow_up_count: openApplications().filter((item) => item.follow_up_date && item.follow_up_date > asOf && item.follow_up_date <= nextWeek).length,
      reached_stages: {
        submitted_count: applications.filter((item) => !["saved", "preparing", "archived"].includes(item.status)).length,
        interview_count: applications.filter((item) => ["interview", "offer"].includes(item.status)).length,
        offer_count: applications.filter((item) => item.status === "offer").length,
      }, as_of_date: asOf,
    });
    if (method === "GET" && path === "/api/career/action-items") {
      const planned = actions.filter((item) => item.status === "planned" && openApplications().some((app) => app.id === item.application_id))
        .sort((a, b) => a.due_date.localeCompare(b.due_date) || a.id.localeCompare(b.id));
      return reply({
        items: planned.slice(0, Math.max(1, Math.min(100, Number(url.searchParams.get("limit")) || 8))).map((item) => ({ item, application: applications.find((app) => app.id === item.application_id) })),
        planned_count: planned.length, due_count: planned.filter((item) => item.due_date <= asOf).length,
        upcoming_count: planned.filter((item) => item.due_date > asOf && item.due_date <= nextWeek).length, as_of_date: asOf,
      });
    }
    if (method === "GET" && path === "/api/career/applications") {
      const search = (url.searchParams.get("search") ?? "").toLowerCase();
      const filter = url.searchParams.get("filter") ?? "all";
      const list = applications.filter((item) => {
        if (search && !JSON.stringify(item).toLowerCase().includes(search)) return false;
        if (url.searchParams.has("conversation_id") && item.conversation_id !== url.searchParams.get("conversation_id")) return false;
        if (filter === "follow_up") return !closed.has(item.status) && Boolean(item.follow_up_date && item.follow_up_date <= asOf);
        if (filter === "follow_up_week") return !closed.has(item.status) && Boolean(item.follow_up_date && item.follow_up_date > asOf && item.follow_up_date <= nextWeek);
        return filter === "all" || item.status === filter;
      });
      return reply({ applications: list, total_count: list.length, has_more: false, next_cursor: null });
    }
    function createApplication(values: Record<string, unknown>): CareerApplication | null {
      if (applications.length >= 100 || !String(values.company ?? "").trim() || !String(values.job_title ?? "").trim()) return null;
      const item = { ...clone({
        job_description: "", source_url: "", contact_name: "", contact_email: "", contact_url: "",
        location: "", salary_range: "", notes: "", interest_rating: null, conversation_id: null, follow_up_date: null,
      }), ...values, id: uuid(), status: statuses.includes(values.status as typeof statuses[number]) ? values.status : "saved", created_at: stamp(), updated_at: stamp() } as CareerApplication;
      applications.unshift(item);
      activities.set(item.id, []);
      addActivity(item.id, "created");
      return item;
    }
    if (method === "POST" && path === "/api/career/applications") {
      const application = createApplication(data);
      return application ? reply({ application }, 201) : reply({ error: "Укажи компанию и должность. В демо доступно до 100 карточек." }, 400);
    }
    if (method === "POST" && path === "/api/career/applications/import") {
      if (!Array.isArray(data.rows) || data.rows.length > 100 || applications.length + data.rows.length > 100) return reply({ error: "Лимит демо — 100 карточек." }, 400);
      const values = data.rows.map((row) => record(row) && record(row.values) ? row.values : null);
      if (values.some((item) => !item || !String(item.company ?? "").trim() || !String(item.job_title ?? "").trim())) return reply({ error: "Проверь компанию и должность в каждой строке." }, 400);
      const imported = values.map((item) => createApplication(item!));
      return reply({ applications: imported, imported_count: imported.length }, 201);
    }
    const appMatch = path.match(/^\/api\/career\/applications\/([^/]+)(?:\/(activity|action-items|message-draft)(?:\/([^/]+))?)?$/u);
    if (appMatch) {
      const [, id, section, childId] = appMatch;
      const application = applications.find((item) => item.id === id);
      if (!application) return reply({ error: "Демонстрационная вакансия не найдена." }, 404);
      if (!section && method === "PATCH") {
        if (data.status !== undefined && !statuses.includes(data.status as typeof statuses[number])) return reply({ error: "Неизвестный этап." }, 400);
        for (const key of Object.keys(data)) if (key !== "id" && key in application && !["created_at", "updated_at"].includes(key)) {
          if (key === "status" && data.status !== application.status) addActivity(id, "status_changed", application.status, String(data.status));
          if (key === "follow_up_date" && data.follow_up_date !== application.follow_up_date) addActivity(id, "follow_up_changed", application.follow_up_date, data.follow_up_date as string | null);
          if (key === "conversation_id" && data.conversation_id !== application.conversation_id) addActivity(id, data.conversation_id ? "conversation_linked" : "conversation_unlinked", application.conversation_id, data.conversation_id as string | null);
          Object.assign(application, { [key]: data[key] });
        }
        application.updated_at = stamp();
        return reply({ application });
      }
      if (!section && method === "DELETE") {
        applications.splice(applications.indexOf(application), 1);
        for (let index = actions.length - 1; index >= 0; index--) if (actions[index].application_id === id) actions.splice(index, 1);
        drafts.delete(id); activities.delete(id);
        return reply({ deleted: true });
      }
      if (section === "activity" && method === "GET") return reply({ events: activities.get(id) ?? [] });
      if (section === "activity" && method === "POST") {
        const type = "manual_" + String(data.activity_type);
        if (!["manual_contact", "manual_interview", "manual_research", "manual_follow_up", "manual_other"].includes(type)) return reply({ error: "Выбери вид действия." }, 400);
        addActivity(id, type as CareerApplicationActivity["event_type"], null, null, String(data.note ?? ""));
        return reply({ event: activities.get(id)!.at(-1) }, 201);
      }
      if (section === "message-draft") {
        if (method === "GET") return reply({ draft: drafts.get(id) ?? null });
        if (method === "DELETE") { drafts.delete(id); return reply({ deleted: true }); }
        if (method === "POST") {
          const draft = { text: String(data.text ?? "").slice(0, 12000), updated_at: stamp() };
          drafts.set(id, draft);
          return reply({ draft });
        }
      }
      if (section === "action-items") {
        if (method === "GET") return reply({ items: actions.filter((item) => item.application_id === id) });
        if (method === "POST") {
          if (!String(data.title ?? "").trim() || !/^\d{4}-\d{2}-\d{2}$/u.test(String(data.due_date))) return reply({ error: "Укажи действие и срок." }, 400);
          if (actions.length >= 100) return reply({ error: "Лимит демо — 100 действий." }, 400);
          const item: CareerApplicationActionItem = { id: uuid(), application_id: id, title: String(data.title).slice(0, 300), due_date: String(data.due_date), status: "planned", created_at: stamp(), updated_at: stamp() };
          actions.push(item);
          return reply({ item }, 201);
        }
        const item = actions.find((entry) => entry.id === childId && entry.application_id === id);
        if (!item) return reply({ error: "Шаг не найден." }, 404);
        if (method === "PATCH") {
          if (data.status !== undefined) {
            if (!["planned", "completed", "cancelled"].includes(String(data.status))) return reply({ error: "Неизвестный статус." }, 400);
            item.status = data.status as CareerApplicationActionItem["status"];
          }
          if (data.title !== undefined) item.title = String(data.title).slice(0, 300);
          if (data.due_date !== undefined) item.due_date = String(data.due_date);
          item.updated_at = stamp();
          return reply({ item });
        }
      }
    }
    if (method === "GET" && path === "/api/conversations/history") {
      const career = url.searchParams.get("workspace") === "career";
      return reply({ conversations: conversations.filter((item) => item.id.startsWith("entropy-career-") === career), has_more: false, next_cursor: null });
    }
    const conversationMatch = path.match(/^\/api\/conversations\/([^/]+)$/u);
    if (method === "GET" && conversationMatch) {
      const conversation = conversations.find((item) => item.id === decodeURIComponent(conversationMatch[1]));
      return conversation ? reply({ conversation, messages: messages.filter((item) => item.conversation_id === conversation.id) }) : reply({ error: "Диалог не найден." }, 404);
    }
    if (method === "POST" && path === "/api/chat") {
      const requestId = String(data.request_id ?? "");
      if (!requestId || requestId.length > 100) return reply({ error: "Нужен идентификатор запроса." }, 400);
      const identity = JSON.stringify([data.message, data.workspace, data.conversation_id, data.output_token_limits, data.follow_up_task_id, data.timezone_offset_minutes]);
      const previous = requests.get(requestId);
      if (previous) return previous.identity === identity ? reply(previous.accepted, 202) : reply({ error: "Идентификатор уже используется для другого сообщения." }, 409);
      if (!String(data.message ?? "").trim()) return reply({ error: "Напиши сообщение." }, 400);
      if (messages.length >= 200) return reply({ error: "Сценарий заполнен. Нажми «Сбросить сценарий»." }, 429);
      const career = data.workspace === "career";
      const conversationId = String(data.conversation_id || (career ? "entropy-career-" : "") + uuid());
      const turnId = uuid();
      let conversation = conversations.find((item) => item.id === conversationId);
      if (!conversation) {
        conversation = { id: conversationId, title: String(data.message).slice(0, 56), created_at: stamp(), updated_at: stamp() };
        conversations.unshift(conversation);
      }
      conversation.updated_at = stamp();
      messages.push({ id: messages.length + 1, conversation_id: conversationId, speaker: "user", body: String(data.message), created_at: stamp(), turn_id: turnId, client_request_id: requestId });
      const technical = !career && /код|файл|исправ|реализ|разработ|bug|implement|refactor/iu.test(String(data.message));
      let taskId: string | null = null;
      if (technical) {
        taskId = uuid();
        const result = "Демонстрационная передача Veltrics: уточнить результат, подготовить ограниченное изменение, проверить его. Реальная модель и инструменты не запускались; файлы не изменялись.";
        tasks.unshift({ id: taskId, conversation_id: conversationId, request: String(data.message), status: "completed", created_at: stamp(), updated_at: stamp(), result, review_status: "completed", review_verdict: "demo_review" });
        taskEvents.set(taskId, [
          { id: 1, task_id: taskId, actor: "entropy", detail: "Демо: задача выделена из запроса.", event_type: "planning", created_at: stamp() },
          { id: 2, task_id: taskId, actor: "veltrics", detail: result, event_type: "completed", created_at: stamp() },
          { id: 3, task_id: taskId, actor: "psyche", detail: "Синтетическая проверка. Независимый модельный анализ не выполнялся.", event_type: "review_completed", created_at: stamp() },
        ]);
        addEvent("veltrics", "demo_handoff", result, taskId);
      }
      messages.push({ id: messages.length + 1, conversation_id: conversationId, speaker: "entropy", body: demoAnswer(String(data.message), career ? "career" : "general"), created_at: stamp(), turn_id: turnId, task_id: taskId });
      turns.unshift({ id: turnId, conversation_id: conversationId, request: String(data.message), status: "completed", job_status: "completed", created_at: stamp(), updated_at: stamp(), task_id: taskId, error: null });
      addEvent("entropy", "demo_response", "Показан синтетический ответ в текущем браузере.", turnId);
      const accepted = { conversation_id: conversationId, turn_id: turnId };
      requests.set(requestId, { identity, accepted });
      return reply(accepted, 202);
    }
    const taskMatch = path.match(/^\/api\/tasks\/([^/]+)$/u);
    if (method === "GET" && taskMatch) {
      const task = tasks.find((item) => item.id === taskMatch[1]);
      return task ? reply({ task, events: taskEvents.get(task.id) ?? [] }) : reply({ error: "Задача не найдена." }, 404);
    }
    if (method === "GET" && path === "/api/observability/events") return reply({
      api_contract_version: API_CONTRACT_VERSION, events, runtime_mode: "local-demo",
      rag_configured: false, n8n_configured: false, telegram_configured: false,
      summary: { events_today: events.length, orders_today: orders.size, failed_today: 0, completed_workflows_today: 0, active_workflows: 0, active_agents: 0 },
    });
    if (method === "GET" && path === "/api/miniapp/catalog") return reply({ api_contract_version: API_CONTRACT_VERSION, products, telegram_configured: false, preview_enabled: true });
    if (method === "POST" && path === "/api/miniapp/orders") {
      const id = String(data.request_id ?? "");
      if (!id || id.length > 100) return reply({ error: "Нужен идентификатор заказа." }, 400);
      const previous = orders.get(id);
      if (previous) return previous.productId === data.product_id ? reply({ ...previous.result, replayed: true }) : reply({ error: "Идентификатор уже используется для другого заказа." }, 409);
      if (orders.size >= 100) return reply({ error: "Лимит демо — 100 заказов. Сбрось сценарий." }, 429);
      const product = products.find((item) => item.id === data.product_id);
      if (!product) return reply({ error: "Продукт не найден." }, 404);
      const result = {
        replayed: false, order: { id: uuid(), product_id: product.id, product_name: product.title, status: "demo", created_at: stamp() },
        workflow: { status: "not_configured", configured: false, message: "Демо-заявка сохранена только в этом сценарии. Сообщения и платежи не отправляются." },
        payment: { status: "not_implemented" },
      };
      orders.set(id, { productId: product.id, result });
      addEvent("miniapp_preview", "order.created", "Тестовый заказ: " + product.title,
        result.order.id);
      return reply(result, 201);
    }
    return reply({ error: "Этот запрос недоступен в публичном демо. Рабочий API не вызывался." }, 404);
  }

  const fetchAndRemember: typeof fetch = async (input, init) => {
    const response = await fetchDemo(input, init);
    if (response.ok && storage) {
      try {
        const serialized = JSON.stringify({ version: 1, lists,
          maps: Object.fromEntries(Object.entries(maps).map(([name, map]) => [name, [...map]])) });
        if (serialized.length <= 2_000_000) storage.setItem(DEMO_SCENARIO_STORAGE_KEY, serialized);
        else storage.removeItem(DEMO_SCENARIO_STORAGE_KEY);
      } catch { /* In-memory demo still works when storage is unavailable/full. */ }
    }
    return response;
  };
  return { fetch: fetchAndRemember };
}

let activeDemo: ReturnType<typeof createDemoApi> | null = null;
export const demoFetch: typeof fetch = async (input, init) => {
  if (!activeDemo) {
    let storage: Storage | undefined;
    try { storage = window.sessionStorage; } catch { /* Private browsing may deny storage. */ }
    activeDemo = createDemoApi(undefined, storage);
  }
  return activeDemo.fetch(input, init);
};
