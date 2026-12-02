const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

function loadTypeScriptModule(sourcePath, moduleRequire = require) {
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
  runModule(moduleRecord.exports, moduleRequire, moduleRecord);
  return moduleRecord.exports;
}

const contractModule = loadTypeScriptModule(path.join(__dirname, "..", "src", "api-contract.ts"));
const proxyModule = loadTypeScriptModule(
  path.join(__dirname, "..", "src", "vite-proxy-target.ts"),
  (specifier) => specifier === "./api-contract" ? contractModule : require(specifier),
);
const { backendApiProxyTarget, watchApiProxyContract } = proxyModule;
const { API_CONTRACT_VERSION } = contractModule;
assert.equal(backendApiProxyTarget(), "http://127.0.0.1:8765");
assert.equal(backendApiProxyTarget(""), "http://127.0.0.1:8765");
assert.equal(backendApiProxyTarget(" 8782 "), "http://127.0.0.1:8782");
for (const invalidPort of ["0", "65536", "http://example.com", "8782/path", "-1", "1.5"]) {
  assert.throws(() => backendApiProxyTarget(invalidPort), /valid local TCP port/);
}

const listeners = new Map();
const proxy = {
  on(event, listener) {
    assert.equal(event, "proxyRes");
    listeners.set(event, listener);
  },
};
const warnings = [];
watchApiProxyContract(proxy, "http://127.0.0.1:8782", (message) => warnings.push(message));
const onProxyResponse = listeners.get("proxyRes");
onProxyResponse({ headers: { "x-entropy-api-contract": String(API_CONTRACT_VERSION) } });
assert.equal(warnings.length, 0);
onProxyResponse({ headers: {} });
onProxyResponse({ headers: { "x-entropy-api-contract": "1" } });
assert.equal(warnings.length, 1);
assert.match(warnings[0], /http:\/\/127\.0\.0\.1:8782/);
assert.match(warnings[0], /ENTROPY_BACKEND_PORT/);

console.log("PASS: Vite API proxy validates its loopback port and warns once for stale backend contracts.");
