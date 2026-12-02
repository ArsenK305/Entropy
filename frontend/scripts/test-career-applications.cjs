const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "career-application-utils.ts");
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

const { careerActivityDiscardButtonLabel, careerActivityDiscardPrompt, careerApplicationRequestErrorMessage, careerEmptyResultsMessage, effectiveCareerSort, filterAndSortCareerApplications, hasUnsavedCareerActivityDraft, hasUpcomingFollowUp, hasUnsavedFormChanges, isCareerApplicationClosed, isCurrentCareerApplicationsRead, needsFollowUp, toggleCareerFilter } = moduleRecord.exports;
const today = "2026-11-15";

function application(id, overrides = {}) {
  return {
    id,
    company: "Example",
    job_title: "Backend developer",
    job_description: "",
    source_url: "",
    contact_name: "",
    contact_email: "",
    contact_url: "",
    location: "",
    salary_range: "",
    status: "saved",
    notes: "",
    conversation_id: null,
    follow_up_date: null,
    created_at: "2026-11-01T00:00:00+00:00",
    updated_at: "2026-11-01T00:00:00+00:00",
    ...overrides,
  };
}

const cases = [
  ["404 activity errors explain tracker/backend mismatch", () => {
    assert.equal(
      careerApplicationRequestErrorMessage({ status: 404 }, "fallback"),
      "Карточка есть в трекере, но backend не нашёл её. Проверь версию сервера и выбранную базу, перезапусти backend и обнови страницу.",
    );
  }],
  ["other activity errors keep their server message", () => {
    assert.equal(careerApplicationRequestErrorMessage(new Error("Database unavailable"), "fallback"), "Database unavailable");
    assert.equal(careerApplicationRequestErrorMessage(null, "Не удалось сохранить запись."), "Не удалось сохранить запись.");
  }],
  ["form dirty check accepts unchanged initial values", () => {
    const initial = { company: "Example", follow_up_date: null, notes: "" };
    assert.equal(hasUnsavedFormChanges({ ...initial }, initial), false);
  }],
  ["form dirty check treats blank optional values as equivalent", () => {
    assert.equal(
      hasUnsavedFormChanges({ follow_up_date: null }, { follow_up_date: "" }),
      false,
    );
  }],
  ["form dirty check catches an edited value", () => {
    assert.equal(
      hasUnsavedFormChanges({ company: "Changed" }, { company: "Example" }),
      true,
    );
  }],
  ["activity draft check ignores blank notes and catches hidden drafts", () => {
    assert.equal(hasUnsavedCareerActivityDraft("contact", "  \n "), false);
    assert.equal(hasUnsavedCareerActivityDraft("interview", ""), true);
    assert.equal(hasUnsavedCareerActivityDraft("contact", "Call the recruiter"), true);
  }],
  ["activity discard copy matches the requested action", () => {
    assert.equal(
      careerActivityDiscardPrompt("close-form", true),
      "Заметка ещё не сохранена. Закрыть форму и удалить черновик?",
    );
    assert.equal(
      careerActivityDiscardPrompt("close-details", true),
      "Заметка ещё не сохранена. Закрыть карточку и удалить черновик?",
    );
    assert.equal(
      careerActivityDiscardPrompt("replace-with-follow-up", true),
      "Заметка ещё не сохранена. Заменить её записью «Follow-up отправлен вручную.»?",
    );
    assert.equal(
      careerActivityDiscardPrompt("replace-with-contact", true),
      "Заметка ещё не сохранена. Заменить её записью «Благодарность после собеседования отправлена вручную.»?",
    );
    assert.equal(
      careerActivityDiscardPrompt("close-form", false),
      "Выбранное действие ещё не сохранено. Закрыть форму и удалить черновик?",
    );
    assert.equal(
      careerActivityDiscardPrompt("replace-with-follow-up", false),
      "Выбранное действие ещё не сохранено. Заменить его записью «Follow-up отправлен вручную.»?",
    );
    assert.equal(
      careerActivityDiscardPrompt("replace-with-contact", false),
      "Выбранное действие ещё не сохранено. Заменить его записью «Благодарность после собеседования отправлена вручную.»?",
    );
    assert.equal(careerActivityDiscardButtonLabel("replace-with-follow-up"), "Заменить заметку");
  }],
  ["search covers the saved job description", () => {
    const rows = [
      application("match", { job_description: "Событийная архитектура и Kafka" }),
      application("other", { job_description: "Python и PostgreSQL" }),
    ];
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "all", "kafka", "updated", today).map((row) => row.id),
      ["match"],
    );
  }],
  ["search covers recruiter and notes", () => {
    const rows = [
      application("contact", { contact_name: "Алия Иванова", contact_email: "aliya@example.com" }),
      application("notes", { notes: "Написать Алии после звонка" }),
      application("other", { company: "Другая компания" }),
    ];
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "all", "али", "updated", today).map((row) => row.id),
      ["contact", "notes"],
    );
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "all", "aliya@example.com", "updated", today).map((row) => row.id),
      ["contact"],
    );
  }],
  ["search normalizes Unicode like the backend career search", () => {
    const rows = [
      application("sharp-s", { company: "Straße Systems" }),
      application("compatibility", { company: "ＡＩＧ Labs" }),
      application("sigma", { company: "Μάιος Systems" }),
      application("other", { company: "Other Systems" }),
    ];
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "all", "STRASSE", "updated", today).map((row) => row.id),
      ["sharp-s"],
    );
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "all", "aig", "updated", today).map((row) => row.id),
      ["compatibility"],
    );
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "all", "ΜΆΙΟΣ", "updated", today).map((row) => row.id),
      ["sigma"],
    );
  }],
  ["follow-up filter includes offer deadlines and excludes closed stages", () => {
    const rows = [
      application("past", { follow_up_date: "2026-11-14", status: "applied" }),
      application("today", { follow_up_date: today, status: "interview" }),
      application("future", { follow_up_date: "2026-11-16", status: "applied" }),
      application("offer", { follow_up_date: "2026-11-14", status: "offer" }),
      application("no-response", { follow_up_date: "2026-11-14", status: "no_response" }),
      application("rejected", { follow_up_date: "2026-11-14", status: "rejected" }),
      application("withdrawn", { follow_up_date: "2026-11-14", status: "withdrawn" }),
      application("archived", { follow_up_date: "2026-11-14", status: "archived" }),
    ];
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "follow_up", "", "company", today).map((row) => row.id),
      ["past", "offer", "today"],
    );
    for (const closedApplication of rows.filter(({ id }) => ["no-response", "rejected", "withdrawn", "archived"].includes(id))) {
      assert.equal(needsFollowUp(closedApplication, today), false);
    }
    assert.equal(isCareerApplicationClosed(rows[3]), false, "an offer stays active until it is explicitly closed");
    for (const status of ["rejected", "no_response", "withdrawn", "archived"]) {
      assert.equal(isCareerApplicationClosed(application("closed", { status })), true);
    }
  }],
  ["upcoming follow-up filter includes offer deadlines and excludes closed stages", () => {
    const rows = [
      application("overdue", { follow_up_date: "2026-11-14", status: "applied" }),
      application("today", { follow_up_date: today, status: "interview" }),
      application("tomorrow", { follow_up_date: "2026-11-16", status: "applied" }),
      application("last-day", { follow_up_date: "2026-11-22", status: "saved" }),
      application("outside", { follow_up_date: "2026-11-23", status: "saved" }),
      application("offer", { follow_up_date: "2026-11-20", status: "offer" }),
      application("rejected", { follow_up_date: "2026-11-20", status: "rejected" }),
    ];
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "follow_up_week", "", "company", today).map((row) => row.id),
      ["tomorrow", "offer", "last-day"],
    );
    assert.equal(hasUpcomingFollowUp(rows[4], today), false);
  }],
  ["empty upcoming state describes the selected window", () => {
    assert.equal(
      careerEmptyResultsMessage("follow_up_week", ""),
      "На ближайшие 7 дней контакты не запланированы.",
    );
  }],
  ["empty state describes combined search and stage filters", () => {
    assert.equal(
      careerEmptyResultsMessage("interview", "backend"),
      "По текущему поиску и фильтру вакансий не найдено.",
    );
  }],
  ["follow-up sorting puts nearest dates first and blank dates last", () => {
    const rows = [
      application("blank"),
      application("later", { follow_up_date: "2026-11-17" }),
      application("near", { follow_up_date: "2026-11-16" }),
    ];
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "all", "", "follow_up", today).map((row) => row.id),
      ["near", "later", "blank"],
    );
    assert.equal(effectiveCareerSort("follow_up", "company"), "follow_up");
    assert.equal(effectiveCareerSort("follow_up_week", "company"), "follow_up");
    assert.equal(effectiveCareerSort("all", "company"), "company");
  }],
  ["same-company rows sort by role", () => {
    const rows = [
      application("senior", { company: "Альфа", job_title: "Senior backend" }),
      application("junior", { company: "Альфа", job_title: "Junior backend" }),
      application("beta", { company: "Бета" }),
    ];
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "all", "", "company", today).map((row) => row.id),
      ["junior", "senior", "beta"],
    );
  }],
  ["interest sorting prioritizes rating and places unrated roles last", () => {
    const rows = [
      application("unrated", { interest_rating: null, updated_at: "2026-11-20T00:00:00+00:00" }),
      application("three", { interest_rating: 3, updated_at: "2026-11-22T00:00:00+00:00" }),
      application("five", { interest_rating: 5, updated_at: "2026-11-10T00:00:00+00:00" }),
    ];
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "all", "", "interest", today).map((row) => row.id),
      ["five", "three", "unrated"],
    );
  }],
  ["updated sorting is newest first without mutating input", () => {
    const rows = [
      application("older", { updated_at: "2026-11-10T00:00:00+00:00" }),
      application("newer", { updated_at: "2026-11-14T00:00:00+00:00" }),
    ];
    assert.deepEqual(
      filterAndSortCareerApplications(rows, "all", "", "updated", today).map((row) => row.id),
      ["newer", "older"],
    );
    assert.deepEqual(rows.map((row) => row.id), ["older", "newer"]);
  }],
  ["stage filters toggle off when selected again", () => {
    assert.equal(toggleCareerFilter("all", "interview"), "interview");
    assert.equal(toggleCareerFilter("interview", "interview"), "all");
    assert.equal(toggleCareerFilter("offer", "offer"), "all");
    assert.equal(toggleCareerFilter("applied", "applied"), "all");
  }],
  ["changing a stage filter selects the new stage", () => {
    assert.equal(toggleCareerFilter("saved", "offer"), "offer");
    assert.equal(toggleCareerFilter("follow_up", "applied"), "applied");
  }],
  ["a late list response cannot replace a newer request or a local mutation", () => {
    assert.equal(isCurrentCareerApplicationsRead(4, 4, 2, 2), true);
    assert.equal(isCurrentCareerApplicationsRead(3, 4, 2, 2), false);
    assert.equal(isCurrentCareerApplicationsRead(4, 4, 1, 2), false);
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

console.log(`PASS: ${cases.length} career filter/sort checks.`);
