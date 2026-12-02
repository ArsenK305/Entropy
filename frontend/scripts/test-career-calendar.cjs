const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "career-calendar.ts");
const source = fs.readFileSync(sourcePath, "utf8");
const trackerSource = fs.readFileSync(path.join(__dirname, "..", "src", "CareerApplications.tsx"), "utf8");
const collectionSource = fs.readFileSync(path.join(__dirname, "..", "src", "useCareerApplicationCollection.ts"), "utf8");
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
  createCareerFollowUpCalendar,
  createCareerFollowUpCalendarCollection,
  careerFollowUpCalendarFileName,
} = moduleRecord.exports;
const fixedNow = new Date("2026-11-21T09:08:07.123Z");
const cases = [
  ["creates an all-day event with the next-day exclusive end", () => {
    const calendar = createCareerFollowUpCalendar({
      id: "entropy-career-123",
      company: "Example",
      job_title: "Backend",
      follow_up_date: "2026-11-23",
    }, fixedNow);
    assert.match(calendar, /DTSTAMP:20261121T090807Z/u);
    assert.match(calendar, /DTSTART;VALUE=DATE:20261123/u);
    assert.match(calendar, /DTEND;VALUE=DATE:20261124/u);
    assert.match(calendar, /TRANSP:TRANSPARENT/u);
    assert.match(calendar, /STATUS:CONFIRMED/u);
    assert.equal(calendar.endsWith("\r\n"), true);
  }],
  ["handles leap days and escapes user text instead of creating properties", () => {
    const calendar = createCareerFollowUpCalendar({
      id: "career/id",
      company: "Example, Inc.;\nBEGIN:VEVENT",
      job_title: "Backend\\Engineer",
      follow_up_date: "2028-02-29",
    }, fixedNow);
    const unfolded = calendar.replace(/\r\n[ \t]/gu, "");
    assert.match(calendar, /DTSTART;VALUE=DATE:20280229/u);
    assert.match(calendar, /DTEND;VALUE=DATE:20280301/u);
    assert.match(unfolded, /UID:career%2Fid@entropy\.local/u);
    assert.match(unfolded, /Example\\, Inc\.\\;\\nBEGIN:VEVENT/u);
    assert.match(unfolded, /Backend\\\\Engineer/u);
    assert.equal(unfolded.split("\r\n").filter((line) => line === "BEGIN:VEVENT").length, 1);
  }],
  ["collects several follow-ups into one private calendar without losing stable event IDs", () => {
    const calendar = createCareerFollowUpCalendarCollection([
      {
        id: "entropy-career-1",
        company: "Northstar",
        job_title: "Backend Engineer",
        follow_up_date: "2026-11-23",
      },
      {
        id: "entropy-career-2",
        company: "Example, Inc.",
        job_title: "Platform Developer",
        follow_up_date: "2026-12-02",
      },
    ], fixedNow);
    const unfolded = calendar.replace(/\r\n[ \t]/gu, "");
    assert.equal(unfolded.split("\r\n").filter((line) => line === "BEGIN:VEVENT").length, 2);
    assert.match(unfolded, /UID:entropy-career-1@entropy\.local/u);
    assert.match(unfolded, /UID:entropy-career-2@entropy\.local/u);
    assert.match(unfolded, /DTSTART;VALUE=DATE:20261123/u);
    assert.match(unfolded, /DTSTART;VALUE=DATE:20261202/u);
    assert.match(unfolded, /SUMMARY:Контакт по вакансии — Example\\, Inc\.: Platform Developer/u);
    assert.equal((unfolded.match(/CLASS:PRIVATE/gu) || []).length, 2);
    assert.equal(unfolded.endsWith("END:VCALENDAR\r\n"), true);
  }],
  ["requires at least one event for a bulk calendar", () => {
    assert.throws(
      () => createCareerFollowUpCalendarCollection([], fixedNow),
      /хотя бы для одной открытой вакансии/u,
    );
  }],
  ["the tracker exports every open follow-up independently of the current filter", () => {
    assert.match(trackerSource, /aria-label="Экспортировать даты контактов в календарь"[\s\S]*?onClick=\{\(\) => void exportAllFollowUpsToCalendar\(\)\}/u);
    assert.match(collectionSource, /fetchAllApplications\(dataRevision, \{ search: "", filter: "all" \}\)/u);
    assert.match(collectionSource, /application\.follow_up_date && !isCareerApplicationClosed\(application\)/u);
    assert.match(collectionSource, /new Blob\(\[calendar\], \{ type: "text\/calendar;charset=utf-8" \}\)/u);
    assert.match(collectionSource, /Entropy не подключается к календарю и не отправляет напоминания/u);
  }],
  ["removes disallowed control characters from calendar text", () => {
    const calendar = createCareerFollowUpCalendar({
      id: "career-123",
      company: "North\u0000Star\u001b Group",
      job_title: "Backend\u0007 Engineer",
      follow_up_date: "2026-11-23",
    }, fixedNow);
    const unfolded = calendar.replace(/\r\n[ \t]/gu, "");
    assert.match(unfolded, /SUMMARY:Контакт по вакансии — NorthStar Group: Backend Engineer/u);
    assert.doesNotMatch(unfolded.replace(/\r\n/gu, ""), /[\u0000-\u001F\u007F]/u);
  }],
  ["folds long UTF-8 lines at no more than 75 octets", () => {
    const calendar = createCareerFollowUpCalendar({
      id: "career-123",
      company: "Очень длинное название компании ".repeat(8),
      job_title: "Backend Engineer",
      follow_up_date: "2026-11-23",
    }, fixedNow);
    const encodedLines = calendar.split("\r\n").filter(Boolean);
    for (const line of encodedLines) {
      assert.ok(Buffer.byteLength(line, "utf8") <= 75, `${Buffer.byteLength(line, "utf8")} octets: ${line}`);
    }
  }],
  ["rejects impossible dates and builds a safe filename", () => {
    assert.throws(() => createCareerFollowUpCalendar({
      id: "career-123",
      company: "Example",
      job_title: "Backend",
      follow_up_date: "2026-02-30",
    }, fixedNow), /корректную дату/u);
    assert.equal(
      careerFollowUpCalendarFileName({
        id: "entropy-career/123",
        company: "Example",
        job_title: "Backend",
        follow_up_date: "2026-11-23",
      }),
      "entropy-follow-up-2026-11-23-entropy-career-123.ics",
    );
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

console.log(`PASS: ${cases.length} career calendar checks.`);
