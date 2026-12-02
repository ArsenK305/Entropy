const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "observability-utils.ts");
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
runModule(moduleRecord.exports, require, moduleRecord);

const {
  observabilityActorLabel,
  observabilityActivityLabel,
  observabilityEventDetail,
  observabilityEventLabel,
  observabilityEventUrl,
} = moduleRecord.exports;
const event = (event_type, detail, status = "completed") => ({
  id: 12,
  correlation_id: null,
  source: "rag",
  event_type,
  status,
  detail,
  created_at: "2026-11-15T08:00:00Z",
});

assert.equal(observabilityActorLabel("telegram_miniapp"), "Telegram Mini App");
assert.equal(observabilityActorLabel("workspace_agent"), "Локальный агент Entropy");
assert.equal(observabilityActorLabel("unknown-internal-source"), "Сервис", "unknown source IDs should not leak to the UI");
assert.equal(observabilityEventLabel("rag.search.completed"), "RAG-поиск завершён");
assert.equal(observabilityEventLabel("rag.search.empty"), "Подходящие материалы RAG не найдены");
assert.equal(observabilityEventLabel("rag.search.failed"), "Ошибка поиска RAG");
assert.equal(observabilityEventLabel("chat.turn.failed"), "Entropy не обработала сообщение");
assert.equal(observabilityEventLabel("workspace_agent.proposal.prepared"), "Diff подготовлен к проверке");
assert.equal(observabilityEventLabel("unknown.internal.event"), "Событие системы");

const localAgentEvent = {
  ...event("workspace_agent.proposal.prepared", "edit", "waiting"),
  source: "workspace_agent",
};
assert.equal(
  observabilityEventDetail(localAgentEvent),
  "Diff готов к проверке; файл ещё не изменён.",
);

const careerResult = observabilityEventDetail(event(
  "rag.search.completed",
  "Career RAG search completed; 4 approved reference(s) attached; source_id: private-drive-id.",
));
assert.equal(careerResult, "Карьерный поиск нашёл фрагменты профиля: 4.");
assert.ok(!careerResult.includes("private-drive-id"), "RAG source IDs should not be displayed in summaries");
assert.equal(
  observabilityEventDetail(event("rag.search.completed", "RAG search завершён: область entropy_product, найдено источников 3.")),
  "Найдено фрагментов о продукте: 3.",
);
assert.equal(
  observabilityEventDetail(event("rag.search.failed", "RAG search failed: область entropy_product, поиск временно недоступен.", "failed")),
  "Поиск материалов о продукте временно недоступен.",
);
assert.equal(
  observabilityEventDetail(event("rag.search.failed", "RAG search failed: область career, n8n вернул HTTP 500.", "failed")),
  "Карьерный поиск: n8n вернул HTTP 500. Проверь первое упавшее выполнение в Executions.",
);
assert.equal(
  observabilityEventDetail(event("rag.search.failed", "RAG search failed: область entropy_product, истёк тайм-аут обращения к n8n.", "failed")),
  "Поиск материалов о продукте: истёк тайм-аут запроса к n8n.",
);
assert.equal(
  observabilityEventDetail(event("rag.search.failed", "n8n вернул HTTP 600; token=private-value", "failed")),
  "Карьерный поиск временно недоступен; локальный профиль остаётся доступен.",
  "invalid status codes and arbitrary event detail must not appear in user-facing copy",
);
assert.equal(
  observabilityEventDetail(event("rag.search.empty", "RAG search завершён без результатов: область entropy_product.")),
  "В базе знаний о продукте не нашлось подходящих материалов.",
);
assert.equal(
  observabilityEventDetail(event("rag.search.empty", "Career RAG search completed with no approved references.")),
  "В карьерной базе не нашлось одобренных фрагментов; локальный профиль остаётся доступен.",
);

assert.equal(
  observabilityEventDetail(event("workflow.dispatch_retry", "Передача в n8n не удалась; повторная попытка через 20 с.", "waiting")),
  "Временная ошибка передачи. Повтор запланирован через 20 с.",
);
assert.equal(
  observabilityEventDetail(event("chat.turn.failed", "Обработка сообщения не завершена (RuntimeError).", "failed")),
  "Entropy не смогла завершить сообщение; проверь диалог и попробуй ещё раз.",
);
assert.equal(
  observabilityEventDetail(event("unknown.internal.event", "api_key=secret-value", "failed")),
  "Сервис сообщил об ошибке. Подробности доступны в Argus.",
  "unknown raw payloads should not appear in user-facing copy",
);
assert.equal(observabilityEventUrl(12), "/argus?event_id=12#events");
assert.equal(
  observabilityActivityLabel("RAG", careerResult, "Открыть события Argus"),
  "RAG: Карьерный поиск нашёл фрагменты профиля: 4. Открыть события Argus",
  "activity button names should not contain doubled punctuation",
);

console.log("PASS: user-facing observability labels, safe summaries, and event deep links.");
