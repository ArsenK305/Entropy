import { useEffect, useState } from "react";
import {
  api,
  type CareerActionItemsOverview as CareerActionItemsOverviewData,
  type CareerApplication,
} from "./api";
import {
  careerActionItemDueLabel,
  isCareerActionItemDueToday,
  isCareerActionItemOverdue,
} from "./career-action-items";
import { useLocalDate } from "./useLocalDate";

interface CareerActionItemsOverviewProps {
  reloadKey: number;
  onOpenApplication: (application: CareerApplication, trigger: HTMLElement) => void;
}

export function CareerActionItemsOverview({
  reloadKey,
  onOpenApplication,
}: CareerActionItemsOverviewProps) {
  const [overview, setOverview] = useState<CareerActionItemsOverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [retryKey, setRetryKey] = useState(0);
  const today = useLocalDate();

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    void api.careerActionItemsOverview(today)
      .then((result) => {
        if (active) setOverview(result);
      })
      .catch((requestError: unknown) => {
        if (active) {
          setError(requestError instanceof Error && requestError.message
            ? requestError.message
            : "Не удалось загрузить следующие шаги.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [reloadKey, retryKey, today]);

  return (
    <section className="career-action-overview" aria-labelledby="career-action-overview-title">
      <header>
        <div>
          <span>ПЛАН ПОИСКА</span>
          <h2 id="career-action-overview-title">План действий</h2>
          <p>Действий запланировано: {overview?.planned_count ?? "—"}</p>
        </div>
        <div className="career-action-overview-counts" aria-label="Сроки запланированных действий">
          <span className={overview?.due_count ? "is-due" : undefined}>
            Сегодня или просрочено <b>{overview?.due_count ?? "—"}</b>
          </span>
          <span>
            Следующие 7 дней <b>{overview?.upcoming_count ?? "—"}</b>
          </span>
        </div>
      </header>
      {error ? (
        <div className="career-action-overview-error" role="alert">
          <span>{error}</span>
          <button type="button" onClick={() => setRetryKey((value) => value + 1)} disabled={loading}>
            Повторить
          </button>
        </div>
      ) : loading && !overview ? (
        <p className="career-action-overview-empty" role="status">Загружаю запланированные действия…</p>
      ) : overview?.items.length ? (
        <ul className="career-action-overview-list">
          {overview.items.map(({ item, application }) => {
            const overdue = isCareerActionItemOverdue(item, today);
            const dueToday = isCareerActionItemDueToday(item, today);
            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={(event) => onOpenApplication(application, event.currentTarget)}
                  aria-label={`Открыть шаг «${item.title}» по вакансии ${application.job_title} в ${application.company}`}
                >
                  <span className="career-action-overview-copy">
                    <b>{item.title}</b>
                    <small>{application.job_title} · {application.company}</small>
                  </span>
                  <time
                    className={
                      overdue ? "is-overdue" : dueToday ? "is-due-today" : undefined
                    }
                    dateTime={item.due_date}
                  >
                    {careerActionItemDueLabel(item, today)}
                  </time>
                  <span className="career-action-overview-open" aria-hidden="true">→</span>
                </button>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="career-action-overview-empty">
          {loading ? "Обновляю список…" : "Пока нет запланированных действий. Добавь задачу в карточке вакансии — она появится здесь."}
        </p>
      )}
      <small className="career-action-overview-note">
        Даты контакта показаны отдельно в сводке выше. Это личный план без автоматических напоминаний и сообщений.
      </small>
    </section>
  );
}
