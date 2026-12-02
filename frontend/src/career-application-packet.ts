import type {
  CareerApplication,
  CareerApplicationActionItem,
  CareerApplicationActivity,
} from "./api";
import { careerActionItemStatusLabel } from "./career-action-items";
import {
  careerApplicationActivityLabel,
  careerApplicationStatusMeta,
  formatCareerActivityTimestamp,
} from "./career-application-presentation";

export type PacketSectionState = "ready" | "loading" | "unavailable";

export interface CareerApplicationPacketInput {
  application: CareerApplication;
  activity: CareerApplicationActivity[];
  activityState: PacketSectionState;
  actionItems: CareerApplicationActionItem[];
  actionItemsState: PacketSectionState;
  messageDraft: string;
  messageDraftSaved: boolean;
  messageDraftState: PacketSectionState;
  sourceUrl: string | null;
  contactUrl: string | null;
  contactEmail: string | null;
}

function cleanText(value: string | null | undefined): string {
  return (value || "").replace(/\r\n?/gu, "\n").trim();
}

function field(label: string, value: string | null | undefined): string | null {
  const normalized = cleanText(value);
  return normalized ? `${label}: ${normalized}` : null;
}

function section(title: string, value: string): string {
  return `${title}\n${"=".repeat(title.length)}\n${value.trim() || "Не заполнено."}`;
}

function sectionStateMessage(state: PacketSectionState, name: string): string | null {
  if (state === "ready") return null;
  if (state === "loading") return `${name} ещё загружается и не включена в файл.`;
  return `${name} не удалось загрузить; проверь её в карточке Entropy.`;
}

export function createCareerApplicationPacket(input: CareerApplicationPacketInput): string {
  const { application } = input;
  const details = [
    field("Компания", application.company),
    field("Вакансия", application.job_title),
    field("Этап в трекере", careerApplicationStatusMeta[application.status]?.label || application.status),
    field("Место работы", application.location),
    field("Зарплата из описания", application.salary_range),
    field("Интерес к вакансии", application.interest_rating === null ? null : `${application.interest_rating} из 5`),
    field("Следующий контакт / срок ответа", application.follow_up_date),
    field("Карточка добавлена", application.created_at),
    field("Карточка обновлена", application.updated_at),
    field("Ссылка на вакансию", input.sourceUrl),
    field("Контакт", application.contact_name),
    field("Email контакта", input.contactEmail),
    field("Профиль контакта", input.contactUrl),
  ].filter((line): line is string => line !== null);

  const blocks = [
    "ENTROPY — КАРТОЧКА ВАКАНСИИ",
    "Сводка собрана из сохранённых данных трекера. Entropy не отправляет отклики и сообщения работодателям.",
    "",
    details.join("\n"),
  ];

  if (cleanText(application.notes)) {
    blocks.push(section("Заметки по вакансии", cleanText(application.notes)));
  }
  if (cleanText(application.job_description)) {
    blocks.push(section("Описание вакансии", cleanText(application.job_description)));
  }

  const actionsUnavailable = sectionStateMessage(input.actionItemsState, "План действий");
  if (actionsUnavailable) {
    blocks.push(section("План действий", actionsUnavailable));
  } else {
    const actionLines = input.actionItems.map((item) =>
      `• ${item.due_date} · ${careerActionItemStatusLabel(item.status)} · ${cleanText(item.title)}`,
    );
    blocks.push(section("План действий", actionLines.join("\n") || "Пока нет запланированных шагов."));
  }

  const activityUnavailable = sectionStateMessage(input.activityState, "История вакансии");
  if (activityUnavailable) {
    blocks.push(section("История вакансии", activityUnavailable));
  } else {
    const activityLines = input.activity.map((event) => {
      const timestamp = formatCareerActivityTimestamp(event.created_at) || event.created_at;
      const note = cleanText(event.note);
      return `• ${timestamp} · ${careerApplicationActivityLabel(event)}${note ? `\n  ${note}` : ""}`;
    });
    blocks.push(section("История вакансии", activityLines.join("\n") || "Пока нет записей."));
  }

  const draft = cleanText(input.messageDraft);
  if (draft) {
    const saveNote = input.messageDraftSaved
      ? "локально сохранён; не отправлен"
      : "текущая версия; сохранение не подтверждено; не отправлен";
    blocks.push(section(`Черновик сообщения (${saveNote})`, draft));
  } else if (input.messageDraftState !== "ready") {
    blocks.push(section(
      "Черновик сообщения",
      sectionStateMessage(input.messageDraftState, "Черновик") || "Черновик пуст.",
    ));
  }

  return `${blocks.filter(Boolean).join("\n\n---\n\n").trim()}\n`;
}

function safeFilePart(value: string): string {
  return value
    .normalize("NFKC")
    .replace(/[\\/:*?"<>|\u0000-\u001f\u007f]/gu, " ")
    .replace(/\s+/gu, "-")
    .replace(/-+/gu, "-")
    .replace(/^[.-]+|[.-]+$/gu, "")
    .slice(0, 48) || "вакансия";
}

export function careerApplicationPacketFileName(company: string, jobTitle: string): string {
  return `Entropy-отклик-${safeFilePart(company)}-${safeFilePart(jobTitle)}.txt`;
}
