import type { CareerActivityType, CareerApplication, CareerApplicationActivity, CareerApplicationStatus } from "./api";

export const careerApplicationStatusMeta: Record<CareerApplicationStatus, { label: string; short: string }> = {
  saved: { label: "Сохранена", short: "Сохранена" },
  preparing: { label: "Готовлю отклик", short: "Готовлю" },
  applied: { label: "Отклик отправлен", short: "Отправлено" },
  interview: { label: "Собеседование", short: "Интервью" },
  offer: { label: "Оффер", short: "Оффер" },
  rejected: { label: "Отказ", short: "Отказ" },
  no_response: { label: "Нет ответа", short: "Без ответа" },
  withdrawn: { label: "Снял отклик", short: "Снял отклик" },
  archived: { label: "В архиве", short: "Архив" },
};

export const careerApplicationStageGuidance: Record<CareerApplicationStatus, { title: string; description: string }> = {
  saved: {
    title: "Проверь вакансию",
    description: "Пока роль только сохранена. Сверь требования со своим опытом и реши, стоит ли готовить отклик.",
  },
  preparing: {
    title: "Подготовь материалы",
    description: "Проверь резюме и черновик письма. Этап «Готовлю отклик» не означает, что работодатель уже получил заявку.",
  },
  applied: {
    title: "Не потеряй следующий контакт",
    description: "Отмечай «Отклик отправлен» только после отправки на стороне работодателя. Запланируй дату follow-up, если она нужна.",
  },
  interview: {
    title: "Зафиксируй договорённости",
    description: "Сохрани заметки после разговора и дату, когда нужно вернуться к рекрутеру или команде.",
  },
  offer: {
    title: "Сверь условия предложения",
    description: "Оцени обязанности, команду и условия целиком. Если работодатель дал срок ответа, запиши его как следующий контакт.",
  },
  rejected: {
    title: "Сохрани полезную обратную связь",
    description: "Если работодатель поделился причиной отказа, добавь её в заметки и используй в следующих откликах.",
  },
  no_response: {
    title: "Работодатель не ответил",
    description: "Зафиксируй отсутствие ответа как отдельный исход. Если срок уместен, можно подготовить одно короткое напоминание.",
  },
  withdrawn: {
    title: "Ты снял отклик",
    description: "Сохрани причину в заметках, если она поможет при следующем поиске. История вакансии останется в трекере.",
  },
  archived: {
    title: "Вакансия в архиве",
    description: "Она скрыта из активного поиска, но запись и история остаются в трекере.",
  },
};

export type SubmittedCareerStage = Extract<CareerApplicationStatus, "applied" | "interview" | "offer" | "rejected" | "no_response" | "withdrawn">;

export interface CareerApplicationStageDistribution {
  submittedCount: number;
  stages: Array<{ status: SubmittedCareerStage; count: number; share: number }>;
}

export interface CareerApplicationReachedStages {
  submitted_count: number;
  interview_count: number;
  offer_count: number;
}

export interface CareerApplicationReachedStageMetrics {
  submittedCount: number;
  interviewCount: number;
  offerCount: number;
  interviewRate: number | null;
  offerRate: number | null;
}

export function careerApplicationReachedStageMetrics(
  reached: CareerApplicationReachedStages,
): CareerApplicationReachedStageMetrics {
  const submittedCount = Number.isFinite(reached.submitted_count)
    ? Math.max(0, Math.trunc(reached.submitted_count))
    : 0;
  const interviewCount = Math.min(
    submittedCount,
    Number.isFinite(reached.interview_count)
      ? Math.max(0, Math.trunc(reached.interview_count))
      : 0,
  );
  const offerCount = Math.min(
    submittedCount,
    Number.isFinite(reached.offer_count)
      ? Math.max(0, Math.trunc(reached.offer_count))
      : 0,
  );
  return {
    submittedCount,
    interviewCount,
    offerCount,
    interviewRate: submittedCount ? Math.round(interviewCount / submittedCount * 100) : null,
    offerRate: submittedCount ? Math.round(offerCount / submittedCount * 100) : null,
  };
}

export function careerApplicationStageDistribution(
  statusCounts: Record<CareerApplicationStatus, number>,
): CareerApplicationStageDistribution {
  const submittedStatuses: SubmittedCareerStage[] = ["applied", "interview", "offer", "rejected", "no_response", "withdrawn"];
  const stages = submittedStatuses.map((status) => {
    const value = statusCounts[status];
    const count = Number.isFinite(value) ? Math.max(0, Math.trunc(value)) : 0;
    return { status, count, share: 0 };
  });
  const submittedCount = stages.reduce((total, stage) => total + stage.count, 0);

  return {
    submittedCount,
    stages: stages.map((stage) => ({
      ...stage,
      share: submittedCount ? (stage.count / submittedCount) * 100 : 0,
    })),
  };
}

export function formatCareerDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : new Intl.DateTimeFormat("ru", { day: "numeric", month: "short" }).format(date);
}

export function formatCareerPlainDate(value: string) {
  const [year, month, day] = value.split("-").map(Number);
  const date = new Date(year, month - 1, day);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat("ru", { day: "numeric", month: "short" }).format(date);
}

export function formatCareerActivityTimestamp(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ""
    : new Intl.DateTimeFormat("ru", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(date);
}

export function careerApplicationActivityLabel(event: CareerApplicationActivity) {
  if (event.event_type === "created") return "Вакансия добавлена в трекер";
  if (event.event_type === "conversation_linked") {
    return event.from_value ? "Связанный карьерный разбор изменён" : "Карьерный разбор связан с вакансией";
  }
  if (event.event_type === "conversation_unlinked") return "Связь с карьерным разбором удалена";
  if (event.event_type === "status_changed") {
    const from = event.from_value
      ? careerApplicationStatusMeta[event.from_value as CareerApplicationStatus]?.short || event.from_value
      : "—";
    const to = event.to_value
      ? careerApplicationStatusMeta[event.to_value as CareerApplicationStatus]?.short || event.to_value
      : "—";
    return `Этап изменён: ${from} → ${to}`;
  }
  if (event.event_type.startsWith("manual_")) {
    const labels: Record<CareerActivityType, string> = {
      contact: "Контакт с работодателем",
      interview: "Собеседование",
      research: "Изучение компании",
      follow_up: "Повторное сообщение",
      other: "Заметка",
    };
    return labels[event.event_type.slice("manual_".length) as CareerActivityType] || "Запись по вакансии";
  }
  if (event.event_type !== "follow_up_changed") return "Изменение в карточке вакансии";
  const from = event.from_value ? formatCareerPlainDate(event.from_value) : "не задан";
  const to = event.to_value ? formatCareerPlainDate(event.to_value) : "не задан";
  return `Следующий контакт: ${from} → ${to}`;
}

export function careerFollowUpState(value: string | null, today: string) {
  if (!value) return null;
  if (value < today) return `Просрочено · ${formatCareerPlainDate(value)}`;
  if (value === today) return "Связаться сегодня";
  return `Связаться · ${formatCareerPlainDate(value)}`;
}

export function createCareerFollowUpDraft(application: CareerApplication) {
  const role = `вакансии «${application.job_title}» в компании ${application.company}`;
  const position = `позицию «${application.job_title}» в компании ${application.company}`;
  const greeting = application.contact_name.trim()
    ? `Здравствуйте, ${application.contact_name.trim()}!`
    : "Здравствуйте!";
  if (application.status === "interview") {
    return `${greeting}\n\nСпасибо за встречу и за возможность узнать больше о ${role}. Особенно заинтересовала тема [укажи конкретную задачу или часть разговора]. Буду рад обсудить её подробнее.\n\nПодскажите, пожалуйста, какие следующие шаги и когда ожидать обратную связь?\n\nС уважением`;
  }
  if (application.status === "offer") {
    return `${greeting}\n\nСпасибо за предложение на ${position}. Я внимательно изучаю условия и хотел бы уточнить: [впиши вопрос об условиях, если он есть]. Подскажите, пожалуйста, до какой даты нужно дать ответ?\n\nС уважением`;
  }
  return `${greeting}\n\nПишу, чтобы уточнить статус моего отклика на ${role}. Мой интерес к позиции сохраняется. Буду рад ответить на дополнительные вопросы.\n\nС уважением`;
}

export function createCareerMessageDraftSubject(
  application: Pick<CareerApplication, "status" | "job_title" | "company">,
) {
  const purpose = application.status === "interview"
    ? "Спасибо за интервью"
    : application.status === "offer" ? "Ответ на предложение" : "Follow-up по вакансии";
  return `${purpose} — ${application.job_title} · ${application.company}`;
}

