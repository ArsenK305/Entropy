const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "career-application-pagination.ts");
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

const { collectAllCareerApplications } = moduleRecord.exports;
const cursor = (id) => ({ created_at: `2026-11-${id}T00:00:00Z`, id });
const application = (id) => ({ id, company: id });
const page = (ids, has_more, next_cursor) => ({
  applications: ids.map(application),
  has_more,
  next_cursor,
  total_count: 3,
});

async function run() {
  const requested = [];
  const results = await collectAllCareerApplications(
    page(["first"], true, cursor("first")),
    async (nextCursor) => {
      requested.push(nextCursor.id);
      return requested.length === 1
        ? page(["second"], true, cursor("second"))
        : page(["third"], false, null);
    },
  );
  assert.deepEqual(requested, ["first", "second"]);
  assert.deepEqual(results.map(({ id }) => id), ["first", "second", "third"]);

  await assert.rejects(
    collectAllCareerApplications(page(["first"], true, null), async () => page([], false, null)),
    /не вернул курсор/u,
  );

  let repeatedCursorRequests = 0;
  await assert.rejects(
    collectAllCareerApplications(page(["first"], true, cursor("first")), async () => {
      repeatedCursorRequests += 1;
      return page(["second"], true, cursor("first"));
    }),
    /не продвинул курсор/u,
  );
  assert.equal(repeatedCursorRequests, 1);

  let cycleRequests = 0;
  await assert.rejects(
    collectAllCareerApplications(page(["first"], true, cursor("first")), async () => {
      cycleRequests += 1;
      return cycleRequests === 1
        ? page(["second"], true, cursor("second"))
        : page(["third"], true, cursor("first"));
    }),
    /повторил курсор/u,
  );
  assert.equal(cycleRequests, 2);

  console.log("PASS: career pagination collects pages and stops repeated or missing cursors.");
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
