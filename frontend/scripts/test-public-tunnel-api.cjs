const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "public-tunnel-api.ts");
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
runModule(moduleRecord.exports, require, moduleRecord);

const { isPublicTunnelApiRouteAllowed } = moduleRecord.exports;
const checks = [
  ["GET catalog is available through the Mini App tunnel", "GET", "/api/miniapp/catalog", true],
  ["POST order is available through the Mini App tunnel", "POST", "/api/miniapp/orders", true],
  ["POST observability callback is available through the Mini App tunnel", "POST", "/api/observability/events", true],
  ["catalog does not accept writes through the tunnel", "POST", "/api/miniapp/catalog", false],
  ["order creation does not accept GET through the tunnel", "GET", "/api/miniapp/orders", false],
  ["chat and career APIs remain private to the tunnel", "POST", "/api/chat", false],
  ["unknown APIs remain private to the tunnel", "GET", "/api/private", false],
  ["methods are matched case-insensitively", "get", "/api/miniapp/catalog", true],
  ["missing methods are rejected", undefined, "/api/miniapp/catalog", false],
];

for (const [description, method, pathname, expected] of checks) {
  assert.equal(isPublicTunnelApiRouteAllowed(method, pathname), expected, description);
}

console.log(`PASS: ${checks.length} public-tunnel API allowlist checks.`);
