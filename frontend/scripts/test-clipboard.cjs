const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "clipboard.ts");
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

async function main() {
  const { copyTextToClipboard } = moduleRecord.exports;
  let copiedText = null;
  await copyTextToClipboard("Set-Location .", async (text) => { copiedText = text; });
  assert.equal(copiedText, "Set-Location .");

  await assert.rejects(
    () => copyTextToClipboard("private text", async () => { throw new Error("clipboard denied"); }),
    /clipboard denied/u,
  );

  console.log("PASS: clipboard text is copied through the injected writer and write failures are surfaced.");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
