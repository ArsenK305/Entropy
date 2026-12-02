const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "accessibility.ts");
const compiled = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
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

const { accessibleActionName } = moduleRecord.exports;

const angelPaintAppPath = path.join(__dirname, "..", "modules", "angel-paint", "src", "App.tsx");
const angelPaintApp = ts.createSourceFile(
  angelPaintAppPath,
  fs.readFileSync(angelPaintAppPath, "utf8"),
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);
const jsxAttribute = (node, name) =>
  node.attributes.properties.find((attribute) =>
    ts.isJsxAttribute(attribute) && attribute.name.getText(angelPaintApp) === name,
  );
const jsxStringValue = (attribute) =>
  attribute?.initializer && ts.isStringLiteral(attribute.initializer)
    ? attribute.initializer.text
    : undefined;
let saveStatusIsLive = false;
const inspectPaintStatus = (node) => {
  if (ts.isJsxOpeningElement(node) && node.tagName.getText(angelPaintApp) === "span") {
    const className = jsxStringValue(jsxAttribute(node, "className"));
    const role = jsxStringValue(jsxAttribute(node, "role"));
    const live = jsxStringValue(jsxAttribute(node, "aria-live"));
    const atomic = jsxStringValue(jsxAttribute(node, "aria-atomic"));
    if (className === "angel-save-note" && role === "status" && live === "polite" && atomic === "true") {
      saveStatusIsLive = true;
    }
  }
  ts.forEachChild(node, inspectPaintStatus);
};
inspectPaintStatus(angelPaintApp);
assert.ok(
  saveStatusIsLive,
  "Angel Paint persistence changes must be announced as an atomic polite status",
);

const paintModule = path.join(__dirname, "..", "modules", "angel-paint", "src");
const dialogMask = fs.readFileSync(path.join(paintModule, "components", "mask", "index.tsx"), "utf8");
const imageUpload = fs.readFileSync(path.join(paintModule, "components", "uploadImage", "index.tsx"), "utf8");
assert.match(dialogMask, /aria-label=\{t\('cancel'\) as string\}/, "dialog dismiss control uses the active locale");
assert.doesNotMatch(dialogMask, /aria-label="Закрыть окно"/, "dialog dismiss control has no hard-coded Russian label");
assert.match(imageUpload, /role="status" aria-live="polite" aria-atomic="true"/, "image processing status is announced politely");
assert.match(imageUpload, /role="alert"/, "image preparation failures are announced as alerts");
assert.match(imageUpload, /setRemoveBackgroundStatus\(REMOVE_BACKGROUND_STATUS\.PROCESSING_ERROR\)/, "background-removal failures remain distinct from model-load success");
assert.match(imageUpload, /uploadImage\.removeBackgroundProcessingFailed/, "background-removal errors have a translated status");
assert.match(imageUpload, /t\('uploadImage\.originalPreview'\)/, "original image preview has an accessible name");
assert.match(imageUpload, /t\('uploadImage\.processedPreview'\)/, "processed image preview has an accessible name");

for (const file of fs.readdirSync(path.join(paintModule, "i18n")).filter((name) => name.endsWith(".json"))) {
  const locale = JSON.parse(fs.readFileSync(path.join(paintModule, "i18n", file), "utf8"));
  for (const key of ["uploadProcessing", "uploadFailed", "removeBackgroundProcessingFailed", "originalPreview", "processedPreview"]) {
    assert.equal(typeof locale.uploadImage?.[key], "string", `${file} must translate uploadImage.${key}`);
  }
}

assert.equal(
  accessibleActionName("Показать связанные события", "СОБЫТИЙ С ОШИБКОЙ", "03", "Записи журнала, не заказы"),
  "СОБЫТИЙ С ОШИБКОЙ. 03. Записи журнала, не заказы. Показать связанные события.",
  "metric accessible name includes the visible count, explanation, and action",
);
assert.equal(
  accessibleActionName("Показать информацию об агенте Psyche", "Psyche", "Аналитик и проверка", "REVIEW"),
  "Psyche. Аналитик и проверка. REVIEW. Показать информацию об агенте Psyche.",
  "agent accessible name includes its role and current visible badge",
);
assert.equal(
  accessibleActionName("Показать статус Entropy", "Entropy", "Планируемый компонент", "Статус: ПЛАН"),
  "Entropy. Планируемый компонент. Статус: ПЛАН. Показать статус Entropy.",
  "planned flow node accessible name includes its visible status",
);
assert.equal(
  accessibleActionName("Открыть события.", "Последняя запись завершилась.", "  "),
  "Последняя запись завершилась. Открыть события.",
  "accessible sentence formatting avoids doubled punctuation and ignores blank context",
);

console.log("PASS: accessible names preserve visible context; Angel Paint status, upload errors, dialog controls, image previews, and locale keys are accessible.");
