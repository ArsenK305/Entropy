const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourceDirectory = path.join(__dirname, "..", "src");

function loadTypeScriptModule(fileName, dependencies = {}) {
  const sourcePath = path.join(sourceDirectory, fileName);
  const source = fs.readFileSync(sourcePath, "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;
  const moduleRecord = { exports: {} };
  const runModule = vm.runInThisContext(`(function (exports, require, module) {${compiled}\n})`, {
    filename: sourcePath,
  });
  runModule(moduleRecord.exports, (name) => dependencies[name] ?? require(name), moduleRecord);
  return moduleRecord.exports;
}

const observabilityUtils = loadTypeScriptModule("observability-utils.ts");
const { buildWorkspaceActivityItems } = loadTypeScriptModule("workspace-activity.ts", {
  "./observability-utils": observabilityUtils,
});

function task(id) {
  return { id, conversation_id: "conversation-1", request: `Task ${id}`, status: "completed", created_at: "2026-11-24T08:00:00Z" };
}

function systemEvent(id, correlation_id, created_at, detail = "summary") {
  return {
    id,
    correlation_id,
    source: "rag",
    event_type: "rag.search.completed",
    status: "completed",
    detail,
    created_at,
  };
}

const merged = buildWorkspaceActivityItems({
  taskActivity: {
    task: task("task-2"),
    events: [
      { id: 1, task_id: "task-2", actor: "Kars", detail: "Task created", created_at: "2026-11-24T08:01:00Z" },
      { id: 2, task_id: "task-2", actor: "Entropy", detail: "Task completed", created_at: "2026-11-24T08:04:00Z" },
    ],
  },
  systemEvents: [
    systemEvent(20, "task-1", "2026-11-24T08:02:00Z"),
    systemEvent(21, "task-2", "2026-11-24T08:03:00Z", "RAG search завершён: область career, найдено источников 4."),
    systemEvent(22, null, "2026-11-24T08:05:00Z"),
  ],
  tasks: [task("task-1"), task("task-2")],
});

assert.deepEqual(merged.map(({ key }) => key), ["task-task-2-0", "system-21", "task-task-2-1"]);
assert.equal(merged[1].taskId, "task-2");
assert.equal(merged[1].actor, "RAG");
assert.equal(merged[1].detail, "Карьерный поиск нашёл фрагменты профиля: 4.");
assert.ok(!merged.some(({ key }) => key === "system-20" || key === "system-22"), "selected task view must filter unrelated Argus events");

const general = buildWorkspaceActivityItems({
  taskActivity: null,
  systemEvents: [
    systemEvent(30, "task-1", "2026-11-24T08:00:00Z"),
    systemEvent(31, "unknown-task", "2026-11-24T08:01:00Z"),
  ],
  tasks: [task("task-1")],
});
assert.equal(general[0].taskId, "task-1", "known correlation IDs should link to their task");
assert.equal(general[1].taskId, null, "unknown correlation IDs should not create task links");

const capped = buildWorkspaceActivityItems({
  taskActivity: null,
  systemEvents: Array.from({ length: 15 }, (_, index) => systemEvent(
    index + 1,
    null,
    `2026-11-24T08:${String(index).padStart(2, "0")}:00Z`,
  )),
  tasks: [],
});
assert.equal(capped.length, 12);
assert.equal(capped[0].eventId, 4, "activity should keep the 12 newest events in chronological order");
assert.equal(capped.at(-1).eventId, 15);

console.log("PASS: workspace activity merging, task filtering, deep links, and recency cap.");
