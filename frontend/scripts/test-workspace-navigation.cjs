const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "workspace-navigation.ts");
const compiled = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const moduleRecord = { exports: {} };
const runModule = vm.runInThisContext(`(function (exports, require, module) { ${compiled}\n})`, {
  filename: sourcePath,
});
runModule(moduleRecord.exports, require, moduleRecord);

const {
  createWorkspaceHistoryState,
  hashForRoute,
  isCareerRootLanding,
  isActiveWorkspaceRequest,
  restoreWorkspaceHistoryState,
  routeFromHash,
  shouldLoadConversationTranscript,
  shouldPushWorkspaceHistory,
  workspaceDocumentTitle,
} = moduleRecord.exports;

assert.equal(routeFromHash("#applications"), "applications");
assert.equal(routeFromHash("#unknown"), "chat");
assert.equal(isCareerRootLanding("/", ""), true);
assert.equal(isCareerRootLanding("/", "#chat"), false);
assert.equal(isCareerRootLanding("/argus", ""), false);
assert.equal(hashForRoute("memory"), "#memory");
assert.equal(shouldLoadConversationTranscript("chat"), true);
assert.equal(shouldLoadConversationTranscript("career"), true);
assert.equal(shouldLoadConversationTranscript("chat", true), false);
assert.equal(shouldLoadConversationTranscript("career", true), false);
assert.equal(shouldLoadConversationTranscript("applications"), false);
assert.equal(shouldLoadConversationTranscript("tasks"), false);
assert.equal(shouldLoadConversationTranscript("memory"), false);
assert.equal(workspaceDocumentTitle("general", true, null, null), "Новый диалог");
assert.equal(workspaceDocumentTitle("career", true, "career-draft", null), "Новый разбор");
assert.equal(workspaceDocumentTitle("career", false, "career-1", null), "Сохранённый разбор");
assert.equal(workspaceDocumentTitle("general", false, "general-1", "Проект Entropy"), "Проект Entropy");
assert.equal(workspaceDocumentTitle("general", false, "general-1", "Проект Entropy", "tasks"), "Задачи Veltrics");
assert.equal(workspaceDocumentTitle("general", false, "general-1", "Проект Entropy", "applications"), "Отклики");

const saved = {
  workspace: "general",
  generalConversationId: "general-1",
  careerConversationId: "career-1",
};
const applicationState = createWorkspaceHistoryState("applications", "career", "career-1", null);
assert.deepEqual(restoreWorkspaceHistoryState(applicationState, "#applications", saved), applicationState);
const careerRootState = createWorkspaceHistoryState("career", "career", "career-1", null, true);
assert.deepEqual(
  restoreWorkspaceHistoryState(careerRootState, "", saved, "/"),
  careerRootState,
  "browser history must restore the career workspace at its hashless root URL",
);
assert.equal(
  restoreWorkspaceHistoryState(null, "", saved, "/").workspace,
  "career",
  "a fresh hashless root history entry must resolve to career",
);
assert.equal(shouldPushWorkspaceHistory("http://localhost/#applications", "#applications", applicationState, applicationState), false);
assert.equal(shouldPushWorkspaceHistory("http://localhost/#applications", "#applications", null, applicationState), true);
const incompleteState = { ...applicationState, rootLanding: undefined };
assert.equal(restoreWorkspaceHistoryState(incompleteState, "#applications", saved).conversationId, "career-1");
const taskState = createWorkspaceHistoryState("tasks", "career", "career-1", "task-7");
assert.deepEqual(restoreWorkspaceHistoryState(taskState, "#tasks", saved), taskState);
assert.equal(shouldPushWorkspaceHistory("http://localhost/#applications", "#tasks", applicationState, taskState), true);
assert.equal(isActiveWorkspaceRequest(
  { workspace: "general", route: "chat", conversationId: null, epoch: 3 },
  { workspace: "general", route: "chat", conversationId: null, epoch: 3 },
  "general-created-after-send",
), true);
assert.equal(isActiveWorkspaceRequest(
  { workspace: "general", route: "tasks", conversationId: "general-1", epoch: 4 },
  { workspace: "general", route: "chat", conversationId: "general-1", epoch: 3 },
), false);
assert.equal(isActiveWorkspaceRequest(
  { workspace: "career", route: "career", conversationId: null, epoch: 3 },
  { workspace: "general", route: "chat", conversationId: null, epoch: 3 },
), false);
assert.equal(isActiveWorkspaceRequest(
  { workspace: "general", route: "chat", conversationId: null, epoch: 4 },
  { workspace: "general", route: "chat", conversationId: null, epoch: 3 },
), false);

const staleState = createWorkspaceHistoryState("applications", "career", "career-1", null);
const fallback = restoreWorkspaceHistoryState(staleState, "#chat", saved);
assert.equal(fallback.route, "chat");
assert.equal(fallback.workspace, "general");
assert.equal(fallback.conversationId, "general-1");
assert.equal(fallback.selectedTaskId, null);

const mismatchedState = createWorkspaceHistoryState("chat", "career", "career-1", null);
const normalized = restoreWorkspaceHistoryState(mismatchedState, "#chat", saved);
assert.equal(normalized.workspace, "general");
assert.equal(normalized.conversationId, "general-1");

const widgetsPath = path.join(__dirname, "..", "src", "WorkspaceWidgets.tsx");
const widgetsSource = ts.createSourceFile(
  widgetsPath,
  fs.readFileSync(widgetsPath, "utf8"),
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);
const matchDialogPath = path.join(__dirname, "..", "src", "CareerApplicationMatchDialog.tsx");
const matchDialogSource = ts.createSourceFile(
  matchDialogPath,
  fs.readFileSync(matchDialogPath, "utf8"),
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);
const helpDialogPath = path.join(__dirname, "..", "src", "WorkspaceHelpDialog.tsx");
const helpDialogSource = ts.createSourceFile(
  helpDialogPath,
  fs.readFileSync(helpDialogPath, "utf8"),
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);
const activityPanelPath = path.join(__dirname, "..", "src", "WorkspaceActivityPanel.tsx");
const activityPanelSource = ts.createSourceFile(
  activityPanelPath,
  fs.readFileSync(activityPanelPath, "utf8"),
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);
const appPath = path.join(__dirname, "..", "src", "App.tsx");
const appSource = ts.createSourceFile(
  appPath,
  fs.readFileSync(appPath, "utf8"),
  ts.ScriptTarget.Latest,
  true,
  ts.ScriptKind.TSX,
);
assert.match(appSource.text, /const rootLanding = isCareerRootLanding\(/, "The root URL must use the shared landing-route check.");
assert.match(appSource.text, /const careerEntry = rootLanding[\s\S]*?initialWorkspace: Workspace = careerEntry\s*\?\s*"career"/, "A fresh root visit must open the career workspace.");
assert.match(appSource.text, /const routeFromLocation = rootLanding \? "career"/, "Root-route initialization must stay in the career workspace after mount.");
assert.match(appSource.text, /const openHome = \(\) => \{[\s\S]*?setWorkspace\("career"\)[\s\S]*?navigateHistory\("career",[\s\S]*?url: "\/"/, "The Entropy logo must return to the career home.");
let trackerShortcutHandler;
function findTrackerShortcut(node) {
  if (ts.isJsxElement(node) && node.openingElement.tagName.getText(widgetsSource) === "button") {
    const attributes = node.openingElement.attributes.properties.filter(ts.isJsxAttribute);
    const className = attributes.find((attribute) => attribute.name.getText(widgetsSource) === "className");
    const classValue = className?.initializer;
    if (classValue && ts.isStringLiteral(classValue) && classValue.text === "career-tracker-shortcut") {
      const onClick = attributes.find((attribute) => attribute.name.getText(widgetsSource) === "onClick");
      if (onClick?.initializer && ts.isJsxExpression(onClick.initializer)) {
        trackerShortcutHandler = onClick.initializer.expression;
      }
    }
  }
  ts.forEachChild(node, findTrackerShortcut);
}
findTrackerShortcut(widgetsSource);
assert.ok(ts.isIdentifier(trackerShortcutHandler), "Career tracker shortcut can pass its navigation callback directly.");
assert.equal(trackerShortcutHandler.getText(widgetsSource), "onOpenTracker", "React click events must not be passed as tracker IDs.");
const applicationHandlers = new Map();
function collectApplicationHandlers(node) {
  if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer) {
    if (["openApplications", "openApplicationsForConversation", "openMatchedApplication"].includes(node.name.text)) {
      applicationHandlers.set(node.name.text, node.initializer);
    }
  }
  ts.forEachChild(node, collectApplicationHandlers);
}
collectApplicationHandlers(appSource);
assert.ok(ts.isArrowFunction(applicationHandlers.get("openApplications")));
assert.equal(applicationHandlers.get("openApplications").parameters.length, 0);
assert.ok(ts.isArrowFunction(applicationHandlers.get("openApplicationsForConversation")));
assert.equal(applicationHandlers.get("openApplicationsForConversation").parameters.length, 1);
const conversationApplicationLookup = applicationHandlers.get("openApplicationsForConversation").getText(appSource);
assert.match(conversationApplicationLookup, /conversation_id:\s*linkConversationId/, "The tracker lookup must stay scoped to the current conversation.");
assert.match(conversationApplicationLookup, /limit:\s*2/, "The lookup must detect when more than one card is linked to the conversation.");
assert.match(conversationApplicationLookup, /getCareerApplicationConversationMatch\(page\)/, "The lookup must classify zero, one, or multiple matching cards.");
assert.match(conversationApplicationLookup, /careerApplicationDescriptionDraft\(transcript\)/, "A new tracker card receives the first user message as an editable source draft.");
const multipleApplicationBranch = conversationApplicationLookup.match(/if\s*\(match\.kind\s*===\s*"multiple"\)\s*\{([\s\S]*?)\n\s*\}/)?.[1];
assert.ok(multipleApplicationBranch, "Multiple matching cards must have an explicit manual-choice path.");
assert.match(multipleApplicationBranch, /setApplicationMatchChoices\(/, "Multiple matches must show the application chooser.");
assert.match(multipleApplicationBranch, /applications:\s*match\.applications/, "The chooser must receive the matching cards.");
assert.doesNotMatch(multipleApplicationBranch, /showApplications\(/, "The lookup must not silently open an arbitrary matching card.");
const matchedApplicationHandler = applicationHandlers.get("openMatchedApplication");
assert.ok(ts.isArrowFunction(matchedApplicationHandler), "A user choice must open through a dedicated handler.");
assert.match(matchedApplicationHandler.getText(appSource), /showApplications\(choices\.conversationId,[\s\S]*?application\)/, "Selecting a match must open that exact linked application.");
assert.match(appSource.text, /<CareerApplicationMatchDialog\s+choices=\{applicationMatchChoices\}/, "The workspace must render its dedicated application chooser.");
assert.match(appSource.text, /<CareerApplications[\s\S]*?applicationDraftRequest=\{applicationDraftRequest\}/, "The workspace passes the source draft request to the career tracker.");
assert.match(appSource.text, /<CareerApplications[\s\S]*?onApplicationDraftConsumed=\{/, "The career tracker can acknowledge a consumed source draft.");
assert.match(matchDialogSource.text, /<dialog\s+className="application-match-dialog"[\s\S]*?aria-labelledby="application-match-title"/, "The match chooser must use a named native dialog.");
assert.match(matchDialogSource.text, /dialog\.showModal\(\)/, "The chooser must use native modal focus and dismissal behavior.");
assert.match(matchDialogSource.text, /firstChoiceRef\.current\?\.focus\(\)/, "Opening the chooser must focus its first choice.");
assert.match(appSource.text, /<WorkspaceHelpDialog\s+topic=\{helpTopic\}/, "The workspace must render the dedicated help dialog when a topic is selected.");
assert.match(appSource.text, /onClose=\{closeHelp\}/, "The workspace retains help-dialog visibility and focus restoration.");
assert.match(appSource.text, /onOpenLocalAgent=\{\(\) => openHelp\("local-agent"\)\}/, "The workspace must route local-agent help requests to the dedicated guide.");
assert.match(helpDialogSource.text, /role="dialog"\s+aria-modal="true"/, "The help dialog must announce a modal dialog to assistive technology.");
assert.match(helpDialogSource.text, /<CopyableCommand label="команду запуска локального агента" command="\.\\scripts\\run_workspace_agent\.ps1 -Local" \/>/, "The local-agent guide must expose its supported PowerShell launcher.");
assert.match(helpDialogSource.text, /event\.key === "Escape"[\s\S]*?onClose\(\)/, "Escape must dismiss the help dialog through its owner callback.");
assert.match(helpDialogSource.text, /event\.key !== "Tab"/, "The help dialog must handle keyboard focus navigation.");
assert.match(helpDialogSource.text, /dialog\.contains\(document\.activeElement\)/, "Focus must stay within the visible help dialog.");
assert.match(appSource.text, /<WorkspaceActivityPanel\s+loadError=\{loadError\}/, "The workspace must render its activity panel from current state.");
assert.match(appSource.text, /onOpenEvent=\{\(event\) => \{/, "The workspace retains navigation decisions for activity clicks.");
assert.match(activityPanelSource.text, /aria-label=\{observabilityActivityLabel\(/, "Activity rows expose contextual accessible names.");
assert.match(activityPanelSource.text, /onClick=\{\(\) => onOpenEvent\(event\)\}/, "Activity rows must invoke their navigation callback.");
assert.match(activityPanelSource.text, /onClick=\{\(\) => onOpenTask\(task\.id\)\}/, "Recent task rows must open the selected task.");
assert.match(activityPanelSource.text, /onClick=\{onRetryEvents\}/, "The activity error state must offer a working retry callback.");
assert.match(activityPanelSource.text, /onClick=\{onOpenComposer\}/, "The empty-state CTA must invoke the supplied composer callback.");
assert.match(activityPanelSource.text, /onClick=\{onOpenLocalAgent\}/, "The approval card must open the local-agent setup guide.");
assert.match(appSource.text, /onOpenComposer=\{openActivityComposer\}/, "The workspace must connect the CTA to its existing navigation handler.");

const activityComposer = appSource.statements
  .flatMap((statement) => statement.body ? [statement.body] : [])
  .flatMap((body) => body.statements || [])
  .flatMap((statement) => statement.declarationList?.declarations || [])
  .find((declaration) => declaration.name.getText(appSource) === "openActivityComposer")?.initializer;
assert.ok(ts.isArrowFunction(activityComposer), "The activity composer handler must be a named function.");
const activityComposerSource = activityComposer.getText(appSource);
assert.match(activityComposerSource, /leaveApplications\(\)/, "The CTA must leave the tracker before focusing the composer.");
assert.match(activityComposerSource, /requestAnimationFrame/, "The CTA must focus after the conversation view renders.");
assert.match(activityComposerSource, /input\.focus\(\)/, "The CTA must focus the visible message field.");
assert.match(activityComposerSource, /updateDraft\(/, "The career CTA must offer a starter prompt when the draft is empty.");
assert.match(appSource.text, /const \[currentRoute, setCurrentRoute\] = useState<WorkspaceRoute>/, "The workspace must keep its mutually exclusive route in one state value.");
assert.doesNotMatch(appSource.text, /set(?:Tasks|Applications|Memory)View/, "Route changes must not be split across independent view flags.");
assert.match(appSource.text, /const navigateHistory = \(route: WorkspaceRoute[\s\S]*?setCurrentRoute\(route\)/, "Programmatic navigation must update the route state with browser history.");
assert.match(appSource.text, /setCurrentRoute\(restored\.route\)/, "Back and Forward must restore the route from history.");
assert.match(appSource.text, /const openCareerProfile = \(\) => navigateToMemory\("career-profile"\)/, "Career onboarding must offer a direct path to edit its evidence profile.");
assert.match(appSource.text, /<MemoryCenter initialWorkspace=\{workspace\} initialEditSourceId=\{memoryEditSourceId\}/, "The requested profile edit must be passed into the memory view.");

const memoryCenterPath = path.join(__dirname, "..", "src", "MemoryCenter.tsx");
const memoryCenterText = fs.readFileSync(memoryCenterPath, "utf8");
assert.match(memoryCenterText, /initialEditSourceId: string \| null/, "The memory view accepts a requested source to edit.");
assert.match(memoryCenterText, /workspace !== "career" \|\| loading \|\| !snapshot \|\| initialEditHandled\.current/, "A requested profile edit waits for the career data and is handled once.");
assert.match(memoryCenterText, /if \(!source\?\.editable \|\| !source\.content_revision\)/, "The direct edit path keeps the same editable-source and revision checks.");
assert.match(memoryCenterText, /openEditor\(source\)/, "A valid requested career source opens the existing revision-aware editor.");
assert.match(memoryCenterText, /dialog\.showModal\(\);\s*editorTextarea\.current\?\.focus\(\)/, "Opening the context editor moves keyboard focus into the editable text.");
assert.match(memoryCenterText, /editingSource\?\.id === "career-profile"[\s\S]*?career-profile-guidance/, "Profile guidance appears only while editing the career profile.");
assert.match(memoryCenterText, /Оставляй только факты, которые сможешь подтвердить/, "Profile guidance reminds users to keep claims evidence-based.");
assert.match(widgetsSource.text, /className="career-profile-shortcut"[\s\S]*?onClick=\{onEditProfile\}/, "Career onboarding exposes the profile editor as a working button.");

console.log("PASS: browser history restores each workspace route and falls back to the saved conversation for stale entries.");
