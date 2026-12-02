const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const ts = require("typescript");

const sourceDirectory = path.join(__dirname, "..", "src");

function loadTypeScriptModule(filename, localModules = {}) {
  const sourcePath = path.join(sourceDirectory, filename);
  const source = fs.readFileSync(sourcePath, "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.ReactJSX,
    },
  }).outputText;
  const moduleRecord = { exports: {} };
  const runModule = vm.runInThisContext(
    `(function (exports, require, module) {${compiled}\n})`,
    { filename: sourcePath },
  );
  const localRequire = (specifier) => localModules[specifier] ?? require(specifier);
  runModule(moduleRecord.exports, localRequire, moduleRecord);
  return moduleRecord.exports;
}

const externalLinks = loadTypeScriptModule("external-links.ts");
const { safeExternalHttpsHref } = externalLinks;

for (const [input, expected] of [
  ["https://jobs.example.com/roles/backend", "https://jobs.example.com/roles/backend"],
  ["https://jobs.example.com:443/roles/backend", "https://jobs.example.com/roles/backend"],
  ["https://drive.google.com/file/d/abc/view", "https://drive.google.com/file/d/abc/view"],
  ["http://jobs.example.com/roles/backend", null],
  ["https://jobs.example.com:8443/roles/backend", null],
  ["https://jobs.example.com/roles/\nbackend", null],
  ["https://jobs.example.com\\@evil.example/roles/backend", null],
  ["javascript:alert(1)", null],
  ["https://localhost/admin", null],
  ["https://service.localhost/admin", null],
  ["https://192.168.1.5/admin", null],
  ["https://[::1]/admin", null],
  ["https://router.local/admin", null],
  ["https://jobs.example.com@evil.example/login", null],
  [" https://jobs.example.com/roles/backend", null],
]) {
  assert.equal(safeExternalHttpsHref(input), expected, `safe URL policy: ${input}`);
}

const contactEmail = loadTypeScriptModule("contact-email.ts", {
  "./external-links": externalLinks,
});
assert.equal(contactEmail.normalizeContactEmail("Recruiter+jobs@Example.COM"), "Recruiter+jobs@example.com");
assert.equal(contactEmail.safeContactEmailHref("Recruiter+jobs@Example.COM"), "mailto:Recruiter%2Bjobs@example.com");
assert.equal(contactEmail.safeContactEmailHref("team?source=job#1@example.com"), "mailto:team%3Fsource%3Djob%231@example.com");
const draftHref = contactEmail.safeContactEmailDraftHref(
  "Recruiter+jobs@Example.COM",
  "Follow-up & next steps\r\nBcc: attacker@example.com",
  "Здравствуйте!\n\nПишу по вакансии.",
);
assert.ok(draftHref);
const draftQuery = new URLSearchParams(draftHref.split("?")[1]);
assert.equal(draftHref.split("?")[0], "mailto:Recruiter%2Bjobs@example.com");
assert.equal(draftQuery.get("subject"), "Follow-up & next steps Bcc: attacker@example.com");
assert.equal(draftQuery.get("body"), "Здравствуйте!\n\nПишу по вакансии.");
assert.equal(contactEmail.safeContactEmailDraftHref("recruiter@@example.com", "Subject", "Body"), null);
assert.equal(contactEmail.safeContactEmailDraftHref("recruiter@example.com", "Subject", "  "), null);
for (const email of [
  "recruiter@@example.com",
  "recruiter..team@example.com",
  "recruiter@localhost",
  "recruiter@jobs.example",
  "recruiter@192.168.1.10",
  "recruiter@example.com:443",
  "recruiter @example.com",
]) {
  assert.equal(contactEmail.safeContactEmailHref(email), null, `unsafe email: ${email}`);
}

const richText = loadTypeScriptModule("RichText.tsx", {
  "./external-links": externalLinks,
});
const markup = renderToStaticMarkup(React.createElement(richText.default, {
  text: [
    "[Вакансия](https://jobs.example.com/roles/backend)",
    "Ссылка на вакансию: https://jobs.example.com/roles/backend.",
    "[Локальный адрес](https://localhost/admin)",
    "[Небезопасная схема](javascript:alert(1))",
  ].join("\n\n"),
}));

assert.match(markup, /<a href="https:\/\/jobs\.example\.com\/roles\/backend" target="_blank" rel="noopener noreferrer">Вакансия<\/a>/);
assert.match(markup, /Ссылка на вакансию: <a href="https:\/\/jobs\.example\.com\/roles\/backend" target="_blank" rel="noopener noreferrer">https:\/\/jobs\.example\.com\/roles\/backend<\/a>\./);
assert.match(markup, /\[Локальный адрес\]\(https:\/\/localhost\/admin\)/);
assert.doesNotMatch(markup, /href="https:\/\/localhost/);
assert.doesNotMatch(markup, /href="javascript:/);

console.log("PASS: external HTTPS links render safely; local hosts and unsafe schemes stay plain text.");
