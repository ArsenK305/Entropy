const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "career-application-board.ts");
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
  careerBoardCursorError,
  careerBoardMoreAction,
  mergeCareerBoardPage,
  nextCareerBoardVisibleCount,
} = moduleRecord.exports;
const application = (id, job_title = `Role ${id}`) => ({ id, job_title });
const page = (applications, has_more = false) => ({
  applications,
  total_count: 4,
  has_more,
  next_cursor: has_more ? { created_at: "2026-11-23T10:00:00Z", id: "cursor-1" } : null,
});

assert.equal(careerBoardMoreAction(20, 45, true), "reveal");
assert.equal(careerBoardMoreAction(45, 45, true), "fetch");
assert.equal(careerBoardMoreAction(45, 45, false), "none");
assert.equal(nextCareerBoardVisibleCount(20, 45, 20), 40);
assert.equal(nextCareerBoardVisibleCount(40, 45, 20), 45);
assert.equal(careerBoardCursorError(false, null), null);
assert.equal(
  careerBoardCursorError(true, null),
  "Сервер не вернул курсор для следующей страницы.",
);
const cursor = { created_at: "2026-11-23T10:00:00Z", id: "cursor-1" };
assert.equal(
  careerBoardCursorError(true, cursor, cursor),
  "Сервер не продвинул курсор страницы. Повтори загрузку этапа.",
);
assert.equal(
  careerBoardCursorError(true, { ...cursor, id: "cursor-2" }, cursor),
  null,
);

const merged = mergeCareerBoardPage(
  [application("a", "Old title"), application("b")],
  page([application("a", "Updated title"), application("c")], true),
);
assert.deepEqual(merged.map(({ id }) => id), ["a", "b", "c"]);
assert.equal(merged[0].job_title, "Updated title");

console.log("PASS: board reveals loaded cards, fetches later pages, and merges refreshed records by ID.");
