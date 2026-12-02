const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "..", "src", "career-action-items.ts");
const source = fs.readFileSync(sourcePath, "utf8");
const componentSource = fs.readFileSync(
  path.join(__dirname, "..", "src", "CareerApplicationActionItems.tsx"),
  "utf8",
);
const overviewSource = fs.readFileSync(
  path.join(__dirname, "..", "src", "CareerActionItemsOverview.tsx"),
  "utf8",
);
const nextActionWidgetSource = fs.readFileSync(
  path.join(__dirname, "..", "src", "CareerNextActionWidget.tsx"),
  "utf8",
);
const stylesSource = fs.readFileSync(
  path.join(__dirname, "..", "src", "career-applications.css"),
  "utf8",
);
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const sandbox = { exports: {}, require: () => ({}) };
vm.runInNewContext(compiled, sandbox, { filename: sourcePath });

const {
  careerActionItemStatusLabel,
  addCareerCalendarDays,
  careerActionItemDueLabel,
  formatCareerActionItemDate,
  getCareerActionSuggestions,
  isCareerActionItemDueToday,
  isCareerActionItemOverdue,
  sortCareerActionItems,
} = sandbox.exports;

const item = (id, status, due_date) => ({
  id,
  application_id: "application-1",
  title: `Action ${id}`,
  due_date,
  status,
  created_at: "2026-11-23T12:00:00+00:00",
  updated_at: "2026-11-23T12:00:00+00:00",
});

const ordered = sortCareerActionItems([
  item("cancelled", "cancelled", "2026-11-20"),
  item("later", "planned", "2026-11-28"),
  item("completed", "completed", "2026-11-19"),
  item("earlier", "planned", "2026-11-24"),
]);
assert.deepEqual(Array.from(ordered, ({ id }) => id), ["earlier", "later", "completed", "cancelled"]);
assert.equal(isCareerActionItemOverdue(item("late", "planned", "2026-11-22"), "2026-11-23"), true);
assert.equal(isCareerActionItemOverdue(item("done", "completed", "2026-11-22"), "2026-11-23"), false);
assert.equal(isCareerActionItemDueToday(item("today", "planned", "2026-11-23"), "2026-11-23"), true);
assert.equal(isCareerActionItemDueToday(item("done-today", "completed", "2026-11-23"), "2026-11-23"), false);
assert.match(careerActionItemDueLabel(item("late", "planned", "2026-11-22"), "2026-11-23"), /^Просрочено/u);
assert.match(careerActionItemDueLabel(item("today", "planned", "2026-11-23"), "2026-11-23"), /^Сегодня/u);
assert.match(careerActionItemDueLabel(item("tomorrow", "planned", "2026-11-24"), "2026-11-23"), /^Завтра/u);
assert.match(careerActionItemDueLabel(item("done", "completed", "2026-11-22"), "2026-11-23"), /^Срок/u);
assert.equal(careerActionItemStatusLabel("cancelled"), "Снято");
assert.match(formatCareerActionItemDate("2026-11-27"), /27.*нояб/iu);
assert.equal(addCareerCalendarDays("2026-11-30", 1), "2026-12-01");
assert.equal(addCareerCalendarDays("2024-02-28", 1), "2024-02-29");
assert.equal(getCareerActionSuggestions("saved").length, 2);
assert.equal(getCareerActionSuggestions("interview")[0].dueInDays, 1);
assert.match(
  getCareerActionSuggestions("saved", {
    hasJobDescription: false,
    hasSourceUrl: false,
    hasContact: false,
  })[0].title,
  /полный текст вакансии/u,
);
assert.match(
  getCareerActionSuggestions("applied", {
    hasJobDescription: true,
    hasSourceUrl: true,
    hasContact: false,
  })[0].title,
  /контакт рекрутера/u,
);
const noDetails = { hasJobDescription: false, hasSourceUrl: false, hasContact: false };
assert.equal(getCareerActionSuggestions("archived", noDetails).length, 0);
assert.equal(getCareerActionSuggestions("withdrawn", noDetails).length, 0);
assert.match(componentSource, /aria-label=\{`Изменить шаг «\$\{item\.title\}»`\}/u);
assert.match(componentSource, /<form className="career-action-item-edit" onSubmit=\{\(event\) => void saveEdit\(event, item\)\}>[\s\S]*?Название шага[\s\S]*?Срок/u);
assert.match(componentSource, /api\.updateCareerApplicationActionItem\(/u);
assert.match(componentSource, /Кнопка только заполняет форму/u);
assert.match(componentSource, /setTitle\(suggestion\.title\)/u);
assert.match(nextActionWidgetSource, /Не удалось обновить план\. Показаны последние загруженные данные\./u);
assert.match(nextActionWidgetSource, /\) : !error \? \([\s\S]*?План пока пуст/u);
assert.match(stylesSource, /\.career-action-suggestions button:focus-visible/u);
assert.match(overviewSource, /Действий запланировано:/u);
assert.match(overviewSource, /Пока нет запланированных действий/u);
assert.match(overviewSource, /Даты контакта показаны отдельно в сводке выше/u);
assert.match(overviewSource, /careerActionItemDueLabel\(item, today\)/u);
assert.match(componentSource, /careerActionItemDueLabel\(item, today\)/u);
assert.match(overviewSource, /isCareerActionItemDueToday\(item, today\)/u);
assert.match(componentSource, /isCareerActionItemDueToday\(item, today\)/u);
assert.match(stylesSource, /time\.is-due-today/u);

process.stdout.write("PASS: action-item ordering, dates, stage suggestions, edit affordance, and clear plan/follow-up labels.\n");
