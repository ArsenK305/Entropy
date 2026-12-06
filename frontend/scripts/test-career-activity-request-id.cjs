const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { webcrypto } = require("node:crypto");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "career-activity-request-id.ts");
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
const demoModeModule = { exports: {} };
const demoModePath = path.join(__dirname, "..", "src", "demo-mode.ts");
const demoModeCompiled = ts.transpileModule(fs.readFileSync(demoModePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
vm.runInThisContext("(function(exports, require, module) {" + demoModeCompiled + "\n})")(demoModeModule.exports, require, demoModeModule);
runModule(moduleRecord.exports, (specifier) => specifier === "./demo-mode" ? demoModeModule.exports : require(specifier), moduleRecord);

const {
  PENDING_CAREER_ACTIVITY_REQUESTS_STORAGE_KEY,
  clearPendingCareerActivityRequestId,
  createCareerActivitySignature,
  getOrCreatePendingCareerActivityRequestId,
  restorePendingCareerActivityRequestIds,
} = moduleRecord.exports;

class SessionStorageMock {
  values = new Map();

  getItem(key) {
    return this.values.get(key) ?? null;
  }

  setItem(key, value) {
    this.values.set(key, value);
  }

  removeItem(key) {
    this.values.delete(key);
  }
}

async function run() {
  const storage = new SessionStorageMock();
  const signature = await createCareerActivitySignature(
    "application-1",
    "interview",
    "Discussed next steps",
    webcrypto,
  );
  assert.match(signature, /^sha256:[a-f0-9]{64}$/u);
  assert.equal(signature.includes("Discussed next steps"), false);

  const firstMap = new Map();
  const requestId = getOrCreatePendingCareerActivityRequestId(
    firstMap,
    signature,
    () => "b15e10c0-3588-4e84-b4ad-845a8cfd3a50",
    storage,
  );
  assert.equal(
    getOrCreatePendingCareerActivityRequestId(firstMap, signature, () => "unused", storage),
    requestId,
  );

  const serialized = storage.getItem(PENDING_CAREER_ACTIVITY_REQUESTS_STORAGE_KEY);
  assert.equal(serialized.includes("Discussed next steps"), false);
  const restoredMap = new Map();
  restorePendingCareerActivityRequestIds(restoredMap, storage);
  assert.equal(restoredMap.get(signature), requestId);

  clearPendingCareerActivityRequestId(restoredMap, signature, requestId, storage);
  assert.equal(restoredMap.has(signature), false);
  assert.equal(storage.getItem(PENDING_CAREER_ACTIVITY_REQUESTS_STORAGE_KEY), null);

  const memoryOnlySignature = await createCareerActivitySignature(
    "application-1",
    "contact",
    "Call recruiter",
    { subtle: { digest: async () => { throw new Error("Web Crypto unavailable"); } } },
  );
  const memoryOnlyMap = new Map();
  getOrCreatePendingCareerActivityRequestId(memoryOnlyMap, memoryOnlySignature, () => "memory-only", storage);
  assert.equal(storage.getItem(PENDING_CAREER_ACTIVITY_REQUESTS_STORAGE_KEY), null);

  console.log("PASS: activity request fingerprints, retries, reload recovery, clearing, and storage fallback.");
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
