import type { CareerApplicationSummary } from "./api";
import type { CareerFilter } from "./career-application-utils";
import {
  careerApplicationReachedStageMetrics,
  careerApplicationStageDistribution,
  careerApplicationStatusMeta,
  type SubmittedCareerStage,
} from "./career-application-presentation";

interface CareerApplicationStageDistributionProps {
  statusCounts: CareerApplicationSummary["status_counts"];
  reachedStages: CareerApplicationSummary["reached_stages"];
  activeFilter: CareerFilter;
  onSelectStatus: (status: SubmittedCareerStage) => void;
}

export function CareerApplicationStageDistribution({
  statusCounts,
  reachedStages,
  activeFilter,
  onSelectStatus,
}: CareerApplicationStageDistributionProps) {
  const distribution = careerApplicationStageDistribution(statusCounts);
  const history = reachedStages ? careerApplicationReachedStageMetrics(reachedStages) : null;

  return (
    <section className="career-stage-distribution" aria-labelledby="career-stage-distribution-title">
      <header>
        <div>
          <span className="career-tracker-eyebrow">ТЕКУЩИЙ СРЕЗ</span>
          <h2 id="career-stage-distribution-title">Что происходит после отклика</h2>
        </div>
        <span className="career-stage-distribution-total">Сейчас в воронке: {distribution.submittedCount}</span>
      </header>
      {distribution.submittedCount ? (
        <>
          <div
            className="career-stage-distribution-bar"
            role="img"
            aria-label={`Распределение ${distribution.submittedCount} отправленных откликов по текущим этапам и исходам`}
          >
            {distribution.stages.map((stage) => (
              <span
                key={stage.status}
                className={`career-stage-distribution-segment stage-${stage.status}`}
                style={{ width: `${stage.share}%` }}
              />
            ))}
          </div>
          <ul className="career-stage-distribution-legend">
            {distribution.stages.map((stage) => (
              <li key={stage.status}>
                <button
                  type="button"
                  aria-pressed={activeFilter === stage.status}
                  aria-label={`Показать вакансии на этапе «${careerApplicationStatusMeta[stage.status].label}»: ${stage.count}`}
                  onClick={() => onSelectStatus(stage.status)}
                >
                  <span className={`career-stage-distribution-dot stage-${stage.status}`} aria-hidden="true" />
                  <span>{careerApplicationStatusMeta[stage.status].label}</span>
                  <b>{stage.count}</b>
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="career-stage-distribution-empty">Отправь первый отклик и обновляй этапы — здесь появится распределение.</p>
      )}
      {history ? (
        <div className="career-stage-history" role="group" aria-label="Исторически достигнутые этапы карьерного поиска">
          <article>
            <span>Отправлено</span>
            <strong>{history.submittedCount}</strong>
            <small>записей в трекере</small>
          </article>
          <article>
            <span>Собеседование</span>
            <strong>{history.interviewCount}</strong>
            <small>{history.interviewRate === null ? "—" : `${history.interviewRate}% от отправленных`}</small>
          </article>
          <article>
            <span>Оффер</span>
            <strong>{history.offerCount}</strong>
            <small>{history.offerRate === null ? "—" : `${history.offerRate}% от отправленных`}</small>
          </article>
        </div>
      ) : (
        <p className="career-stage-history-note" role="status">Историческая сводка появится после обновления backend.</p>
      )}
      <p className="career-stage-distribution-note">
        В срез входят отправленные отклики со статусами «Отклик отправлен», «Собеседование», «Оффер», «Отказ», «Нет ответа» и «Снял отклик». Сохранённые, готовящиеся и архивные вакансии не входят. Это распределение текущих статусов, не историческая конверсия. Нажми на статус, чтобы отфильтровать список.
      </p>
      {history && (
        <p className="career-stage-history-note">
          Учитываются текущие статусы и сохранённая история переходов; этапы отмечаются вручную. Старые архивные записи без истории могут быть недосчитаны. Entropy не отправляет отклики.
        </p>
      )}
    </section>
  );
}
