const assert = require("node:assert/strict");
const {
  assertNoFabricSvgSerialization,
  findFabricSvgSerializationReference,
} = require("./fabric-svg-guard.cjs");

assert.doesNotThrow(() =>
  assertNoFabricSvgSerialization(
    "// toSVG() is unsafe\nconst note = 'avoid SVG export';\ncanvas.toDataURL();",
    "safe.ts",
  ),
);

const extensionByLabel = {
  "JavaScript call": ".js",
  "JSX expression": ".jsx",
  "ES module call": ".mjs",
  "CommonJS call": ".cjs",
  "TSX expression": ".tsx",
};

for (const [label, source] of [
  ["direct call", "canvas.toSVG()"],
  ["optional call", "canvas?.toSVG?.()"],
  ["TSX expression", "const item = <div>{canvas.toSVG()}</div>;"],
  ["JavaScript call", "const serialize = (canvas) => canvas.toSVG();"],
  ["JSX expression", "const item = <div>{canvas.toSVG()}</div>"],
  ["ES module call", "export const serialize = (canvas) => canvas.toSVG();"],
  ["CommonJS call", "module.exports = (canvas) => canvas.toSVG();"],
  ["element access", "canvas['toSVG']()"],
  ["destructured method", "const { toSVG } = canvas; toSVG();"],
  ["computed alias", "const serializer = 'toSVG'; canvas[serializer]();"],
  ["computed concatenation", "canvas['to' + 'SVG']();"],
  ["template alias", "const serializer = `to${'SVG'}`; canvas[serializer]();"],
]) {
  const extension = extensionByLabel[label] ?? ".ts";
  const filename = `${label}${extension}`;
  const reference = findFabricSvgSerializationReference(source, filename);
  assert.ok(reference, `${label} must be detected`);
  assert.throws(
    () => assertNoFabricSvgSerialization(source, filename),
    /blocked by unresolved security advisories/,
  );
}

assert.throws(
  () => assertNoFabricSvgSerialization("const broken = <", "broken.ts"),
  /blocked by unresolved security advisories/,
  "unparseable source must fail closed",
);

console.log("PASS: Fabric SVG guard covers JS/JSX/TS/TSX direct, optional, computed, and aliased references while ignoring comments and unrelated strings.");
