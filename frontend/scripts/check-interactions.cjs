const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");

const sourceDirectory = path.join(__dirname, "..", "src");
const angelPaintSourceDirectory = path.join(__dirname, "..", "modules", "angel-paint", "src");
const issues = [];
let buttonsChecked = 0;
let linksChecked = 0;
let dialogsChecked = 0;
let formControlsChecked = 0;
let customClickablesChecked = 0;
const labelTargets = new Set();
const declaredIds = new Set();
const labelledByReferences = [];

const globalStyles = fs.readFileSync(path.join(sourceDirectory, "style.css"), "utf8");
const reducedMotionRule = globalStyles.match(
  /@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{([\s\S]*?)\n\}/,
)?.[1] ?? "";
if (
  !/scroll-behavior:\s*auto\s*!important/.test(reducedMotionRule)
  || !/animation-duration:\s*0\.01ms\s*!important/.test(reducedMotionRule)
  || !/transition-duration:\s*0\.01ms\s*!important/.test(reducedMotionRule)
) {
  issues.push("Global styles must reduce scrolling, animation, and transition motion when requested.");
}
const angelPaintStyles = fs.readFileSync(path.join(angelPaintSourceDirectory, "angel-paint.css"), "utf8");
const angelPaintReducedMotionRule = angelPaintStyles.match(
  /@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{([\s\S]*?)\n\}/,
)?.[1] ?? "";
if (
  !/scroll-behavior:\s*auto\s*!important/.test(angelPaintReducedMotionRule)
  || !/animation-duration:\s*0\.01ms\s*!important/.test(angelPaintReducedMotionRule)
  || !/transition-duration:\s*0\.01ms\s*!important/.test(angelPaintReducedMotionRule)
) {
  issues.push("Angel Paint styles must reduce scrolling, animation, and transition motion when requested.");
}

const nativeClickTargets = new Set([
  "a",
  "button",
  "dialog",
  "input",
  "select",
  "summary",
  "textarea",
]);
const interactiveRoles = new Set([
  "button",
  "checkbox",
  "link",
  "menuitem",
  "menuitemcheckbox",
  "menuitemradio",
  "option",
  "radio",
  "slider",
  "switch",
  "tab",
  "treeitem",
]);

function collectTsxFiles(directory) {
  return fs.readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const entryPath = path.join(directory, entry.name);
    if (entry.isDirectory()) return collectTsxFiles(entryPath);
    return entry.isFile()
      && entry.name.endsWith(".tsx")
      && !/\.(?:test|spec)\.tsx$/.test(entry.name)
      ? [entryPath]
      : [];
  });
}

function hasAttribute(node, name) {
  return node.attributes.properties.some((property) =>
    ts.isJsxAttribute(property) && property.name.getText() === name,
  );
}

function stringAttribute(node, name) {
  const attribute = node.attributes.properties.find((property) =>
    ts.isJsxAttribute(property) && property.name.getText() === name,
  );
  if (!attribute?.initializer) return undefined;
  const value = ts.isJsxExpression(attribute.initializer)
    ? attribute.initializer.expression
    : attribute.initializer;
  return ts.isStringLiteral(value) || ts.isNoSubstitutionTemplateLiteral(value)
    ? value.text
    : undefined;
}

function unwrapExpression(expression) {
  let value = expression;
  while (
    value
    && (ts.isParenthesizedExpression(value)
      || ts.isAsExpression(value)
      || ts.isTypeAssertionExpression(value)
      || ts.isNonNullExpression(value))
  ) {
    value = value.expression;
  }
  return value;
}

function expressionDefinitelyTruthy(expression) {
  const value = unwrapExpression(expression);
  if (!value) return false;
  if (value.kind === ts.SyntaxKind.TrueKeyword) return true;
  if (ts.isNumericLiteral(value)) return Number(value.text) !== 0;
  if (ts.isStringLiteral(value) || ts.isNoSubstitutionTemplateLiteral(value)) {
    return Boolean(value.text);
  }
  return ts.isObjectLiteralExpression(value)
    || ts.isArrayLiteralExpression(value)
    || ts.isArrowFunction(value)
    || ts.isFunctionExpression(value);
}

function expressionMayHaveInvalidHref(expression) {
  const value = unwrapExpression(expression);
  if (!value) return true;

  if (
    value.kind === ts.SyntaxKind.NullKeyword
    || value.kind === ts.SyntaxKind.TrueKeyword
    || value.kind === ts.SyntaxKind.FalseKeyword
    || (ts.isIdentifier(value) && value.text === "undefined")
  ) {
    return true;
  }
  if (ts.isStringLiteral(value) || ts.isNoSubstitutionTemplateLiteral(value)) {
    const href = value.text.trim();
    return href === "" || href === "#";
  }
  if (ts.isConditionalExpression(value)) {
    return expressionMayHaveInvalidHref(value.whenTrue)
      || expressionMayHaveInvalidHref(value.whenFalse);
  }
  if (
    ts.isBinaryExpression(value)
    && value.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken
  ) {
    return !expressionDefinitelyTruthy(value.left)
      || expressionMayHaveInvalidHref(value.right);
  }
  return false;
}

function hrefMayBeInvalid(node) {
  const attribute = node.attributes.properties.find((property) =>
    ts.isJsxAttribute(property) && property.name.getText() === "href",
  );
  if (!attribute?.initializer) return true;
  const expression = ts.isJsxExpression(attribute.initializer)
    ? attribute.initializer.expression
    : attribute.initializer;
  if (!expression) return true;
  return expressionMayHaveInvalidHref(expression);
}

function hrefUsesDangerousScheme(node) {
  const href = stringAttribute(node, "href")?.trim();
  return Boolean(href && /^(?:javascript|data|vbscript):/iu.test(href));
}

function targetOpensNewContextWithoutSafeRel(node) {
  if (!hasAttribute(node, "target")) return false;
  const target = stringAttribute(node, "target");
  if (target !== undefined && target.toLowerCase() !== "_blank") return false;

  const rel = stringAttribute(node, "rel") ?? "";
  const relTokens = new Set(rel.toLowerCase().split(/\s+/u).filter(Boolean));
  return !relTokens.has("noopener") || !relTokens.has("noreferrer");
}

function expressionAttribute(node, name) {
  const attribute = node.attributes.properties.find((property) =>
    ts.isJsxAttribute(property) && property.name.getText() === name,
  );
  if (!attribute?.initializer) return undefined;
  return ts.isJsxExpression(attribute.initializer)
    ? attribute.initializer.expression
    : attribute.initializer;
}

function attributeText(node, name, sourceFile) {
  const attribute = node.attributes.properties.find((property) =>
    ts.isJsxAttribute(property) && property.name.getText() === name,
  );
  if (!attribute?.initializer) return undefined;
  if (ts.isJsxExpression(attribute.initializer)) {
    return attribute.initializer.expression?.getText(sourceFile);
  }
  return ts.isStringLiteral(attribute.initializer) ? attribute.initializer.text : undefined;
}

function expressionHasText(expression) {
  if (!expression) return false;
  if (
    expression.kind === ts.SyntaxKind.NullKeyword
    || expression.kind === ts.SyntaxKind.TrueKeyword
    || expression.kind === ts.SyntaxKind.FalseKeyword
    || (ts.isIdentifier(expression) && expression.text === "undefined")
    || ts.isVoidExpression(expression)
  ) {
    return false;
  }
  if (ts.isStringLiteral(expression) || ts.isNoSubstitutionTemplateLiteral(expression)) {
    return Boolean(expression.text.trim());
  }
  if (ts.isNumericLiteral(expression)) return true;
  if (
    ts.isPrefixUnaryExpression(expression)
    && ts.isNumericLiteral(expression.operand)
  ) {
    return true;
  }
  if (ts.isIdentifier(expression) || ts.isPropertyAccessExpression(expression) || ts.isElementAccessExpression(expression)) {
    return true;
  }
  if (ts.isParenthesizedExpression(expression) || ts.isAsExpression(expression)) {
    return expressionHasText(expression.expression);
  }
  if (ts.isConditionalExpression(expression)) {
    return expressionHasText(expression.whenTrue) && expressionHasText(expression.whenFalse);
  }
  if (ts.isBinaryExpression(expression)) {
    if (expression.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken) {
      if (isNoopExpression(expression.left)) return false;
      return expressionHasText(expression.right);
    }
    return expressionHasText(expression.left) || expressionHasText(expression.right);
  }
  if (ts.isTemplateExpression(expression)) {
    return Boolean(expression.head.text.trim())
      || expression.templateSpans.some((span) => Boolean(span.literal.text.trim()));
  }
  if (ts.isJsxElement(expression)) return hasTextContent(expression.children);
  if (ts.isJsxFragment(expression)) return hasTextContent(expression.children);
  return false;
}

function hasTextContent(nodes) {
  return nodes.some((node) => {
    if (ts.isJsxText(node)) return Boolean(node.text.trim());
    if (ts.isJsxExpression(node)) return expressionHasText(node.expression);
    if (ts.isJsxElement(node)) return hasTextContent(node.children);
    if (ts.isJsxSelfClosingElement(node)) return false;
    if (ts.isJsxFragment(node)) return hasTextContent(node.children);
    return false;
  });
}

function hasMeaningfulNameAttribute(node, name) {
  const value = expressionAttribute(node, name);
  return Boolean(value) && !expressionMayHaveNoText(value);
}

function expressionMayHaveNoText(expression) {
  const value = unwrapExpression(expression);
  if (!value || isNoopExpression(value)) return true;
  if (
    value.kind === ts.SyntaxKind.NullKeyword
    || value.kind === ts.SyntaxKind.TrueKeyword
    || value.kind === ts.SyntaxKind.FalseKeyword
    || (ts.isIdentifier(value) && value.text === "undefined")
    || ts.isVoidExpression(value)
  ) {
    return true;
  }
  if (ts.isStringLiteral(value) || ts.isNoSubstitutionTemplateLiteral(value)) {
    return !value.text.trim();
  }
  if (ts.isConditionalExpression(value)) {
    return expressionMayHaveNoText(value.whenTrue)
      || expressionMayHaveNoText(value.whenFalse);
  }
  if (
    ts.isBinaryExpression(value)
    && value.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken
  ) {
    return !expressionDefinitelyTruthy(value.left)
      || expressionMayHaveNoText(value.right);
  }
  if (ts.isTemplateExpression(value)) {
    return !value.head.text.trim()
      && value.templateSpans.every((span) => !span.literal.text.trim());
  }
  return false;
}

function hasAccessibleName(node, children = []) {
  if (hasMeaningfulNameAttribute(node, "aria-label")) return true;
  if (hasMeaningfulNameAttribute(node, "aria-labelledby")) return true;
  if (hasMeaningfulNameAttribute(node, "title")) return true;
  return hasTextContent(children);
}

function hasExplicitDialogName(node) {
  return hasMeaningfulNameAttribute(node, "aria-label")
    || hasMeaningfulNameAttribute(node, "aria-labelledby");
}

function isDialogElement(node, tagName) {
  const role = stringAttribute(node, "role")?.trim();
  return tagName === "dialog" || role === "dialog" || role === "alertdialog";
}

function dialogSemanticsIssues(node, tagName) {
  if (!isDialogElement(node, tagName)) return [];

  const failures = [];
  if (!hasExplicitDialogName(node)) failures.push("dialog has no explicit accessible name");
  if (tagName !== "dialog" && stringAttribute(node, "aria-modal") !== "true") {
    failures.push('custom dialog must declare aria-modal="true"');
  }
  return failures;
}

function hasFormControlName(node, sourceFile, insideNamedLabel) {
  if (hasMeaningfulNameAttribute(node, "aria-label")) return true;
  if (hasMeaningfulNameAttribute(node, "aria-labelledby")) return true;
  if (insideNamedLabel) return true;
  const id = attributeText(node, "id", sourceFile);
  return Boolean(id && labelTargets.has(id));
}

function collectLabelTargets(node, sourceFile) {
  if (ts.isJsxElement(node) && node.openingElement.tagName.getText(sourceFile) === "label") {
    const target = attributeText(node.openingElement, "htmlFor", sourceFile);
    if (target) labelTargets.add(target);
  } else if (
    ts.isJsxSelfClosingElement(node)
    && node.tagName.getText(sourceFile) === "label"
  ) {
    const target = attributeText(node, "htmlFor", sourceFile);
    if (target) labelTargets.add(target);
  }
  ts.forEachChild(node, (child) => collectLabelTargets(child, sourceFile));
}

function isNoopExpression(expression) {
  if (!expression) return true;
  if (ts.isParenthesizedExpression(expression)) return isNoopExpression(expression.expression);
  if (ts.isVoidExpression(expression)) return isNoopExpression(expression.expression);
  if (expression.kind === ts.SyntaxKind.NullKeyword || expression.kind === ts.SyntaxKind.FalseKeyword) return true;
  if (ts.isIdentifier(expression) && expression.text === "undefined") return true;

  if (ts.isArrowFunction(expression) || ts.isFunctionExpression(expression)) {
    const { body } = expression;
    if (!ts.isBlock(body)) return isNoopExpression(body);
    return body.statements.length === 0 || body.statements.every((statement) =>
      ts.isReturnStatement(statement) && isNoopExpression(statement.expression),
    );
  }

  return false;
}

function literalTabIndex(node) {
  let value = expressionAttribute(node, "tabIndex");
  if (!value) return undefined;

  while (ts.isParenthesizedExpression(value) || ts.isAsExpression(value) || ts.isTypeAssertionExpression(value)) {
    value = value.expression;
  }

  if (ts.isNumericLiteral(value)) {
    const parsed = Number(value.text);
    return Number.isInteger(parsed) ? parsed : undefined;
  }
  if (ts.isStringLiteral(value) || ts.isNoSubstitutionTemplateLiteral(value)) {
    const parsed = Number(value.text);
    return Number.isInteger(parsed) ? parsed : undefined;
  }
  if (
    ts.isPrefixUnaryExpression(value)
    && value.operator === ts.SyntaxKind.MinusToken
    && ts.isNumericLiteral(value.operand)
  ) {
    const parsed = -Number(value.operand.text);
    return Number.isInteger(parsed) ? parsed : undefined;
  }
  return undefined;
}

function clickableHostIssues(node, tagName, children) {
  if (nativeClickTargets.has(tagName)) return [];

  const failures = [];
  const role = stringAttribute(node, "role");
  const hasKeyboardHandler = ["onKeyDown", "onKeyUp"].some((name) =>
    hasAttribute(node, name) && !isNoopExpression(expressionAttribute(node, name)),
  );

  if (!role || !interactiveRoles.has(role)) failures.push("needs an interactive ARIA role");
  const tabIndex = literalTabIndex(node);
  if (tabIndex === undefined || tabIndex < 0) {
    failures.push("needs a non-negative literal tabIndex");
  }
  if (!hasKeyboardHandler) failures.push("needs a keyboard handler");
  if (!hasAccessibleName(node, children)) failures.push("needs an accessible name");
  return failures;
}

function summarySemanticIssues(node, parentTagName, children) {
  const failures = [];
  if (parentTagName !== "details") failures.push("summary must be a direct child of details");
  if (!hasAccessibleName(node, children)) failures.push("summary needs an accessible name");
  return failures;
}

function missingLabelledByIds(value, ids) {
  return value.trim().split(/\s+/u).filter((id) => id && !ids.has(id));
}

function inspectDisclosureMarkup(node, sourceFile, filePath, parentTagName = null, findings = issues) {
  const reportSummary = (summaryNode, children) => {
    const failures = summarySemanticIssues(summaryNode, parentTagName, children);
    if (failures.length) {
      const location = sourceFile.getLineAndCharacterOfPosition(summaryNode.getStart(sourceFile));
      const label = `${path.relative(process.cwd(), filePath)}:${location.line + 1}`;
      findings.push(`${label}: ${failures.join(", ")}`);
    }
  };

  if (ts.isJsxElement(node)) {
    const tagName = node.openingElement.tagName.getText(sourceFile);
    if (tagName === "summary") reportSummary(node.openingElement, node.children);
    node.children.forEach((child) => inspectDisclosureMarkup(child, sourceFile, filePath, tagName, findings));
    return;
  }

  if (ts.isJsxSelfClosingElement(node)) {
    if (node.tagName.getText(sourceFile) === "summary") reportSummary(node, []);
    return;
  }

  if (ts.isJsxFragment(node)) {
    node.children.forEach((child) => inspectDisclosureMarkup(child, sourceFile, filePath, parentTagName, findings));
    return;
  }

  ts.forEachChild(node, (child) => inspectDisclosureMarkup(child, sourceFile, filePath, parentTagName, findings));
}

function verifyDisclosureDetector() {
  const fixture = ts.createSourceFile(
    "disclosure-fixture.tsx",
    `const fixture = <>
      <details><summary aria-label="Settings" /></details>
      <summary aria-label="Orphan">Menu</summary>
      <details><summary /></details>
    </>;`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const findings = [];
  inspectDisclosureMarkup(fixture, fixture, "disclosure-fixture.tsx", null, findings);
  if (
    findings.length !== 2
    || !findings[0].includes("direct child of details")
    || !findings[1].includes("accessible name")
  ) {
    throw new Error(`Disclosure audit self-check failed: ${findings.join(" | ")}`);
  }
}

function verifyClickableHostDetector() {
  const fixture = ts.createSourceFile(
    "clickable-host-fixture.tsx",
    `const fixture = <>
      <span onClick={() => open()} />
      <span role="button" tabIndex={0} onClick={() => open()} onKeyDown={() => open()} aria-label="Open" />
      <div role="button" tabIndex={-1} onClick={() => open()} onKeyDown={() => open()} aria-label="Open" />
      <div role="button" tabIndex={0.5} onClick={() => open()} onKeyDown={() => open()} aria-label="Open" />
      <dialog onClick={() => close()} />
    </>;`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const candidates = [];
  const collect = (node) => {
    if (ts.isJsxSelfClosingElement(node)) {
      const tagName = node.tagName.getText(fixture);
      if (hasAttribute(node, "onClick")) candidates.push({ node, tagName });
    }
    ts.forEachChild(node, collect);
  };
  collect(fixture);

  const results = candidates.map(({ node, tagName }) => clickableHostIssues(node, tagName, []));
  const expected = [
    ["needs an interactive ARIA role", "needs a non-negative literal tabIndex", "needs a keyboard handler", "needs an accessible name"],
    [],
    ["needs a non-negative literal tabIndex"],
    ["needs a non-negative literal tabIndex"],
    [],
  ];
  if (JSON.stringify(results) !== JSON.stringify(expected)) {
    throw new Error(`Clickable-host audit self-check failed: ${JSON.stringify(results)}`);
  }
}

function verifyNoopDetector() {
  const examples = [
    ["() => {}", true],
    ["() => undefined", true],
    ["() => { return; }", true],
    ["() => saveApplication()", false],
    ["handleClick", false],
  ];

  for (const [source, expected] of examples) {
    const fixture = ts.createSourceFile(
      "interaction-handler.tsx",
      `const handler = ${source};`,
      ts.ScriptTarget.Latest,
      true,
      ts.ScriptKind.TSX,
    );
    const handler = fixture.statements[0]?.declarationList?.declarations[0]?.initializer;
    if (isNoopExpression(handler) !== expected) {
      throw new Error(`Interaction audit self-check failed for ${source}`);
    }
  }
}

function visitSource(node, sourceFile, filePath, activeForms = [], insideNamedLabel = false) {
  if (ts.isJsxElement(node)) {
    const opening = node.openingElement;
    const tagName = opening.tagName.getText(sourceFile);
    const childInsideNamedLabel = insideNamedLabel
      || (tagName === "label" && hasTextContent(node.children));
    inspectOpening(opening, sourceFile, filePath, activeForms, node.children, insideNamedLabel);
    const childForms = tagName === "form"
      ? [...activeForms, hasAttribute(opening, "onSubmit") || stringAttribute(opening, "method") === "dialog"]
      : activeForms;
    node.children.forEach((child) => visitSource(
      child,
      sourceFile,
      filePath,
      childForms,
      childInsideNamedLabel,
    ));
    return;
  }

  if (ts.isJsxSelfClosingElement(node)) {
    inspectOpening(node, sourceFile, filePath, activeForms, [], insideNamedLabel);
    return;
  }

  if (ts.isJsxFragment(node)) {
    node.children.forEach((child) => visitSource(
      child,
      sourceFile,
      filePath,
      activeForms,
      insideNamedLabel,
    ));
    return;
  }

  ts.forEachChild(node, (child) => visitSource(
    child,
    sourceFile,
    filePath,
    activeForms,
    insideNamedLabel,
  ));
}

function inspectOpening(node, sourceFile, filePath, activeForms, children = [], insideNamedLabel = false) {
  const tagName = node.tagName.getText(sourceFile);
  const location = sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile));
  const label = `${path.relative(process.cwd(), filePath)}:${location.line + 1}`;
  const id = stringAttribute(node, "id")?.trim();
  const labelledBy = stringAttribute(node, "aria-labelledby")?.trim();
  if (id) declaredIds.add(id);
  if (labelledBy) labelledByReferences.push({ label, value: labelledBy });
  if (isDialogElement(node, tagName)) dialogsChecked += 1;
  dialogSemanticsIssues(node, tagName).forEach((failure) => issues.push(`${label}: ${failure}`));

  if (tagName === "button") {
    buttonsChecked += 1;
    const type = stringAttribute(node, "type");
    if (activeForms.length > 0 && type === undefined) {
      issues.push(`${label}: button inside a form must declare its type`);
    }
    const submitsThroughForm = activeForms.some(Boolean) && (!type || type === "submit");
    if (!hasAttribute(node, "onClick") && !submitsThroughForm) {
      issues.push(`${label}: button has no click handler or submit form`);
    }
    if (hasAttribute(node, "onClick") && isNoopExpression(expressionAttribute(node, "onClick"))) {
      issues.push(`${label}: button has an empty click handler`);
    }
    if (!hasAccessibleName(node, children)) {
      issues.push(`${label}: button has no accessible name`);
    }
  }

  if (tagName === "a") {
    linksChecked += 1;
    if (!hasAttribute(node, "href")) {
      issues.push(`${label}: anchor has no href`);
    } else if (hrefMayBeInvalid(node)) {
      issues.push(`${label}: anchor href is statically invalid or can be missing`);
    }
    if (hrefUsesDangerousScheme(node)) {
      issues.push(`${label}: anchor href uses a script or data URL scheme`);
    }
    if (targetOpensNewContextWithoutSafeRel(node)) {
      issues.push(`${label}: anchor opening another context must declare rel="noopener noreferrer"`);
    }
    if (!hasAccessibleName(node, children)) issues.push(`${label}: anchor has no accessible name`);
  }

  if (["input", "select", "textarea"].includes(tagName)) {
    formControlsChecked += 1;
    if (!hasFormControlName(node, sourceFile, insideNamedLabel)) {
      issues.push(`${label}: ${tagName} has no accessible label`);
    }
  }

  if (tagName === tagName.toLowerCase() && hasAttribute(node, "onClick")) {
    const failures = clickableHostIssues(node, tagName, children);
    if (failures.length) {
      issues.push(`${label}: clickable ${tagName} ${failures.join(", ")}`);
    }
    if (!nativeClickTargets.has(tagName)) customClickablesChecked += 1;
  }
}

function isHookCall(node) {
  if (!ts.isCallExpression(node)) return false;
  const callee = unwrapExpression(node.expression);
  const name = ts.isIdentifier(callee)
    ? callee.text
    : ts.isPropertyAccessExpression(callee)
      ? callee.name.text
      : "";
  return /^use[A-Z0-9]/u.test(name);
}

function containsHookCall(node, root = node) {
  if (node !== root && ts.isFunctionLike(node)) return false;
  if (isHookCall(node)) return true;
  let found = false;
  ts.forEachChild(node, (child) => {
    if (!found && containsHookCall(child, root)) found = true;
  });
  return found;
}

function isNullReturn(node) {
  if (!ts.isReturnStatement(node) || !node.expression) return false;
  return unwrapExpression(node.expression).kind === ts.SyntaxKind.NullKeyword;
}

function containsNullReturn(node, root = node) {
  if (node !== root && ts.isFunctionLike(node)) return false;
  if (isNullReturn(node)) return true;
  let found = false;
  ts.forEachChild(node, (child) => {
    if (!found && containsNullReturn(child, root)) found = true;
  });
  return found;
}

function inspectHookOrder(node, sourceFile, filePath) {
  if (ts.isFunctionLike(node) && node.body && ts.isBlock(node.body)) {
    let returnedEarly = false;
    for (const statement of node.body.statements) {
      if (returnedEarly && containsHookCall(statement)) {
        const location = sourceFile.getLineAndCharacterOfPosition(statement.getStart(sourceFile));
        issues.push(`${path.relative(process.cwd(), filePath)}:${location.line + 1}: React hook follows a conditional null return`);
      }
      if (containsNullReturn(statement)) returnedEarly = true;
    }
  }
  ts.forEachChild(node, (child) => inspectHookOrder(child, sourceFile, filePath));
}

function verifyHookOrderDetector() {
  const fixture = ts.createSourceFile(
    "hook-order-fixture.tsx",
    `const Broken = ({ ready }) => { if (!ready) return null; const value = useThing(); return <div>{value}</div>; };
     const Valid = () => { const value = useThing(); if (!value) return null; return <div />; };
     const Callback = () => { if (false) return null; const onClick = () => useThing(); return <div />; };`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const findings = [];
  const originalIssues = issues.length;
  inspectHookOrder(fixture, fixture, "hook-order-fixture.tsx");
  findings.push(...issues.slice(originalIssues));
  issues.length = originalIssues;
  if (findings.length !== 1 || !findings[0].includes("React hook follows a conditional null return")) {
    throw new Error(`React hook-order audit self-check failed: ${findings.join(" | ")}`);
  }
}

function verifyAccessibleNameDetector() {
  const fixture = ts.createSourceFile(
    "accessible-name-fixture.tsx",
    `const fixture = (label: string, selected: boolean) => <>
      <button><Icon /></button>
      <button aria-label="Close" />
      <button>{selected ? "Open" : label}</button>
      <button title={undefined}><Icon /></button>
      <button>{undefined}</button>
      <button>{null}</button>
      <button>{false}</button>
      <button>{true}</button>
      <button>{0}</button>
      <button>{-1}</button>
      <button>{selected ? "Open" : undefined}</button>
      <button>{false && "Open"}</button>
      <button>{true && "Open"}</button>
      <button aria-label={selected ? "Close" : undefined} />
      <button aria-label={selected ? "Close" : ""} />
      <button aria-label={selected ? "Close" : "Open"} />
      <button title={selected ? "Close" : null} />
      <button aria-label={selected && "Close"} />
      <button aria-label={true && "Close"} />
    </>;`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const buttons = [];
  const collect = (node) => {
    if (ts.isJsxElement(node) && node.openingElement.tagName.getText(fixture) === "button") {
      buttons.push({ openingElement: node.openingElement, children: node.children });
    } else if (ts.isJsxSelfClosingElement(node) && node.tagName.getText(fixture) === "button") {
      buttons.push({ openingElement: node, children: [] });
    }
    ts.forEachChild(node, collect);
  };
  collect(fixture);
  const expected = [
    false, true, true, false, false, false, false, false, true, true,
    false, false, true, false, false, true, false, false, true,
  ];
  if (buttons.length !== expected.length || buttons.some((button, index) =>
    hasAccessibleName(button.openingElement, button.children) !== expected[index],
  )) {
    throw new Error(`Accessible-name audit self-check failed: ${buttons.map((button) => hasAccessibleName(button.openingElement, button.children)).join(",")}`);
  }

  const linkFixture = ts.createSourceFile(
    "link-name-fixture.tsx",
    `const fixture = <><a href="/empty" /><a href="/named">Open</a><a href="/labelled" aria-label="Help" /></>;`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const links = [];
  const collectLinks = (node) => {
    if (ts.isJsxElement(node) && node.openingElement.tagName.getText(linkFixture) === "a") {
      links.push({ openingElement: node.openingElement, children: node.children });
    } else if (ts.isJsxSelfClosingElement(node) && node.tagName.getText(linkFixture) === "a") {
      links.push({ openingElement: node, children: [] });
    }
    ts.forEachChild(node, collectLinks);
  };
  collectLinks(linkFixture);
  const linkNames = links.map((link) => hasAccessibleName(link.openingElement, link.children));
  if (JSON.stringify(linkNames) !== JSON.stringify([false, true, true])) {
    throw new Error(`Anchor accessible-name audit self-check failed: ${linkNames.join(",")}`);
  }
}

function verifyLabelledByDetector() {
  const ids = new Set(["heading", "description"]);
  const missing = missingLabelledByIds("heading missing description", ids);
  if (JSON.stringify(missing) !== JSON.stringify(["missing"])) {
    throw new Error(`aria-labelledby audit self-check failed: ${JSON.stringify(missing)}`);
  }
}

function verifyDialogSemanticsDetector() {
  const fixture = ts.createSourceFile(
    "dialog-semantics-fixture.tsx",
    `const fixture = <>
      <dialog aria-labelledby="title" />
      <div role="dialog" aria-label="Help" aria-modal="true" />
      <div role="dialog" aria-label="Help" />
      <dialog>Visible text is not an explicit dialog name</dialog>
    </>;`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const dialogs = [];
  const collect = (node) => {
    if (ts.isJsxElement(node)) {
      const opening = node.openingElement;
      const tagName = opening.tagName.getText(fixture);
      if (tagName === "dialog" || stringAttribute(opening, "role") === "dialog") {
        dialogs.push({ node: opening, tagName });
      }
    } else if (ts.isJsxSelfClosingElement(node)) {
      const tagName = node.tagName.getText(fixture);
      if (tagName === "dialog" || stringAttribute(node, "role") === "dialog") {
        dialogs.push({ node, tagName });
      }
    }
    ts.forEachChild(node, collect);
  };
  collect(fixture);

  const results = dialogs.map(({ node, tagName }) => dialogSemanticsIssues(node, tagName));
  const expected = [
    [],
    [],
    ['custom dialog must declare aria-modal="true"'],
    ["dialog has no explicit accessible name"],
  ];
  if (JSON.stringify(results) !== JSON.stringify(expected)) {
    throw new Error(`Dialog semantics audit self-check failed: ${JSON.stringify(results)}`);
  }
}

function verifyStringAttributeDetector() {
  const fixture = ts.createSourceFile(
    "string-attribute-fixture.tsx",
    `const fixture = <>
      <a href="#">literal</a>
      <a href={"#"}>expression placeholder</a>
      <a href={""}>empty expression</a>
      <a href={"/chat"}>route expression</a>
    </>;`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const anchors = [];
  const collect = (node) => {
    if (ts.isJsxElement(node) && node.openingElement.tagName.getText(fixture) === "a") {
      anchors.push(node.openingElement);
    }
    ts.forEachChild(node, collect);
  };
  collect(fixture);
  const expected = ["#", "#", "", "/chat"];
  if (anchors.length !== expected.length || anchors.some((anchor, index) =>
    stringAttribute(anchor, "href") !== expected[index],
  )) {
    throw new Error(`String-attribute audit self-check failed: ${anchors.map((anchor) => stringAttribute(anchor, "href")).join(",")}`);
  }
}

function verifyHrefValidationDetector() {
  const fixture = ts.createSourceFile(
    "href-validation-fixture.tsx",
    `const fixture = (condition: boolean, route: string) => <>
      <a>Missing href</a>
      <a href>Boolean href</a>
      <a href={undefined}>Undefined href</a>
      <a href={null}>Null href</a>
      <a href={false}>False href</a>
      <a href="">Empty href</a>
      <a href="#">Placeholder href</a>
      <a href={condition ? "/jobs" : undefined}>Conditional missing href</a>
      <a href={condition ? "/jobs" : "/chat"}>Complete conditional href</a>
      <a href={condition && "/jobs"}>Possibly missing logical href</a>
      <a href="#section">Named fragment href</a>
      <a href={route}>Dynamic href</a>
      <a href={true && route}>Truthy logical href</a>
    </>;`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const anchors = [];
  const collect = (node) => {
    if (ts.isJsxElement(node) && node.openingElement.tagName.getText(fixture) === "a") {
      anchors.push(node.openingElement);
    } else if (ts.isJsxSelfClosingElement(node) && node.tagName.getText(fixture) === "a") {
      anchors.push(node);
    }
    ts.forEachChild(node, collect);
  };
  collect(fixture);
  const expected = [
    true, true, true, true, true, true, true,
    true, false, true, false, false, false,
  ];
  if (anchors.length !== expected.length || anchors.some((anchor, index) =>
    hrefMayBeInvalid(anchor) !== expected[index],
  )) {
    throw new Error(`Href-validation audit self-check failed: ${anchors.map(hrefMayBeInvalid).join(",")}`);
  }

  const schemeFixture = ts.createSourceFile(
    "href-scheme-fixture.tsx",
    `const fixture = <><a href="javascript:alert(1)">Script</a><a href="data:text/html,hi">Data</a><a href="https://example.com">HTTPS</a></>;`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const schemeAnchors = [];
  const collectSchemes = (node) => {
    if (ts.isJsxElement(node) && node.openingElement.tagName.getText(schemeFixture) === "a") {
      schemeAnchors.push(node.openingElement);
    }
    ts.forEachChild(node, collectSchemes);
  };
  collectSchemes(schemeFixture);
  const unsafeSchemes = schemeAnchors.map(hrefUsesDangerousScheme);
  if (JSON.stringify(unsafeSchemes) !== JSON.stringify([true, true, false])) {
    throw new Error(`Href-scheme audit self-check failed: ${unsafeSchemes.join(",")}`);
  }
}

function verifyFormControlNameDetector() {
  const fixture = ts.createSourceFile(
    "form-control-fixture.tsx",
    `const fixture = <>
      <label>Company<input /></label>
      <label htmlFor="status">Status</label><select id="status" />
      <textarea aria-label="Notes" />
      <input placeholder="Not an accessible label" />
    </>;`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const controls = [];
  const visit = (node, insideNamedLabel = false) => {
    if (ts.isJsxElement(node)) {
      const tagName = node.openingElement.tagName.getText(fixture);
      const childIsNamedLabel = insideNamedLabel
        || (tagName === "label" && hasTextContent(node.children));
      if (["input", "select", "textarea"].includes(tagName)) {
        controls.push({ node: node.openingElement, insideNamedLabel });
      }
      node.children.forEach((child) => visit(child, childIsNamedLabel));
      return;
    }
    if (ts.isJsxSelfClosingElement(node)) {
      if (["input", "select", "textarea"].includes(node.tagName.getText(fixture))) {
        controls.push({ node, insideNamedLabel });
      }
      return;
    }
    ts.forEachChild(node, (child) => visit(child, insideNamedLabel));
  };
  collectLabelTargets(fixture, fixture);
  visit(fixture);
  const named = controls.map(({ node, insideNamedLabel }) =>
    hasFormControlName(node, fixture, insideNamedLabel),
  );
  const expected = [true, true, true, false];
  if (named.length !== expected.length || named.some((value, index) => value !== expected[index])) {
    throw new Error(`Form-control label audit self-check failed: ${named.join(",")}`);
  }
  labelTargets.clear();
}

function verifyBlankTargetSecurityDetector() {
  const fixture = ts.createSourceFile(
    "blank-target-security-fixture.tsx",
    `const fixture = (target: string) => <>
      <a href="/same">Same tab</a>
      <a href="https://example.com" target="_blank" rel="noopener noreferrer">Safe new tab</a>
      <a href="https://example.com" target="_blank" rel="noopener">Missing noreferrer</a>
      <a href="https://example.com" target={target} rel="noopener noreferrer">Dynamic safe target</a>
      <a href="https://example.com" target={target}>Dynamic unsafe target</a>
    </>;`,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const anchors = [];
  const collect = (node) => {
    if (ts.isJsxElement(node) && node.openingElement.tagName.getText(fixture) === "a") {
      anchors.push(node.openingElement);
    } else if (ts.isJsxSelfClosingElement(node) && node.tagName.getText(fixture) === "a") {
      anchors.push(node);
    }
    ts.forEachChild(node, collect);
  };
  collect(fixture);
  const unsafe = anchors.map(targetOpensNewContextWithoutSafeRel);
  const expected = [false, false, true, false, true];
  if (unsafe.length !== expected.length || unsafe.some((value, index) => value !== expected[index])) {
    throw new Error(`Blank-target security audit self-check failed: ${unsafe.join(",")}`);
  }
}

verifyNoopDetector();
verifyClickableHostDetector();
verifyHookOrderDetector();
verifyDisclosureDetector();
verifyAccessibleNameDetector();
verifyDialogSemanticsDetector();
verifyLabelledByDetector();
verifyStringAttributeDetector();
verifyHrefValidationDetector();
verifyFormControlNameDetector();
verifyBlankTargetSecurityDetector();

const files = [...new Set([
  ...collectTsxFiles(sourceDirectory),
  ...collectTsxFiles(angelPaintSourceDirectory),
])];
for (const filePath of files) {
  const source = fs.readFileSync(filePath, "utf8");
  const sourceFile = ts.createSourceFile(filePath, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  labelTargets.clear();
  collectLabelTargets(sourceFile, sourceFile);
  inspectDisclosureMarkup(sourceFile, sourceFile, filePath);
  inspectHookOrder(sourceFile, sourceFile, filePath);
  visitSource(sourceFile, sourceFile, filePath);
}

for (const reference of labelledByReferences) {
  const missing = missingLabelledByIds(reference.value, declaredIds);
  if (missing.length) {
    issues.push(`${reference.label}: aria-labelledby references missing id${missing.length === 1 ? "" : "s"}: ${missing.join(", ")}`);
  }
}

if (issues.length) {
  console.error(issues.join("\n"));
  process.exitCode = 1;
} else {
  console.log(`PASS: ${files.length} TSX files, ${buttonsChecked} buttons, ${linksChecked} anchors, ${dialogsChecked} named dialogs, ${formControlsChecked} labelled form controls, ${customClickablesChecked} custom click targets audited.`);
}
