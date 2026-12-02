const ts = require("typescript");
const path = require("node:path");

function findFabricSvgSerializationReference(source, filename = "source.ts") {
  const extension = path.extname(filename).toLowerCase();
  const scriptKindByExtension = {
    ".cjs": ts.ScriptKind.JS,
    ".js": ts.ScriptKind.JS,
    ".jsx": ts.ScriptKind.JSX,
    ".mjs": ts.ScriptKind.JS,
    ".mts": ts.ScriptKind.TS,
    ".ts": ts.ScriptKind.TS,
    ".tsx": ts.ScriptKind.TSX,
    ".cts": ts.ScriptKind.TS,
  };
  const scriptKind = scriptKindByExtension[extension] ?? ts.ScriptKind.TS;
  const sourceFile = ts.createSourceFile(
    filename,
    source,
    ts.ScriptTarget.Latest,
    true,
    scriptKind,
  );
  if (sourceFile.parseDiagnostics.length > 0) {
    const diagnostic = sourceFile.parseDiagnostics[0];
    const position = diagnostic.start ?? 0;
    const { line } = sourceFile.getLineAndCharacterOfPosition(position);
    return { line: line + 1, kind: "unparseable source" };
  }

  const bindings = new Map();
  const collectBindings = (node) => {
    if (
      ts.isVariableDeclaration(node) &&
      ts.isIdentifier(node.name) &&
      node.initializer
    ) {
      bindings.set(node.name.text, node.initializer);
    }
    ts.forEachChild(node, collectBindings);
  };
  collectBindings(sourceFile);

  const staticStringValue = (node, seen = new Set()) => {
    if (ts.isStringLiteralLike(node)) return node.text;
    if (ts.isNoSubstitutionTemplateLiteral(node)) return node.text;
    if (
      ts.isBinaryExpression(node) &&
      node.operatorToken.kind === ts.SyntaxKind.PlusToken
    ) {
      const left = staticStringValue(node.left, seen);
      const right = staticStringValue(node.right, seen);
      return left === null || right === null ? null : left + right;
    }
    if (ts.isTemplateExpression(node)) {
      let value = node.head.text;
      for (const span of node.templateSpans) {
        const expression = staticStringValue(span.expression, seen);
        if (expression === null) return null;
        value += expression + span.literal.text;
      }
      return value;
    }
    if (ts.isIdentifier(node) && !seen.has(node.text)) {
      const initializer = bindings.get(node.text);
      if (initializer) {
        const nextSeen = new Set(seen);
        nextSeen.add(node.text);
        return staticStringValue(initializer, nextSeen);
      }
    }
    return null;
  };

  let reference = null;
  const visit = (node) => {
    if (reference) return;
    if (
      (ts.isIdentifier(node) || ts.isStringLiteralLike(node)) &&
      node.text === "toSVG"
    ) {
      const { line } = sourceFile.getLineAndCharacterOfPosition(
        node.getStart(sourceFile),
      );
      reference = { line: line + 1, kind: ts.SyntaxKind[node.kind] };
      return;
    }
    if (
      ts.isElementAccessExpression(node) &&
      staticStringValue(node.argumentExpression) === "toSVG"
    ) {
      const { line } = sourceFile.getLineAndCharacterOfPosition(
        node.getStart(sourceFile),
      );
      reference = { line: line + 1, kind: "computed toSVG access" };
      return;
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return reference;
}

function assertNoFabricSvgSerialization(source, filename) {
  const reference = findFabricSvgSerializationReference(source, filename);
  if (reference) {
    throw new Error(
      `Fabric SVG serialization is blocked by unresolved security advisories: ${filename}:${reference.line} (${reference.kind})`,
    );
  }
}

module.exports = {
  assertNoFabricSvgSerialization,
  findFabricSvgSerializationReference,
};
