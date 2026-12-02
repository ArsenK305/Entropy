const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourceDir = path.join(__dirname, "..", "src");
const trackerSource = fs.readFileSync(path.join(sourceDir, "CareerApplications.tsx"), "utf8");
const moduleCache = new Map();

function loadTypeScriptModule(sourcePath) {
  const absolutePath = path.resolve(sourcePath);
  if (moduleCache.has(absolutePath)) return moduleCache.get(absolutePath).exports;
  const source = fs.readFileSync(absolutePath, "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const moduleRecord = { exports: {} };
  moduleCache.set(absolutePath, moduleRecord);
  const localRequire = (specifier) => {
    if (!specifier.startsWith(".")) return require(specifier);
    return loadTypeScriptModule(path.resolve(path.dirname(absolutePath), `${specifier}.ts`));
  };
  const runModule = vm.runInThisContext(`(function (exports, require, module) {${compiled}\n})`, {
    filename: absolutePath,
  });
  runModule(moduleRecord.exports, localRequire, moduleRecord);
  return moduleRecord.exports;
}

const { careerApplicationPacketFileName, createCareerApplicationPacket } = loadTypeScriptModule(
  path.join(sourceDir, "career-application-packet.ts"),
);
const { loadCareerApplicationPacket } = loadTypeScriptModule(
  path.join(sourceDir, "career-application-packet-loader.ts"),
);

function application(overrides = {}) {
  return {
    id: "private-internal-id",
    company: "Northstar Demo",
    job_title: "Backend-разработчик",
    job_description: "Нужен Python и FastAPI.",
    source_url: "https://jobs.example/role",
    contact_name: "Демо-рекрутер",
    contact_email: "recruiter@example.test",
    contact_url: "https://social.example/recruiter",
    location: "Алматы",
    salary_range: "Не указана",
    interest_rating: 5,
    status: "interview",
    notes: "Обсудить опыт с PostgreSQL.",
    conversation_id: "private-conversation-id",
    follow_up_date: "2026-11-27",
    created_at: "2026-11-20T10:00:00Z",
    updated_at: "2026-11-21T10:00:00Z",
    ...overrides,
  };
}

const baseInput = {
  application: application(),
  activity: [{
    id: 2,
    event_type: "manual_interview",
    from_value: null,
    to_value: null,
    note: "Поговорили о команде и задачах.",
    created_at: "2026-11-21T10:00:00Z",
  }],
  activityState: "ready",
  actionItems: [{
    id: "action-private-id",
    application_id: "private-internal-id",
    title: "Подготовить вопросы команде",
    due_date: "2026-11-25",
    status: "planned",
    created_at: "2026-11-21T10:00:00Z",
    updated_at: "2026-11-21T10:00:00Z",
  }],
  actionItemsState: "ready",
  messageDraft: "Здравствуйте! Спасибо за встречу.",
  messageDraftSaved: true,
  messageDraftState: "ready",
  sourceUrl: "https://jobs.example/role",
  contactUrl: "https://social.example/recruiter",
  contactEmail: "recruiter@example.test",
};

const packet = createCareerApplicationPacket(baseInput);
assert.match(packet, /Компания: Northstar Demo/u);
assert.match(packet, /Этап в трекере: Собеседование/u);
assert.match(packet, /https:\/\/jobs\.example\/role/u);
assert.match(packet, /Описание вакансии/u);
assert.match(packet, /План действий/u);
assert.match(packet, /Подготовить вопросы команде/u);
assert.match(packet, /История вакансии/u);
assert.match(packet, /Поговорили о команде и задачах\./u);
assert.match(packet, /Черновик сообщения \(локально сохранён; не отправлен\)/u);
assert.doesNotMatch(packet, /private-internal-id|private-conversation-id|action-private-id/u);
assert.doesNotMatch(packet, /Отклик отправлен/u);

const partialPacket = createCareerApplicationPacket({
  ...baseInput,
  activity: [],
  activityState: "loading",
  actionItems: [],
  actionItemsState: "unavailable",
  messageDraft: "",
  messageDraftState: "unavailable",
});
assert.match(partialPacket, /История вакансии[\s\S]*ещё загружается и не включена/u);
assert.match(partialPacket, /План действий[\s\S]*не удалось загрузить/u);
assert.match(partialPacket, /Черновик сообщения[\s\S]*не удалось загрузить/u);

const fileName = careerApplicationPacketFileName("Bad:/Company", "Backend <API>| dev?");
assert.match(fileName, /^Entropy-отклик-Bad-Company-Backend-API-dev\.txt$/u);
assert.doesNotMatch(fileName, /[\\/:*?"<>|]/u);

assert.match(trackerSource, /Скачать карточку вакансии \(\.txt\)/u);
assert.match(trackerSource, /onClick=\{\(\) => void downloadCareerApplicationPacket\(\)\}/u);

async function testPacketLoader() {
  const calls = [];
  const loaded = await loadCareerApplicationPacket({
    api: {
      careerApplicationActivity: async (id) => {
        calls.push(`activity:${id}`);
        return { events: baseInput.activity };
      },
      careerApplicationActionItems: async (id) => {
        calls.push(`actions:${id}`);
        return { items: baseInput.actionItems };
      },
      careerApplicationMessageDraft: async (id) => {
        calls.push(`draft:${id}`);
        return { draft: { text: "Сохранённый текст" } };
      },
    },
    application: baseInput.application,
    editorDraft: "Несохранённый текст",
    editorDraftSaved: false,
    sourceUrl: baseInput.sourceUrl,
    contactUrl: baseInput.contactUrl,
    contactEmail: baseInput.contactEmail,
  });
  assert.deepEqual(calls.sort(), [
    "actions:private-internal-id",
    "activity:private-internal-id",
    "draft:private-internal-id",
  ]);
  assert.equal(loaded.partial, false);
  assert.match(loaded.content, /текущая версия; сохранение не подтверждено; не отправлен/u);
  assert.match(loaded.content, /Несохранённый текст/u);
  assert.doesNotMatch(loaded.content, /Сохранённый текст/u);

  const partial = await loadCareerApplicationPacket({
    api: {
      careerApplicationActivity: () => { throw new Error("offline"); },
      careerApplicationActionItems: async () => ({ items: [] }),
      careerApplicationMessageDraft: async () => { throw new Error("offline"); },
    },
    application: baseInput.application,
    editorDraft: null,
    editorDraftSaved: true,
    sourceUrl: baseInput.sourceUrl,
    contactUrl: baseInput.contactUrl,
    contactEmail: baseInput.contactEmail,
  });
  assert.equal(partial.partial, true);
  assert.match(partial.content, /История вакансии[\s\S]*не удалось загрузить/u);
  assert.match(partial.content, /Черновик сообщения[\s\S]*не удалось загрузить/u);

  const savedEditorDraft = await loadCareerApplicationPacket({
    api: {
      careerApplicationActivity: async () => ({ events: [] }),
      careerApplicationActionItems: async () => ({ items: [] }),
      careerApplicationMessageDraft: async () => { throw new Error("offline"); },
    },
    application: baseInput.application,
    editorDraft: "Уже сохранённый черновик",
    editorDraftSaved: true,
    sourceUrl: baseInput.sourceUrl,
    contactUrl: baseInput.contactUrl,
    contactEmail: baseInput.contactEmail,
  });
  assert.equal(savedEditorDraft.partial, false);
  assert.match(savedEditorDraft.content, /Черновик сообщения \(локально сохранён; не отправлен\)/u);
}

testPacketLoader()
  .then(() => console.log("PASS: career packet exports saved tracker data, marks unsaved drafts accurately, handles partial API failures, and sanitizes filenames."))
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
