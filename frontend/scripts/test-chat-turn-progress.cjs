const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "chat-turn-progress.ts");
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

const { chatTurnProgressLabel } = moduleRecord.exports;

assert.equal(
  chatTurnProgressLabel({ status: "thinking", job_status: "queued", queue_position: 2 }),
  "В очереди · позиция 2",
);
assert.equal(
  chatTurnProgressLabel({ status: "thinking", job_status: "queued", queue_position: null }),
  "В очереди",
);
assert.equal(
  chatTurnProgressLabel({ status: "thinking", job_status: "running", queue_position: null }),
  "Entropy готовит ответ…",
);
assert.equal(
  chatTurnProgressLabel({ status: "delegating", job_status: "running", queue_position: null }),
  "Entropy передал задачу Veltrics…",
);
assert.equal(
  chatTurnProgressLabel({ status: "thinking" }),
  "Entropy думает…",
  "legacy turns without a persisted job should keep the existing status label",
);

console.log("PASS: queued, running, delegated, and legacy chat turn progress labels.");
