import type { CareerApplicationActionItem, CareerActionItemStatus } from "./api";
import type { CareerApplicationStatus } from "./api";

export interface CareerActionSuggestion {
  title: string;
  dueInDays: number;
}

export interface CareerActionSuggestionContext {
  hasJobDescription: boolean;
  hasSourceUrl: boolean;
  hasContact: boolean;
}

const careerActionSuggestions: Partial<Record<CareerApplicationStatus, CareerActionSuggestion[]>> = {
  saved: [
    { title: "Сверить обязательные требования со своим опытом", dueInDays: 1 },
    { title: "Найти контакт рекрутера или команды", dueInDays: 2 },
  ],
  preparing: [
    { title: "Проверить факты и цифры в резюме", dueInDays: 1 },
    { title: "Сверить черновик отклика с требованиями", dueInDays: 1 },
  ],
  applied: [
    { title: "Проверить, появился ли ответ по вакансии", dueInDays: 7 },
    { title: "Подготовить короткий follow-up, если ответа не будет", dueInDays: 7 },
  ],
  interview: [
    { title: "Подготовить примеры опыта под требования вакансии", dueInDays: 1 },
    { title: "Записать вопросы работодателю", dueInDays: 1 },
  ],
  offer: [
    { title: "Сверить условия, обязанности и срок ответа", dueInDays: 1 },
    { title: "Подготовить вопросы по предложению", dueInDays: 1 },
  ],
  rejected: [
    { title: "Записать обратную связь и выводы для следующих откликов", dueInDays: 1 },
  ],
  no_response: [
    { title: "Решить, уместно ли отправить одно напоминание", dueInDays: 1 },
  ],
};

export function getCareerActionSuggestions(
  status: CareerApplicationStatus,
  context: CareerActionSuggestionContext = {
    hasJobDescription: true,
    hasSourceUrl: true,
    hasContact: true,
  },
) {
  if (["rejected", "withdrawn", "archived"].includes(status)) {
    return careerActionSuggestions[status] || [];
  }
  const contextSuggestions: CareerActionSuggestion[] = [];
  if (!context.hasJobDescription) {
    contextSuggestions.push({
      title: "Добавить полный текст вакансии для точного разбора",
      dueInDays: 0,
    });
  }
  if (!context.hasSourceUrl) {
    contextSuggestions.push({ title: "Сохранить ссылку на вакансию", dueInDays: 0 });
  }
  if (
    !context.hasContact
    && ["applied", "interview", "offer"].includes(status)
  ) {
    contextSuggestions.push({
      title: "Добавить имя или контакт рекрутера",
      dueInDays: 1,
    });
  }
  return [...contextSuggestions, ...(careerActionSuggestions[status] || [])].slice(0, 2);
}

export function addCareerCalendarDays(value: string, days: number) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/u.exec(value);
  if (!match || !Number.isInteger(days) || Math.abs(days) > 3650) return value;
  const [, year, month, day] = match;
  const date = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day)));
  if (
    date.getUTCFullYear() !== Number(year)
    || date.getUTCMonth() + 1 !== Number(month)
    || date.getUTCDate() !== Number(day)
  ) return value;
  date.setUTCDate(date.getUTCDate() + days);
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}-${String(date.getUTCDate()).padStart(2, "0")}`;
}

const statusOrder: Record<CareerActionItemStatus, number> = {
  planned: 0,
  completed: 1,
  cancelled: 2,
};

export function sortCareerActionItems(items: CareerApplicationActionItem[]) {
  return [...items].sort((left, right) =>
    statusOrder[left.status] - statusOrder[right.status]
    || left.due_date.localeCompare(right.due_date)
    || left.created_at.localeCompare(right.created_at)
    || left.id.localeCompare(right.id));
}

export function isCareerActionItemOverdue(
  item: Pick<CareerApplicationActionItem, "status" | "due_date">,
  today: string,
) {
  return item.status === "planned" && item.due_date < today;
}

export function isCareerActionItemDueToday(
  item: Pick<CareerApplicationActionItem, "status" | "due_date">,
  today: string,
) {
  return item.status === "planned" && item.due_date === today;
}

export function careerActionItemDueLabel(
  item: Pick<CareerApplicationActionItem, "status" | "due_date">,
  today: string,
) {
  const date = formatCareerActionItemDate(item.due_date);
  if (isCareerActionItemOverdue(item, today)) return `Просрочено · ${date}`;
  if (item.due_date === today) return `Сегодня · ${date}`;
  if (item.due_date === addCareerCalendarDays(today, 1)) return `Завтра · ${date}`;
  return `Срок · ${date}`;
}

export function careerActionItemStatusLabel(status: CareerActionItemStatus) {
  switch (status) {
    case "planned": return "В плане";
    case "completed": return "Выполнено";
    case "cancelled": return "Снято";
  }
}

export function formatCareerActionItemDate(value: string) {
  const [year, month, day] = value.split("-").map(Number);
  const date = new Date(Date.UTC(year, month - 1, day, 12));
  return new Intl.DateTimeFormat("ru", {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  }).format(date);
}
