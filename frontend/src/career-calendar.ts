export interface CareerFollowUpCalendarInput {
  id: string;
  company: string;
  job_title: string;
  follow_up_date: string;
}

function escapeCalendarText(value: string) {
  return value
    .replace(/\\/gu, "\\\\")
    .replace(/\r\n|\r|\n/gu, "\\n")
    .replace(/;/gu, "\\;")
    .replace(/,/gu, "\\,")
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/gu, "");
}

function foldCalendarLine(line: string) {
  const encoder = new TextEncoder();
  let folded = "";
  let byteLength = 0;

  for (const character of line) {
    const characterLength = encoder.encode(character).length;
    if (byteLength + characterLength > 75) {
      folded += "\r\n ";
      byteLength = 1;
    }
    folded += character;
    byteLength += characterLength;
  }

  return folded;
}

function getCalendarDates(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/u.test(value)) {
    throw new Error("Укажи корректную дату следующего контакта.");
  }
  const start = new Date(`${value}T00:00:00.000Z`);
  if (Number.isNaN(start.getTime()) || start.toISOString().slice(0, 10) !== value) {
    throw new Error("Укажи корректную дату следующего контакта.");
  }

  const end = new Date(start);
  end.setUTCDate(end.getUTCDate() + 1);
  if (end.getUTCFullYear() > 9999) {
    throw new Error("Эту дату нельзя записать в стандартный календарный файл.");
  }

  return {
    start: value.replaceAll("-", ""),
    end: end.toISOString().slice(0, 10).replaceAll("-", ""),
  };
}

function formatUtcTimestamp(value: Date) {
  return value.toISOString().replaceAll("-", "").replaceAll(":", "").replace(/\.\d{3}/u, "");
}

function createCalendarEventLines(input: CareerFollowUpCalendarInput, now: Date) {
  const dates = getCalendarDates(input.follow_up_date);
  const stableId = encodeURIComponent(input.id);
  const summary = `Контакт по вакансии — ${input.company}: ${input.job_title}`;
  const description = `Проверь статус отклика и запиши результат в Entropy.\nКомпания: ${input.company}\nВакансия: ${input.job_title}`;
  return [
    "BEGIN:VEVENT",
    `UID:${stableId}@entropy.local`,
    `DTSTAMP:${formatUtcTimestamp(now)}`,
    `DTSTART;VALUE=DATE:${dates.start}`,
    `DTEND;VALUE=DATE:${dates.end}`,
    `SUMMARY:${escapeCalendarText(summary)}`,
    `DESCRIPTION:${escapeCalendarText(description)}`,
    "CLASS:PRIVATE",
    "TRANSP:TRANSPARENT",
    "STATUS:CONFIRMED",
    "END:VEVENT",
  ];
}

function serializeCalendar(events: string[][]) {
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Entropy//Career Tracker//RU",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    ...events.flat(),
    "END:VCALENDAR",
  ];
  return `${lines.map(foldCalendarLine).join("\r\n")}\r\n`;
}

export function createCareerFollowUpCalendar(input: CareerFollowUpCalendarInput, now = new Date()) {
  return serializeCalendar([createCalendarEventLines(input, now)]);
}

export function createCareerFollowUpCalendarCollection(inputs: CareerFollowUpCalendarInput[], now = new Date()) {
  if (!inputs.length) {
    throw new Error("Добавь дату следующего контакта хотя бы для одной открытой вакансии.");
  }
  return serializeCalendar(inputs.map((input) => createCalendarEventLines(input, now)));
}

export function careerFollowUpCalendarFileName(input: CareerFollowUpCalendarInput) {
  const safeId = input.id.replace(/[^a-zA-Z0-9-]/gu, "-").slice(0, 80) || "application";
  return `entropy-follow-up-${input.follow_up_date}-${safeId}.ics`;
}
