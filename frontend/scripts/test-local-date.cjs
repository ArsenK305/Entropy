const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "local-date.ts");
const sourceFiles = [
  "useLocalDate.ts",
  "CareerApplications.tsx",
  "useCareerApplicationCollection.ts",
  "CareerActionItemsOverview.tsx",
  "CareerApplicationActionItems.tsx",
];
const [hookSource, careerSource, collectionSource, overviewSource, actionItemsSource] =
  sourceFiles.map((file) => fs.readFileSync(
    path.join(__dirname, "..", "src", file),
    "utf8",
  ));
const compiled = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const moduleRecord = { exports: {} };
const runModule = vm.runInThisContext(`(function (exports, require, module) {${compiled}\n})`, {
  filename: sourcePath,
});
runModule(moduleRecord.exports, require, moduleRecord);

const { formatLocalDate, millisecondsUntilNextLocalDay } = moduleRecord.exports;
assert.equal(formatLocalDate(new Date(2026, 0, 3, 23, 59)), "2026-01-03");
assert.equal(formatLocalDate(new Date(2026, 10, 24, 0, 1)), "2026-11-24");
assert.equal(
  millisecondsUntilNextLocalDay(new Date(2026, 0, 3, 23, 59, 59)),
  1_100,
);
assert.equal(
  millisecondsUntilNextLocalDay(new Date(2026, 0, 3, 12, 0)),
  12 * 60 * 60 * 1_000 + 100,
);
assert.match(hookSource, /visibilitychange/u);
assert.match(hookSource, /addEventListener\("focus"/u);
assert.match(careerSource, /const today = useLocalDate\(\)/u);
assert.match(collectionSource, /\[search, filter, viewMode, asOfDate\]/u);
assert.match(overviewSource, /api\.careerActionItemsOverview\(today\)/u);
assert.match(actionItemsSource, /addCareerCalendarDays\(today,/u);

const hookPath = path.join(__dirname, "..", "src", "useLocalDate.ts");
const hookCompiled = ts.transpileModule(fs.readFileSync(hookPath, "utf8"), {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
let currentLocalDate = "2026-01-03";
let hookState;
let scheduledCallback;
let scheduledDelay;
let cleanup;
const windowListeners = new Map();
const documentListeners = new Map();
const fakeWindow = {
  setTimeout(callback, delay) {
    scheduledCallback = callback;
    scheduledDelay = delay;
    return 1;
  },
  clearTimeout() {},
  addEventListener(name, callback) { windowListeners.set(name, callback); },
  removeEventListener(name) { windowListeners.delete(name); },
};
const fakeDocument = {
  visibilityState: "visible",
  addEventListener(name, callback) { documentListeners.set(name, callback); },
  removeEventListener(name) { documentListeners.delete(name); },
};
const fakeReact = {
  useState(initialValue) {
    hookState = typeof initialValue === "function" ? initialValue() : initialValue;
    return [hookState, (update) => {
      hookState = typeof update === "function" ? update(hookState) : update;
    }];
  },
  useEffect(effect) { cleanup = effect(); },
};
const hookModule = { exports: {} };
const runHookModule = vm.runInNewContext(
  `(function (exports, require, module) {${hookCompiled}\n})`,
  { window: fakeWindow, document: fakeDocument },
  { filename: hookPath },
);
runHookModule(
  hookModule.exports,
  (name) => {
    if (name === "react") return fakeReact;
    if (name === "./local-date") {
      return {
        formatLocalDate: () => currentLocalDate,
        millisecondsUntilNextLocalDay: () => 1_100,
      };
    }
    throw new Error(`Unexpected module: ${name}`);
  },
  hookModule,
);
hookModule.exports.useLocalDate();
assert.equal(hookState, "2026-01-03");
assert.equal(scheduledDelay, 1_100);
currentLocalDate = "2026-01-04";
const midnightCheck = scheduledCallback;
midnightCheck();
assert.equal(hookState, "2026-01-04");
assert.equal(scheduledDelay, 1_100);
fakeDocument.visibilityState = "hidden";
currentLocalDate = "2026-01-05";
documentListeners.get("visibilitychange")();
assert.equal(hookState, "2026-01-04");
fakeDocument.visibilityState = "visible";
documentListeners.get("visibilitychange")();
assert.equal(hookState, "2026-01-05");
currentLocalDate = "2026-01-06";
windowListeners.get("focus")();
assert.equal(hookState, "2026-01-06");
cleanup();
assert.equal(windowListeners.size, 0);
assert.equal(documentListeners.size, 0);

console.log("PASS: local dates format correctly and schedule a safe check after local midnight.");
