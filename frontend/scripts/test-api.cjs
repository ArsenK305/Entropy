const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { webcrypto } = require("node:crypto");
const ts = require("typescript");

const contractSourcePath = path.join(__dirname, "..", "src", "api-contract.ts");
const contractSource = fs.readFileSync(contractSourcePath, "utf8");
const contractCompiled = ts.transpileModule(contractSource, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const contractModule = { exports: {} };
const runContractModule = vm.runInThisContext("(function (exports, require, module) {" + contractCompiled + "\n})", {
  filename: contractSourcePath,
});
runContractModule(contractModule.exports, require, contractModule);

const demoModeRecord = { exports: {} };
const demoModeSource = fs.readFileSync(path.join(__dirname, "..", "src", "demo-mode.ts"), "utf8");
const demoModeCompiled = ts.transpileModule(demoModeSource, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
vm.runInThisContext("(function(exports, require, module) {" + demoModeCompiled + "\n})")(demoModeRecord.exports, require, demoModeRecord);

const sessionStorageSourcePath = path.join(__dirname, "..", "src", "auth", "sessionStorage.ts");
const sessionStorageSource = fs.readFileSync(sessionStorageSourcePath, "utf8");
const sessionStorageCompiled = ts.transpileModule(sessionStorageSource, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const sessionStorageModule = { exports: {} };
const runSessionStorageModule = vm.runInThisContext("(function (exports, require, module) {" + sessionStorageCompiled + "\n})", {
  filename: sessionStorageSourcePath,
});
runSessionStorageModule(
  sessionStorageModule.exports,
  (specifier) => specifier === "../api-contract" ? contractModule.exports : specifier === "../demo-mode" ? demoModeRecord.exports : require(specifier),
  sessionStorageModule,
);

const sourcePath = path.join(__dirname, "..", "src", "api.ts");
const source = fs.readFileSync(sourcePath, "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const moduleRecord = { exports: {} };
const runModule = vm.runInThisContext("(function (exports, require, module) {" + compiled + "\n})", {
  filename: sourcePath,
});
runModule(
  moduleRecord.exports,
  (specifier) => {
    if (specifier === "./api-contract") return contractModule.exports;
    if (specifier === "./demo-mode") return demoModeRecord.exports;
    if (specifier === "./auth/sessionStorage") return sessionStorageModule.exports;
    return require(specifier);
  },
  moduleRecord,
);

const { API_CONTRACT_HEADER, API_CONTRACT_VERSION, ApiError, api } = moduleRecord.exports;
const { AUTH_REQUIRED_HEADER } = contractModule.exports;
const { AUTH_SESSION_RECHECK_EVENT } = sessionStorageModule.exports;
const appSourcePath = path.join(__dirname, "..", "src", "App.tsx");
const appSource = fs.readFileSync(appSourcePath, "utf8");
assert.ok(
  appSource.includes('{loadError && <div className="activity-detail-error workspace-refresh-error"'),
  "An initial backend failure must be visible even before the first state snapshot.",
);
assert.ok(appSource.includes('onClick={() => openHelp("connection")}'), "The connection warning should open the existing connection guide.");
assert.ok(appSource.includes("Проверь, что backend Entropy запущен."), "Recovery copy must not assume the user started Python directly.");
const helpDialogPath = path.join(__dirname, "..", "src", "WorkspaceHelpDialog.tsx");
const helpDialogSource = fs.readFileSync(helpDialogPath, "utf8");
assert.ok(helpDialogSource.includes("loadError === API_CONTRACT_MISMATCH_MESSAGE"), "The stale backend recovery instructions should only appear for an API contract mismatch.");
assert.ok(helpDialogSource.includes("inspect_local_services.ps1"), "The stale backend guide should point to the read-only local service inspector.");
assert.ok(helpDialogSource.includes(".venv\\Scripts\\python.exe -u app.py"), "The stale backend guide should show the local restart command.");
assert.equal((helpDialogSource.match(/<CopyableCommand[\s\S]*?label=/gu) || []).length, 5, "Recovery and local-agent commands should have copy buttons.");
assert.ok(helpDialogSource.includes("ENTROPY · ЛОКАЛЬНЫЙ АГЕНТ"), "The help dialog should explain how to run the local file-editing agent.");
assert.ok(helpDialogSource.includes("/apply ID"), "The local-agent guide must explain that writing a diff needs explicit approval.");
assert.ok(helpDialogSource.includes("Не используй публичный EntropyShop"), "The local agent must be clearly separated from the public shop bot.");
const workspaceWidgetsPath = path.join(__dirname, "..", "src", "WorkspaceWidgets.tsx");
const workspaceWidgetsSource = fs.readFileSync(workspaceWidgetsPath, "utf8");
assert.ok(workspaceWidgetsSource.includes("copyTextToClipboard(command)"), "Recovery commands should use the shared clipboard helper.");
const clipboardSourcePath = path.join(__dirname, "..", "src", "clipboard.ts");
const clipboardSource = fs.readFileSync(clipboardSourcePath, "utf8");
assert.ok(clipboardSource.includes("navigator.clipboard?.writeText"), "The shared clipboard helper should detect unavailable browser clipboard access.");
const chatRequestIdSourcePath = path.join(__dirname, "..", "src", "chat-request-id.ts");
const chatRequestIdSource = fs.readFileSync(chatRequestIdSourcePath, "utf8");
const chatRequestIdCompiled = ts.transpileModule(chatRequestIdSource, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const chatRequestIdModule = { exports: {} };
const runChatRequestIdModule = vm.runInThisContext(`(function (exports, require, module) {${chatRequestIdCompiled}\n})`, {
  filename: chatRequestIdSourcePath,
});
runChatRequestIdModule(chatRequestIdModule.exports, (specifier) => specifier === "./demo-mode" ? demoModeRecord.exports : require(specifier), chatRequestIdModule);
const {
  clearPendingChatRequestId,
  clearConfirmedChatRequestIds,
  createChatRequestSignature,
  getOrCreatePendingChatRequestId,
  MAX_PENDING_CHAT_REQUESTS,
  PENDING_CHAT_REQUESTS_STORAGE_KEY,
  restorePendingChatRequestIds,
} = chatRequestIdModule.exports;

function testPendingChatRequestIds() {
  const pending = new Map();
  let created = 0;
  const createId = () => `request-${++created}`;
  const first = getOrCreatePendingChatRequestId(pending, "conversation-a:one", createId);
  assert.equal(getOrCreatePendingChatRequestId(pending, "conversation-a:one", createId), first);
  const second = getOrCreatePendingChatRequestId(pending, "conversation-b:one", createId);
  assert.notEqual(second, first);
  assert.equal(pending.size, 2);
  clearPendingChatRequestId(pending, "conversation-a:one", "different-id");
  assert.equal(pending.get("conversation-a:one"), first);
  clearPendingChatRequestId(pending, "conversation-a:one", first);
  assert.equal(pending.has("conversation-a:one"), false);

  for (let index = 0; index < MAX_PENDING_CHAT_REQUESTS + 1; index += 1) {
    getOrCreatePendingChatRequestId(pending, `signature-${index}`, createId);
  }
  assert.equal(pending.size, MAX_PENDING_CHAT_REQUESTS);
  assert.equal(pending.has("conversation-b:one"), false);
}

function createMemoryStorage() {
  const values = new Map();
  return {
    getItem: (key) => values.has(key) ? values.get(key) : null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  };
}

function testChatRequestIdIsClearedOnlyAfterTranscriptConfirmsPersistence() {
  const acceptedRequest = appSource.indexOf(
    "const result = await api.send({ ...requestPayload, request_id: clientRequestId });",
  );
  assert.notEqual(acceptedRequest, -1, "Chat send should keep a recognizable acceptance boundary.");

  const transcriptRequest = appSource.indexOf(
    "const { conversation, messages } = await api.messages(result.conversation_id);",
    acceptedRequest,
  );
  assert.ok(transcriptRequest > acceptedRequest, "The accepted chat turn should reload its persisted transcript.");
  const beforeTranscript = appSource.slice(acceptedRequest, transcriptRequest);
  assert.doesNotMatch(
    beforeTranscript,
    /clearPendingChatRequestId|clearConfirmedChatRequestIds/u,
    "An HTTP acceptance is not proof that the client received the persisted transcript.",
  );
  assert.ok(
    appSource.indexOf("clearConfirmedChatRequestIds(", transcriptRequest) > transcriptRequest,
    "Pending retries should be cleared only after loading messages that carry their request IDs.",
  );
}

async function testPendingChatRequestPersistence() {
  const storage = createMemoryStorage();
  const payload = {
    message: "Private vacancy details must not be written to browser storage",
    conversation_id: "conversation-retry",
    workspace: "career",
  };
  const signature = await createChatRequestSignature(payload, webcrypto);
  assert.match(signature, /^sha256:[a-f0-9]{64}$/u);

  const pending = new Map();
  const requestId = "00000000-0000-4000-8000-000000000001";
  assert.equal(getOrCreatePendingChatRequestId(pending, signature, () => requestId, storage), requestId);
  const storedValue = storage.getItem(PENDING_CHAT_REQUESTS_STORAGE_KEY);
  assert.ok(storedValue);
  assert.equal(storedValue.includes(payload.message), false);

  const restored = new Map();
  restorePendingChatRequestIds(restored, storage);
  assert.equal(restored.get(signature), requestId);
  assert.equal(
    getOrCreatePendingChatRequestId(restored, signature, () => { throw new Error("A reload retry must reuse its ID."); }, storage),
    requestId,
  );
  assert.equal(storage.getItem(PENDING_CHAT_REQUESTS_STORAGE_KEY)?.includes(requestId), true);
  clearConfirmedChatRequestIds(restored, [{ client_request_id: requestId }], storage);
  assert.equal(storage.getItem(PENDING_CHAT_REQUESTS_STORAGE_KEY), null);
}

async function testCareerRetryIdentitySurvivesLocalMidnight() {
  const payloadMatch = appSource.match(/const requestPayload = (\{[\s\S]*?\n    \});/u);
  assert.ok(payloadMatch, "The chat request payload must have a recognizable construction boundary.");
  function payloadAt(instant) {
    class BrowserDate extends Date {
      constructor() { super(instant); }
      getTimezoneOffset() { return -300; }
    }
    return vm.runInNewContext(`(${payloadMatch[1]})`, {
      message: "What should I do next?",
      requestedId: "entropy-career-retry-midnight",
      requestWorkspace: "career",
      tokenLimits: { entropy: 1200, veltrics: 800, psyche: 600 },
      continuingTask: null,
      Date: BrowserDate,
    });
  }
  const before = payloadAt("2026-12-01T18:59:59Z");
  const after = payloadAt("2026-12-01T19:00:01Z");
  assert.equal(before.timezone_offset_minutes, -300, "Career chat must send the browser's timezone offset.");
  const firstSignature = await createChatRequestSignature(before, webcrypto);
  const retrySignature = await createChatRequestSignature(after, webcrypto);
  assert.equal(retrySignature, firstSignature, "Crossing local midnight must not create a different pending request.");
  const pending = new Map();
  const firstId = getOrCreatePendingChatRequestId(pending, firstSignature, () => "original-request");
  assert.equal(getOrCreatePendingChatRequestId(pending, retrySignature, () => {
    throw new Error("A midnight retry must reuse its original request ID.");
  }), firstId);
}

async function main() {
  testPendingChatRequestIds();
  testChatRequestIdIsClearedOnlyAfterTranscriptConfirmsPersistence();
  await testPendingChatRequestPersistence();
  await testCareerRetryIdentitySurvivesLocalMidnight();
  const originalFetch = globalThis.fetch;
  const hadWindow = Object.prototype.hasOwnProperty.call(globalThis, "window");
  const originalWindow = globalThis.window;
  const sessionEvents = new EventTarget();
  let sessionRechecks = 0;
  sessionEvents.addEventListener(AUTH_SESSION_RECHECK_EVENT, () => { sessionRechecks += 1; });
  globalThis.window = sessionEvents;
  try {
    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      json: async () => ({ api_contract_version: API_CONTRACT_VERSION }),
    });
    assert.equal((await api.state()).api_contract_version, API_CONTRACT_VERSION);

    globalThis.fetch = async () => ({
      ok: false,
      status: 401,
      headers: { get: (name) => name === API_CONTRACT_HEADER
        ? String(API_CONTRACT_VERSION)
        : name === AUTH_REQUIRED_HEADER ? "true" : null },
      json: async () => ({ error: "Сеанс истёк." }),
    });
    await assert.rejects(api.state(), (error) => error.status === 401);
    assert.equal(sessionRechecks, 1, "A backend 401 must request a cookie-session recheck.");

    globalThis.fetch = async () => ({
      ok: false,
      status: 403,
      headers: { get: (name) => name === API_CONTRACT_HEADER ? String(API_CONTRACT_VERSION) : null },
      json: async () => ({ error: "Доступ запрещён." }),
    });
    await assert.rejects(api.state(), (error) => error.status === 403);
    assert.equal(sessionRechecks, 1, "A permission 403 must not trigger a session recheck.");

    globalThis.fetch = async () => ({
      ok: false,
      status: 401,
      headers: { get: (name) => name === API_CONTRACT_HEADER ? String(API_CONTRACT_VERSION) : null },
      json: async () => ({ error: "Не удалось подтвердить запуск из Telegram." }),
    });
    await assert.rejects(
      api.createMiniAppOrder("entropy-box", "invalid-init-data", "11111111-1111-4111-8111-111111111111"),
      (error) => error.status === 401,
    );
    assert.equal(sessionRechecks, 1, "A domain-specific 401 must not be mistaken for an expired Entropy session.");

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      json: async () => ({ api_contract_version: API_CONTRACT_VERSION, events: [], summary: {} }),
    });
    assert.equal((await api.observability()).api_contract_version, API_CONTRACT_VERSION);

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      json: async () => ({ api_contract_version: API_CONTRACT_VERSION, products: [] }),
    });
    assert.equal((await api.miniappCatalog()).api_contract_version, API_CONTRACT_VERSION);

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      json: async () => ({ mode: "local-demo" }),
    });
    await assert.rejects(
      api.state(),
      /Backend использует несовместимую версию API/u,
    );

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      json: async () => ({ events: [], summary: {} }),
    });
    await assert.rejects(
      api.observability(),
      /Backend использует несовместимую версию API/u,
    );

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      json: async () => ({ products: [] }),
    });
    await assert.rejects(
      api.miniappCatalog(),
      /Backend использует несовместимую версию API/u,
    );

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      json: async () => ({ api_contract_version: API_CONTRACT_VERSION + 1, events: [], summary: {} }),
    });
    await assert.rejects(
      api.observability(),
      /Backend использует несовместимую версию API/u,
    );

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      json: async () => ({ api_contract_version: API_CONTRACT_VERSION + 1 }),
    });
    await assert.rejects(
      api.state(),
      /Backend использует несовместимую версию API/u,
    );

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      headers: { get: (name) => name === API_CONTRACT_HEADER ? String(API_CONTRACT_VERSION) : null },
      json: async () => ({ workspace: "career", sources: [], dynamic_sources: [] }),
    });
    assert.equal((await api.memory("career")).workspace, "career");

    let savedMemoryRequest;
    globalThis.fetch = async (input, options) => {
      savedMemoryRequest = { input, options };
      return {
        ok: true,
        status: 200,
        headers: { get: (name) => name === API_CONTRACT_HEADER ? String(API_CONTRACT_VERSION) : null },
        json: async () => ({ source_id: "career-profile", content_revision: "a".repeat(64), byte_length: 12 }),
      };
    };
    const savedMemory = await api.saveMemoryContent("career-profile", "My profile", "b".repeat(64));
    assert.equal(savedMemory.source_id, "career-profile");
    assert.equal(savedMemoryRequest.input, "/api/memory/content");
    assert.equal(savedMemoryRequest.options.method, "POST");
    assert.deepEqual(JSON.parse(savedMemoryRequest.options.body), {
      source_id: "career-profile",
      content: "My profile",
      expected_revision: "b".repeat(64),
    });

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      headers: { get: () => null },
      json: async () => ({ workspace: "career", sources: [], dynamic_sources: [] }),
    });
    await assert.rejects(
      api.memory("career"),
      /Backend использует несовместимую версию API/u,
    );

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      headers: { get: (name) => name === API_CONTRACT_HEADER ? `0x${API_CONTRACT_VERSION.toString(16)}` : null },
      json: async () => ({ workspace: "career", sources: [], dynamic_sources: [] }),
    });
    await assert.rejects(
      api.memory("career"),
      /Backend использует несовместимую версию API/u,
      "The contract version must use its canonical decimal header representation.",
    );

    globalThis.fetch = async () => ({
      ok: false,
      status: 404,
      headers: { get: () => null },
      json: async () => ({ error: "Not found" }),
    });
    await assert.rejects(
      api.send({
        message: "Проверка совместимости",
        conversation_id: "conversation-1",
        workspace: "general",
        output_token_limits: { entropy: 1200, veltrics: 800, psyche: 600 },
        request_id: "11111111-1111-4111-8111-111111111111",
      }),
      /Backend использует несовместимую версию API/u,
      "A stale backend error must be identified before its old payload is shown.",
    );

    globalThis.fetch = async () => { throw new TypeError("fetch failed"); };
    await assert.rejects(
      api.state(),
      /Не удалось связаться с backend\. Проверь подключение и работу Entropy\./u,
    );

    globalThis.fetch = async () => {
      throw new DOMException("Signal timed out", "TimeoutError");
    };
    await assert.rejects(api.state(), /Backend не ответил за 10 секунд/u);

    globalThis.fetch = async () => ({
      ok: false,
      status: 503,
      json: async () => ({ error: "База данных Entropy недоступна." }),
    });
    await assert.rejects(api.state(), (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 503);
      assert.match(error.message, /База данных Entropy недоступна\./u);
      return true;
    });

    globalThis.fetch = async () => ({
      ok: false,
      status: 429,
      json: async () => ({ error: "Очередь Entropy занята." }),
    });
    await assert.rejects(api.send({
      message: "Пример вопроса",
      conversation_id: "conversation-1",
      workspace: "general",
      output_token_limits: { entropy: 1200, veltrics: 800, psyche: 600 },
    }), (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 429);
      assert.match(error.message, /Очередь Entropy занята\./u);
      return true;
    });

    globalThis.fetch = async () => ({
      ok: false,
      status: 409,
      json: async () => ({ error: "В этом диалоге уже обрабатывается запрос." }),
    });
    await assert.rejects(api.send({
      message: "Ещё один вопрос",
      conversation_id: "conversation-1",
      workspace: "general",
      output_token_limits: { entropy: 1200, veltrics: 800, psyche: 600 },
    }), (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 409);
      assert.match(error.message, /уже обрабатывается/u);
      return true;
    });

    globalThis.fetch = async () => ({
      ok: false,
      status: 403,
      json: async () => ({ error: "Запрос разрешён только из локального рабочего пространства." }),
    });
    await assert.rejects(api.send({
      message: "Не теряй этот черновик",
      conversation_id: "conversation-1",
      workspace: "general",
      output_token_limits: { entropy: 1200, veltrics: 800, psyche: 600 },
    }), (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 403);
      assert.match(error.message, /локального рабочего пространства/u);
      return true;
    });

    globalThis.fetch = async () => ({
      ok: true,
      status: 200,
      json: async () => { throw new SyntaxError("invalid JSON"); },
    });
    await assert.rejects(api.state(), /пустой или некорректный ответ/u);

    let requestedUrl = "";
    let requestedOptions;
    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({ conversations: [], has_more: false, next_cursor: null }),
      };
    };
    await api.conversationHistory("career", {
      updated_at: "2026-11-02T00:00:00+00:00",
      id: "entropy-career-older / 1",
    });
    const query = new URL(requestedUrl, "http://localhost").searchParams;
    assert.equal(new URL(requestedUrl, "http://localhost").pathname, "/api/conversations/history");
    assert.equal(query.get("workspace"), "career");
    assert.equal(query.get("before_updated_at"), "2026-11-02T00:00:00+00:00");
    assert.equal(query.get("before_id"), "entropy-career-older / 1");
    assert.equal(requestedOptions.cache, "no-store");

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 202,
        json: async () => ({ conversation_id: "conversation-1", turn_id: "turn-1" }),
      };
    };
    const chatResult = await api.send({
      message: "Review this request",
      conversation_id: "conversation-1",
      workspace: "general",
      output_token_limits: { entropy: 1200, veltrics: 800, psyche: 600 },
      request_id: "11111111-1111-4111-8111-111111111111",
    });
    assert.equal(new URL(requestedUrl, "http://localhost").pathname, "/api/chat");
    assert.equal(requestedOptions.method, "POST");
    assert.equal(JSON.parse(requestedOptions.body).request_id, "11111111-1111-4111-8111-111111111111");
    assert.deepEqual(chatResult, { conversation_id: "conversation-1", turn_id: "turn-1" });

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({ applications: [], has_more: false, next_cursor: null, total_count: 0 }),
      };
    };
    await api.careerApplications({
      created_at: "2026-11-14T23:00:00+00:00",
      id: "00000000-0000-0000-0000-000000000001",
    });
    const applicationQuery = new URL(requestedUrl, "http://localhost").searchParams;
    assert.equal(new URL(requestedUrl, "http://localhost").pathname, "/api/career/applications");
    assert.equal(applicationQuery.get("before_created_at"), "2026-11-14T23:00:00+00:00");
    assert.equal(applicationQuery.get("before_id"), "00000000-0000-0000-0000-000000000001");
    assert.equal(applicationQuery.has("before_updated_at"), false);
    assert.equal(requestedOptions.cache, "no-store");

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({ applications: [], has_more: false, next_cursor: null, total_count: 0 }),
      };
    };
    await api.careerApplications(null, {
      search: "  Алия  ",
      filter: "follow_up",
      as_of_date: "2026-11-15",
    });
    const filteredApplicationsUrl = new URL(requestedUrl, "http://localhost");
    assert.equal(filteredApplicationsUrl.searchParams.get("search"), "Алия");
    assert.equal(filteredApplicationsUrl.searchParams.get("filter"), "follow_up");
    assert.equal(filteredApplicationsUrl.searchParams.get("as_of_date"), "2026-11-15");
    assert.equal(requestedOptions.cache, "no-store");

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({ applications: [], has_more: false, next_cursor: null, total_count: 0 }),
      };
    };
    await api.careerApplications(null, {
      filter: "follow_up_week",
      as_of_date: "2026-11-15",
    });
    const upcomingApplicationsUrl = new URL(requestedUrl, "http://localhost");
    assert.equal(upcomingApplicationsUrl.searchParams.get("filter"), "follow_up_week");
    assert.equal(upcomingApplicationsUrl.searchParams.get("as_of_date"), "2026-11-15");
    assert.equal(requestedOptions.cache, "no-store");

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({ applications: [], has_more: false, next_cursor: null, total_count: 0 }),
      };
    };
    await api.careerApplications(null, {
      conversation_id: "entropy-career-target",
      limit: 1,
    });
    const linkedApplicationsUrl = new URL(requestedUrl, "http://localhost");
    assert.equal(linkedApplicationsUrl.searchParams.get("conversation_id"), "entropy-career-target");
    assert.equal(linkedApplicationsUrl.searchParams.get("limit"), "1");
    assert.equal(requestedOptions.cache, "no-store");

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({
          total_count: 3,
          status_counts: { saved: 1, preparing: 0, applied: 1, interview: 0, offer: 1, rejected: 0, no_response: 0, withdrawn: 0, archived: 0 },
          due_follow_up_count: 1,
          upcoming_follow_up_count: 2,
          reached_stages: { submitted_count: 2, interview_count: 0, offer_count: 1 },
          as_of_date: "2026-11-15",
        }),
      };
    };
    await api.careerApplicationSummary("2026-11-15");
    const summaryUrl = new URL(requestedUrl, "http://localhost");
    assert.equal(summaryUrl.pathname, "/api/career/applications/summary");
    assert.equal(summaryUrl.searchParams.get("as_of_date"), "2026-11-15");
    assert.equal(requestedOptions.cache, "no-store");

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({
          items: [],
          planned_count: 4,
          due_count: 1,
          upcoming_count: 2,
          as_of_date: "2026-11-15",
        }),
      };
    };
    const actionOverview = await api.careerActionItemsOverview("2026-11-15", 5);
    const actionOverviewUrl = new URL(requestedUrl, "http://localhost");
    assert.equal(actionOverviewUrl.pathname, "/api/career/action-items");
    assert.equal(actionOverviewUrl.searchParams.get("as_of_date"), "2026-11-15");
    assert.equal(actionOverviewUrl.searchParams.get("limit"), "5");
    assert.equal(actionOverview.planned_count, 4);
    assert.equal(requestedOptions.cache, "no-store");

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({
          item: {
            id: "action / id",
            application_id: "app / id",
            title: "Проверить статус вакансии",
            due_date: "2026-12-02",
            status: "planned",
          },
        }),
      };
    };
    const editedAction = await api.updateCareerApplicationActionItem(
      "app / id",
      "action / id",
      { title: "Проверить статус вакансии", due_date: "2026-12-02" },
    );
    assert.equal(
      new URL(requestedUrl, "http://localhost").pathname,
      "/api/career/applications/app%20%2F%20id/action-items/action%20%2F%20id",
    );
    assert.equal(requestedOptions.method, "PATCH");
    assert.equal(requestedOptions.headers["Content-Type"], "application/json");
    assert.deepEqual(JSON.parse(requestedOptions.body), {
      title: "Проверить статус вакансии",
      due_date: "2026-12-02",
    });
    assert.equal(editedAction.item.due_date, "2026-12-02");

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 201,
        json: async () => ({ event: { id: 8, event_type: "manual_contact", note: "Recruiter call", created_at: "2026-11-15T12:00:00+00:00" } }),
      };
    };
    await api.addCareerApplicationActivity("app / id", { activity_type: "contact", note: "Recruiter call" });
    assert.equal(new URL(requestedUrl, "http://localhost").pathname, "/api/career/applications/app%20%2F%20id/activity");
    assert.equal(requestedOptions.method, "POST");
    assert.equal(requestedOptions.headers["Content-Type"], "application/json");
    assert.deepEqual(JSON.parse(requestedOptions.body), { activity_type: "contact", note: "Recruiter call" });

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({ draft: { text: "Hello", updated_at: "2026-11-15T12:00:00+00:00" } }),
      };
    };
    const loadedDraft = await api.careerApplicationMessageDraft("app / id");
    assert.equal(new URL(requestedUrl, "http://localhost").pathname, "/api/career/applications/app%20%2F%20id/message-draft");
    assert.equal(requestedOptions.cache, "no-store");
    assert.equal(loadedDraft.draft.text, "Hello");

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({ draft: { text: "Updated", updated_at: "2026-11-15T12:01:00+00:00" } }),
      };
    };
    await api.saveCareerApplicationMessageDraft("app / id", "Updated");
    assert.equal(new URL(requestedUrl, "http://localhost").pathname, "/api/career/applications/app%20%2F%20id/message-draft");
    assert.equal(requestedOptions.method, "POST");
    assert.deepEqual(JSON.parse(requestedOptions.body), { text: "Updated" });

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({ deleted: true }),
      };
    };
    assert.deepEqual(await api.deleteCareerApplication("app / id"), { deleted: true });
    assert.equal(new URL(requestedUrl, "http://localhost").pathname, "/api/career/applications/app%20%2F%20id");
    assert.equal(requestedOptions.method, "DELETE");
    assert.equal(requestedOptions.body, undefined);

    globalThis.fetch = async (input, options) => {
      requestedUrl = String(input);
      requestedOptions = options;
      return {
        ok: true,
        status: 200,
        json: async () => ({ deleted: true }),
      };
    };
    assert.deepEqual(await api.deleteCareerApplicationMessageDraft("app / id"), { deleted: true });
    assert.equal(new URL(requestedUrl, "http://localhost").pathname, "/api/career/applications/app%20%2F%20id/message-draft");
    assert.equal(requestedOptions.method, "DELETE");
    assert.equal(requestedOptions.body, undefined);
  } finally {
    globalThis.fetch = originalFetch;
    if (hadWindow) globalThis.window = originalWindow;
    else delete globalThis.window;
  }
}

main().then(() => {
console.log("PASS: API compatibility, memory edits, chat submission, errors, cursor/filter serialization, career summaries, manual activity, local message drafts, and career deletion requests.");
}).catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
