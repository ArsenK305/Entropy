const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "conversation-utils.ts");
const source = fs.readFileSync(sourcePath, "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const moduleRecord = { exports: {} };
const runModule = vm.runInThisContext(
  `(function (exports, require, module) {${compiled}\n})`,
  { filename: sourcePath },
);
runModule(moduleRecord.exports, require, moduleRecord);

const {
  conversationTitle,
  formatConversationTime,
  isCareerConversationId,
  mergeConversationMessages,
} = moduleRecord.exports;

assert.equal(isCareerConversationId("entropy-career-workspace"), true);
assert.equal(isCareerConversationId("entropy-career-123"), true);
assert.equal(isCareerConversationId("career-123"), false);
assert.equal(isCareerConversationId("entropy-conversation-123"), false);
assert.equal(conversationTitle({ id: "entropy-career-1", title: "Мой точный заголовок" }), "Мой точный заголовок");
assert.equal(conversationTitle({ id: "entropy-career-1", title: "Разбор вакансии" }), "Сохранённый разбор");
assert.equal(conversationTitle({ id: "chat-1", title: "Разбор вакансии" }), "Сохранённый диалог");
assert.equal(conversationTitle({ id: "entropy-career-1", title: "Оцени мой профиль", created_at: "not-a-date" }), "Сохранённый разбор");
assert.match(conversationTitle({ id: "chat-1", title: "Оцени мой профиль", created_at: "2026-11-23T10:00:00Z" }), /^Диалог · /);
assert.equal(formatConversationTime(), "только что");
assert.equal(formatConversationTime("not-a-date"), "время неизвестно");
assert.match(formatConversationTime("2026-11-23T10:00:00Z"), /^\d{2}:\d{2}$/);

const message = (id, created_at, body) => ({ id, speaker: "Entropy", body, created_at });
const merged = mergeConversationMessages(
  [message("later", "2026-11-23T10:02:00Z", "old"), message("first", "2026-11-23T10:01:00Z", "first")],
  [message("later", "2026-11-23T10:02:00Z", "updated"), message("last", "2026-11-23T10:03:00Z", "last")],
);
assert.deepEqual(merged.map(({ id }) => id), ["first", "later", "last"]);
assert.equal(merged[1].body, "updated", "incoming messages replace an existing message with the same ID");

console.log("PASS: conversation identity, titles, timestamps, and message merging.");
