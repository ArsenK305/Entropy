import { useEffect, useState } from "react";
import { api, type CareerActionItemsOverview } from "./api";
import {
  careerActionItemDueLabel,
  isCareerActionItemDueToday,
  isCareerActionItemOverdue,
} from "./career-action-items";
import { useLocalDate } from "./useLocalDate";
import "./career-next-action-widget.css";

interface CareerNextActionWidgetProps {
  onOpenTracker: () => void;
}

function requestErrorMessage(error: unknown) {
  return error instanceof Error && error.message.trim()
    ? error.message
    : "Не удалось загрузить карьерный план.";
}

export function CareerNextActionWidget({ onOpenTracker }: CareerNextActionWidgetProps) {
  const [overview, setOverview] = useState<CareerActionItemsOverview | null>(null);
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
        if (active) setError(requestErrorMessage(requestError));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [retryKey, today]);

  const next = overview?.items[0];

  return (
    <section className="career-next-action" aria-labelledby="career-next-action-title">
      <header>
        <div>
          <span>ПОИСК РАБОТЫ</span>
          <h3 id="career-next-action-title">Следующий шаг</h3>
        </div>
        <span className="career-next-action-count" aria-label="Просроченные или запланированные на сегодня действия">
          {overview ? overview.due_count : "—"}
        </span>
      </header>

      {error && (
        <div className="career-next-action-state" role="status">
          <span>
            {overview
              ? "Не удалось обновить план. Показаны последние загруженные данные."
              : error}
          </span>
          <button type="button" onClick={() => setRetryKey((value) => value + 1)} disabled={loading}>
            Повторить
          </button>
        </div>
      )}

      {!error && loading && !overview ? (
        <p className="career-next-action-state" role="status" aria-busy="true">
          Загружаю план действий…
        </p>
      ) : next ? (
        <>
          <button
            className="career-next-action-item"
            type="button"
            onClick={onOpenTracker}
            aria-label={`Открыть карьерный план. Следующий шаг: ${next.item.title} по вакансии ${next.application.job_title} в ${next.application.company}`}
          >
            <b>{next.item.title}</b>
            <small>{next.application.job_title} · {next.application.company}</small>
            <time
              dateTime={next.item.due_date}
              className={isCareerActionItemOverdue(next.item, today)
                ? "is-overdue"
                : isCareerActionItemDueToday(next.item, today) ? "is-due-today" : undefined}
            >
              {careerActionItemDueLabel(next.item, today)}
            </time>
            <span aria-hidden="true">→</span>
          </button>
          <p className="career-next-action-summary">
            Сегодня или просрочено: {overview?.due_count ?? 0} · На ближайшие 7 дней: {overview?.upcoming_count ?? 0}
          </p>
        </>
      ) : !error ? (
        <p className="career-next-action-state">
          {loading ? "Обновляю план…" : "План пока пуст. Добавь следующий шаг в карточке вакансии."}
        </p>
      ) : null}

      <button className="career-next-action-link" type="button" onClick={onOpenTracker}>
        Открыть трекер вакансий <span aria-hidden="true">↗</span>
      </button>
    </section>
  );
}
