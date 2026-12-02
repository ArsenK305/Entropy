const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "career-application-presentation.ts");
const source = fs.readFileSync(sourcePath, "utf8");
const trackerSource = fs.readFileSync(path.join(__dirname, "..", "src", "CareerApplications.tsx"), "utf8");
const detailFieldsSource = fs.readFileSync(path.join(__dirname, "..", "src", "CareerApplicationDetailsFields.tsx"), "utf8");
const stageDistributionSource = fs.readFileSync(path.join(__dirname, "..", "src", "CareerApplicationStageDistribution.tsx"), "utf8");
const messageDraftSource = fs.readFileSync(path.join(__dirname, "..", "src", "CareerApplicationMessageDraft.tsx"), "utf8");
const messageDraftHookSource = fs.readFileSync(path.join(__dirname, "..", "src", "useCareerApplicationMessageDraft.ts"), "utf8");
const formSource = fs.readFileSync(path.join(__dirname, "..", "src", "CareerApplicationFormContent.tsx"), "utf8");
const trackerStyles = fs.readFileSync(path.join(__dirname, "..", "src", "career-applications.css"), "utf8");
const workspaceStyles = fs.readFileSync(path.join(__dirname, "..", "public", "ui-polish.css"), "utf8");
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

const {
  careerApplicationActivityLabel,
  careerApplicationReachedStageMetrics,
  careerApplicationStageDistribution,
  careerApplicationStageGuidance,
  careerApplicationStatusMeta,
  careerFollowUpState,
  createCareerFollowUpDraft,
  createCareerMessageDraftSubject,
  formatCareerActivityTimestamp,
  formatCareerDate,
  formatCareerPlainDate,
} = moduleRecord.exports;

function application(overrides = {}) {
  return {
    id: "career-1",
    company: "Example",
    job_title: "Backend developer",
    job_description: "",
    source_url: "",
    contact_name: "",
    contact_url: "",
    location: "",
    salary_range: "",
    status: "applied",
    notes: "",
    conversation_id: null,
    follow_up_date: null,
    created_at: "2026-11-20T10:00:00Z",
    updated_at: "2026-11-21T10:00:00Z",
    ...overrides,
  };
}

function activity(event_type, from_value = null, to_value = null) {
  return { id: 1, event_type, from_value, to_value, note: "", created_at: "2026-11-21T10:00:00Z" };
}

const cases = [
  ["status labels and guidance cover every tracker stage", () => {
    const statuses = ["saved", "preparing", "applied", "interview", "offer", "rejected", "no_response", "withdrawn", "archived"];
    assert.deepEqual(Object.keys(careerApplicationStatusMeta), statuses);
    assert.deepEqual(Object.keys(careerApplicationStageGuidance), statuses);
    assert.equal(careerApplicationStatusMeta.applied.label, "Отклик отправлен");
    assert.match(careerApplicationStageGuidance.applied.description, /только после отправки/u);
  }],
  ["stage distribution counts only currently submitted statuses and handles empty or invalid counts", () => {
    const result = careerApplicationStageDistribution({
      saved: 5,
      preparing: 3,
      applied: 4,
      interview: 2,
      offer: 1,
      rejected: 3,
      no_response: 2,
      withdrawn: 1,
      archived: 8,
    });
    assert.equal(result.submittedCount, 13);
    assert.deepEqual(result.stages.map(({ status, count, share }) => ({ status, count, share })), [
      { status: "applied", count: 4, share: 400 / 13 },
      { status: "interview", count: 2, share: 200 / 13 },
      { status: "offer", count: 1, share: 100 / 13 },
      { status: "rejected", count: 3, share: 300 / 13 },
      { status: "no_response", count: 2, share: 200 / 13 },
      { status: "withdrawn", count: 1, share: 100 / 13 },
    ]);
    const empty = careerApplicationStageDistribution({
      saved: 0,
      preparing: 0,
      applied: 0,
      interview: 0,
      offer: 0,
      rejected: 0,
      no_response: 0,
      withdrawn: 0,
      archived: 7,
    });
    assert.equal(empty.submittedCount, 0);
    assert.deepEqual(empty.stages.map(({ share }) => share), [0, 0, 0, 0, 0, 0]);
    const invalid = careerApplicationStageDistribution({
      saved: 0,
      preparing: 0,
      applied: Number.NaN,
      interview: -4,
      offer: Number.POSITIVE_INFINITY,
      rejected: 1.9,
      no_response: 0,
      withdrawn: 0,
      archived: 0,
    });
    assert.equal(invalid.submittedCount, 1);
    assert.deepEqual(invalid.stages.map(({ count }) => count), [0, 0, 0, 1, 0, 0]);
  }],
  ["stage distribution legend toggles the matching tracker filter", () => {
    assert.match(
      stageDistributionSource,
      /function CareerApplicationStageDistribution\(\{\s*statusCounts,\s*reachedStages,\s*activeFilter,\s*onSelectStatus,/u,
    );
    assert.match(stageDistributionSource, /aria-pressed=\{activeFilter === stage\.status\}/u);
    assert.match(stageDistributionSource, /onClick=\{\(\) => onSelectStatus\(stage\.status\)\}/u);
    assert.match(stageDistributionSource, /«Нет ответа» и «Снял отклик»/u);
    assert.match(stageDistributionSource, /Нажми на статус, чтобы отфильтровать список\./u);
    assert.match(stageDistributionSource, /по текущим этапам и исходам/u);
    assert.match(
      trackerSource,
      /onSelectStatus=\{\(status\) => updateFilter\(\(current\) => toggleCareerFilter\(current, status\)\)\}/u,
    );
  }],
  ["historically reached career stages count each application once and use honest rates", () => {
    assert.deepEqual(careerApplicationReachedStageMetrics({
      submitted_count: 6,
      interview_count: 2,
      offer_count: 1,
    }), {
      submittedCount: 6,
      interviewCount: 2,
      offerCount: 1,
      interviewRate: 33,
      offerRate: 17,
    });
    assert.deepEqual(careerApplicationReachedStageMetrics({
      submitted_count: 0,
      interview_count: 0,
      offer_count: 0,
    }), {
      submittedCount: 0,
      interviewCount: 0,
      offerCount: 0,
      interviewRate: null,
      offerRate: null,
    });
    assert.deepEqual(careerApplicationReachedStageMetrics({
      submitted_count: 1,
      interview_count: 4,
      offer_count: Number.NaN,
    }), {
      submittedCount: 1,
      interviewCount: 1,
      offerCount: 0,
      interviewRate: 100,
      offerRate: 0,
    });
    assert.match(stageDistributionSource, /careerApplicationReachedStageMetrics\(reachedStages\)/u);
    assert.match(stageDistributionSource, /этапы отмечаются вручную/u);
    assert.match(stageDistributionSource, /без истории могут быть недосчитаны/u);
    assert.match(stageDistributionSource, /Entropy не отправляет отклики/u);
  }],
  ["tracker and mobile top actions can shrink without forcing horizontal overflow", () => {
    assert.match(trackerStyles, /\.career-tracker\s*\{[^}]*min-width\s*:\s*0\s*;/su);
    assert.match(trackerStyles, /\.career-header-actions\s*\{[^}]*min-width\s*:\s*0\s*;/su);
    assert.match(workspaceStyles, /@media\s*\(max-width:\s*700px\)[\s\S]*?\.top-actions\s*\{[^}]*min-width\s*:\s*0\s*;[^}]*flex-wrap\s*:\s*wrap/su);
    assert.match(workspaceStyles, /@media\s*\(max-width:\s*430px\)[\s\S]*?\.token-settings\s*\{[^}]*max-width\s*:\s*100%/su);
  }],
  ["date formatting handles timestamps and invalid input", () => {
    assert.notEqual(formatCareerDate("2026-11-21T10:00:00Z"), "");
    assert.notEqual(formatCareerActivityTimestamp("2026-11-21T10:00:00Z"), "");
    assert.equal(formatCareerDate("not-a-date"), "");
    assert.equal(formatCareerPlainDate("not-a-date"), "not-a-date");
  }],
  ["follow-up copy distinguishes missing, due, today, and upcoming dates", () => {
    assert.equal(careerFollowUpState(null, "2026-11-21"), null);
    assert.match(careerFollowUpState("2026-11-20", "2026-11-21"), /^Просрочено · /u);
    assert.equal(careerFollowUpState("2026-11-21", "2026-11-21"), "Связаться сегодня");
    assert.match(careerFollowUpState("2026-11-22", "2026-11-21"), /^Связаться · /u);
  }],
  ["activity labels explain state transitions and manual actions", () => {
    assert.equal(careerApplicationActivityLabel(activity("created")), "Вакансия добавлена в трекер");
    assert.equal(careerApplicationActivityLabel(activity("status_changed", "applied", "interview")), "Этап изменён: Отправлено → Интервью");
    assert.equal(careerApplicationActivityLabel(activity("status_changed", "unknown", "offer")), "Этап изменён: unknown → Оффер");
    assert.equal(careerApplicationActivityLabel(activity("manual_follow_up")), "Повторное сообщение");
  }],
  ["follow-up draft matches interview and application stages", () => {
    const interviewDraft = createCareerFollowUpDraft(application({ status: "interview", contact_name: "  Алиса  " }));
    assert.ok(interviewDraft.startsWith("Здравствуйте, Алиса!"));
    assert.match(interviewDraft, /узнать больше о вакансии «Backend developer» в компании Example/u);
    assert.match(interviewDraft, /\[укажи конкретную задачу или часть разговора\]/u);
    assert.match(interviewDraft, /какие следующие шаги и когда ожидать обратную связь/u);
    const appliedDraft = createCareerFollowUpDraft(application({ status: "applied" }));
    assert.ok(appliedDraft.startsWith("Здравствуйте!"));
    assert.match(appliedDraft, /уточнить статус моего отклика/u);
    const offerDraft = createCareerFollowUpDraft(application({ status: "offer" }));
    assert.match(offerDraft, /Спасибо за предложение на позицию «Backend developer» в компании Example/u);
    assert.match(offerDraft, /до какой даты нужно дать ответ/u);
    assert.match(offerDraft, /\[впиши вопрос об условиях, если он есть\]/u);
    assert.doesNotMatch(offerDraft, /принимаю предложение|согласен на предложение/u);
  }],
  ["email draft subject matches the current career stage", () => {
    assert.equal(
      createCareerMessageDraftSubject(application({ status: "offer" })),
      "Ответ на предложение — Backend developer · Example",
    );
    assert.equal(
      createCareerMessageDraftSubject(application({ status: "interview" })),
      "Спасибо за интервью — Backend developer · Example",
    );
    assert.match(
      trackerSource,
      /safeContactEmailDraftHref\(\s*selected\.contact_email,\s*createCareerMessageDraftSubject\(selected\),\s*messageDraft\.trim\(\)/u,
    );
    assert.match(messageDraftSource, /applicationStatus === "offer" \? "Ответ по предложению"/u);
    assert.match(messageDraftSource, /aria-label="Редактируемый черновик сообщения работодателю"/u);
  }],
  ["interview thank-you draft is reachable and records as a manual contact", () => {
    assert.match(
      trackerSource,
      /selected\.status === "interview" && \(\s*<button type="button" disabled=\{messageDraftSaveStatus === "loading" \|\| \(messageDraftSaveStatus === "error" && !hasMessageDraft\)\} onClick=\{prepareFollowUpMessage\}>\s*Подготовить письмо после интервью →\s*<\/button>\s*\)/u,
    );
    assert.match(
      trackerSource,
      /selected\.status === "interview"\s*\?\s*"replace-with-contact"\s*:\s*selected\.status === "offer"\s*\?\s*"replace-with-offer-response"\s*:\s*"replace-with-follow-up"/u,
    );
    assert.match(
      trackerSource,
      /openManualActivityDraft\(\s*"contact",\s*"Благодарность после собеседования отправлена вручную\."/u,
    );
  }],
  ["offer response draft is reachable and recorded as a manual contact", () => {
    assert.match(trackerSource, /Подготовить ответ на предложение →/u);
    assert.match(messageDraftSource, /applicationStatus === "offer"\s*\? "Ответ по предложению"/u);
    assert.match(trackerSource, /action === "replace-with-offer-response"/u);
    assert.match(
      trackerSource,
      /openManualActivityDraft\("contact", "Ответ на предложение отправлен вручную\."\)/u,
    );
  }],
  ["private message drafts use local backend persistence, not browser storage", () => {
    assert.match(messageDraftHookSource, /api\.careerApplicationMessageDraft\(applicationId\)/u);
    assert.match(messageDraftHookSource, /api\.saveCareerApplicationMessageDraft\(targetApplicationId, text\)/u);
    assert.match(messageDraftHookSource, /api\.deleteCareerApplicationMessageDraft\(targetApplicationId\)/u);
    assert.match(messageDraftHookSource, /requestId !== loadRequest\.current/u);
    assert.match(messageDraftHookSource, /setTimeout\([\s\S]*?\}, 450\)/u);
    assert.doesNotMatch(`${trackerSource}\n${messageDraftHookSource}`, /getCareerFollowUpDraftStorage|readCareerFollowUpDraft|saveCareerFollowUpDraft/u);
    assert.match(messageDraftSource, /"Черновик сохранён локально\. Entropy не отправляет письмо\."/u);
  }],
  ["closing a card cannot discard activity while a draft write is pending", () => {
    assert.match(
      trackerSource,
      /action === "close-details" && messageDraftSaveStatus === "saving"/u,
    );
    assert.match(
      trackerSource,
      /activityDiscardAction === "close-details" && messageDraftSaveStatus === "saving"/u,
    );
  }],
  ["offers remain actionable until the person closes the application", () => {
    assert.match(careerApplicationStageGuidance.offer.description, /срок ответа.*следующий контакт/iu);
    assert.match(formSource, /values\.status === "offer" \? "Срок ответа \/ следующий контакт" : "Следующий контакт"/u);
    assert.match(detailFieldsSource, /application\.status === "offer" \? "Срок ответа \/ следующий контакт"/u);
    assert.match(trackerSource, /selected\.follow_up_date \? "Изменить срок ответа" : "Задать срок ответа"/u);
  }],
];

for (const [name, run] of cases) {
  try {
    run();
  } catch (error) {
    error.message = `${name}: ${error.message}`;
    throw error;
  }
}

console.log(`PASS: ${cases.length} career presentation checks.`);
