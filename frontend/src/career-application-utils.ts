import type { CareerActivityType, CareerApplication, CareerApplicationStatus } from "./api";

export type CareerFilter = "all" | "follow_up" | "follow_up_week" | CareerApplicationStatus;
export type CareerSortOrder = "updated" | "follow_up" | "company" | "interest";
export type CareerActivityDiscardAction =
  | "close-form"
  | "close-details"
  | "replace-with-follow-up"
  | "replace-with-contact"
  | "replace-with-offer-response";

const closedStatuses: CareerApplicationStatus[] = ["rejected", "no_response", "withdrawn", "archived"];

export function isCareerApplicationClosed(application: Pick<CareerApplication, "status">) {
  return closedStatuses.includes(application.status);
}

export function normalizeCareerSearchText(value: string) {
  return value
    .normalize("NFKC")
    .trim()
    .replace(/\s+/gu, " ")
    .toLocaleLowerCase("ru")
    .replace(/[ßẞ]/gu, "ss")
    .replace(/\u03c2/gu, "\u03c3");
}

export function isCurrentCareerApplicationsRead(
  requestId: number,
  currentRequestId: number,
  dataRevision: number,
  currentDataRevision: number,
) {
  return requestId === currentRequestId && dataRevision === currentDataRevision;
}

export function hasUnsavedFormChanges<T extends object>(current: T, initial: T) {
  return (Object.keys(current) as Array<keyof T>).some(
    (key) => (current[key] ?? "") !== (initial[key] ?? ""),
  );
}

export function hasUnsavedCareerActivityDraft(activityType: CareerActivityType, note: string) {
  return activityType !== "contact" || Boolean(note.trim());
}

export function careerActivityDiscardPrompt(action: CareerActivityDiscardAction, hasNote: boolean) {
  const draft = hasNote ? "Заметка ещё не сохранена." : "Выбранное действие ещё не сохранено.";
  if (action === "close-form") return `${draft} Закрыть форму и удалить черновик?`;
  if (action === "close-details") return `${draft} Закрыть карточку и удалить черновик?`;
  const replacement = action === "replace-with-contact"
    ? "Благодарность после собеседования отправлена вручную."
    : "Follow-up отправлен вручную.";
  return hasNote
    ? `${draft} Заменить её записью «${replacement}»?`
    : `${draft} Заменить его записью «${replacement}»?`;
}

export function careerActivityDiscardButtonLabel(action: CareerActivityDiscardAction) {
  if (action === "close-form") return "Удалить черновик и закрыть форму";
  if (action === "close-details") return "Удалить черновик и закрыть карточку";
  return "Заменить заметку";
}

export function toggleCareerFilter(current: CareerFilter, target: CareerFilter): CareerFilter {
  return current === target ? "all" : target;
}

export function effectiveCareerSort(filter: CareerFilter, sortOrder: CareerSortOrder): CareerSortOrder {
  return filter === "follow_up" || filter === "follow_up_week" ? "follow_up" : sortOrder;
}

export function careerEmptyResultsMessage(filter: CareerFilter, search: string) {
  const hasSearch = Boolean(search.trim());
  if (hasSearch && filter !== "all") return "По текущему поиску и фильтру вакансий не найдено.";
  if (hasSearch) return "По этому запросу вакансий не найдено.";
  if (filter === "follow_up_week") return "На ближайшие 7 дней контакты не запланированы.";
  if (filter === "follow_up") return "Нет вакансий с просроченным или сегодняшним контактом.";
  return "На выбранном этапе вакансий нет.";
}

export function careerApplicationRequestErrorMessage(error: unknown, fallbackMessage: string) {
  if (typeof error === "object" && error !== null && "status" in error && error.status === 404) {
    return "Карточка есть в трекере, но backend не нашёл её. Проверь версию сервера и выбранную базу, перезапусти backend и обнови страницу.";
  }
  if (error instanceof Error && error.message.trim()) return error.message;
  return fallbackMessage;
}

export function needsFollowUp(application: CareerApplication, today: string) {
  return Boolean(
    application.follow_up_date
      && application.follow_up_date <= today
      && !isCareerApplicationClosed(application),
  );
}

export function hasUpcomingFollowUp(application: CareerApplication, today: string) {
  if (!application.follow_up_date || isCareerApplicationClosed(application)) return false;
  const [year, month, day] = today.split("-").map(Number);
  const through = new Date(Date.UTC(year, month - 1, day + 7)).toISOString().slice(0, 10);
  return application.follow_up_date > today && application.follow_up_date <= through;
}

export function filterAndSortCareerApplications(
  applications: CareerApplication[],
  filter: CareerFilter,
  search: string,
  sortOrder: CareerSortOrder,
  today: string,
): CareerApplication[] {
  const query = normalizeCareerSearchText(search);
  const result = applications.filter((application) => {
    const matchesFilter = filter === "all"
      || (filter === "follow_up" && needsFollowUp(application, today))
      || (filter === "follow_up_week" && hasUpcomingFollowUp(application, today))
      || application.status === filter;
    const searchableText = normalizeCareerSearchText([
      application.company,
      application.job_title,
      application.job_description,
      application.location,
      application.contact_name,
      application.contact_email,
      application.notes,
    ].filter(Boolean).join(" "));
    return matchesFilter && (!query || searchableText.includes(query));
  });

  const effectiveSort = effectiveCareerSort(filter, sortOrder);
  result.sort((left, right) => {
    if (effectiveSort === "follow_up") {
      const dateOrder = (left.follow_up_date || "9999-12-31")
        .localeCompare(right.follow_up_date || "9999-12-31");
      return dateOrder || right.updated_at.localeCompare(left.updated_at);
    }
    if (effectiveSort === "company") {
      const companyOrder = left.company.localeCompare(
        right.company,
        "ru",
        { sensitivity: "base" },
      );
      return companyOrder || left.job_title.localeCompare(
        right.job_title,
        "ru",
        { sensitivity: "base" },
      );
    }
    if (effectiveSort === "interest") {
      const interestOrder = (right.interest_rating || 0) - (left.interest_rating || 0);
      return interestOrder || right.updated_at.localeCompare(left.updated_at);
    }
    return right.updated_at.localeCompare(left.updated_at);
  });
  return result;
}
