import { useEffect, useState } from "react";
import RichText from "./RichText";
import type { Task, TaskEvent } from "./api";
import { copyTextToClipboard } from "./clipboard";
import { formatRussianCount } from "./text-formatting";
import {
  findingSeverityLabel,
  readTaskResult,
  reviewLabel,
  reviewTone,
  runStages,
  statusLabel,
  taskFeedTitle,
  timeLabel,
} from "./task-presentation";

export function TaskRun({
  detail,
  live,
  focusMode = false,
}: {
  detail: { task: Task; events: TaskEvent[] };
  live: boolean;
  focusMode?: boolean;
}) {
  const result = readTaskResult(detail.task);
  const stages = runStages(detail);
  const review = result.psyche_review;
  const reviewSummary = review?.summary?.trim() || "";
  const reviewPreview = focusMode
    ? (reviewSummary.split(/(?<=[.!?])\s+/)[0] || reviewSummary)
    : reviewSummary;
  const findings = review?.findings || [];
  const showInlineFindings = findings.length > 0 && !focusMode;
  const showFullReview = focusMode && (
    reviewPreview.length < reviewSummary.length || findings.length > 0
  );
  const developerResult = result.developer_result?.trim() || "";
  const [copyResultStatus, setCopyResultStatus] = useState("");
  useEffect(() => {
    setCopyResultStatus("");
  }, [detail.task.id, developerResult]);
  const copyFullResult = async () => {
    if (!developerResult) return;
    try {
      await copyTextToClipboard(developerResult);
      setCopyResultStatus("Полный ответ скопирован в буфер обмена.");
    } catch {
      setCopyResultStatus("Не удалось скопировать. Выдели ответ и нажми Ctrl+C.");
    }
  };
  const previewLimit = focusMode ? 420 : 1_000;
  const resultPreview = developerResult.length > previewLimit
    ? `${developerResult.slice(0, previewLimit).trimEnd()}…`
    : developerResult;
  const planFallback = detail.task.status === "interrupted"
    ? "Backend перезапустился до сохранения плана."
    : detail.task.status === "failed"
      ? "План не удалось сохранить."
      : "План появится после завершения этапа планирования.";
  const resultFallback = detail.task.status === "interrupted"
    ? "Задача не запускалась повторно. Проверь сохранённый ответ и события выше."
    : detail.task.status === "failed"
      ? "Задача завершилась с ошибкой до получения результата."
      : "Результат появится здесь после выполнения подзадачи.";
  return (
    <section className="task-feed run-card" aria-label="Полный ход задачи">
      <header className="run-card-header">
        <div>
          <div className="task-feed-title">
            {taskFeedTitle(detail.task.status, live)}
            <span className={`task-status ${detail.task.status}`}>
              {statusLabel(detail.task.status)}
            </span>
          </div>
          <div className="task-feed-request">{detail.task.request}</div>
        </div>
      </header>
      <ol className="run-progress" aria-label="Этапы выполнения">
        {stages.map((stage, index) => (
          <li
            className={`run-progress-step ${stage.state}`}
            key={stage.label}
            aria-current={stage.state === "active" ? "step" : undefined}
          >
            <span className="run-progress-marker">
              {stage.state === "complete" ? "✓" : stage.state === "failed" ? "!" : index + 1}
            </span>
            <span>{stage.label}</span>
          </li>
        ))}
      </ol>
      {review && (
        <section
          className={`run-review-callout ${reviewTone(review)}`}
          aria-label="Итог проверки Psyche"
        >
          <div className="run-review-callout-heading">
            <span>Psyche · проверка</span>
            <b>{reviewLabel(review)}</b>
          </div>
          {reviewPreview && <p>{reviewPreview}</p>}
          {showInlineFindings && (
            <ul>
              {findings.map((finding, index) => (
                <li
                  key={`${finding.severity}-${index}`}
                  className={`finding-${finding.severity}`}
                >
                  <div>
                    <b>{findingSeverityLabel(finding.severity)}</b>
                    <span>{finding.issue}</span>
                  </div>
                  <small>{finding.recommendation}</small>
                </li>
              ))}
            </ul>
          )}
          {showFullReview && (
            <details className="run-full-result run-full-review">
              <summary>Показать полный review Psyche</summary>
              {reviewPreview.length < reviewSummary.length && <p>{reviewSummary}</p>}
              {findings.length > 0 && (
                <ul>
                  {findings.map((finding, index) => (
                    <li
                      key={`${finding.severity}-${index}`}
                      className={`finding-${finding.severity}`}
                    >
                      <div>
                        <b>{findingSeverityLabel(finding.severity)}</b>
                        <span>{finding.issue}</span>
                      </div>
                      <small>{finding.recommendation}</small>
                    </li>
                  ))}
                </ul>
              )}
            </details>
          )}
        </section>
      )}
      <details
        className="run-card-section run-plan-disclosure"
        key={`plan-${String(focusMode)}`}
        open={!focusMode}
      >
        <summary>
          <h3>План Entropy</h3>
          {result.plan?.summary && <span>{result.plan.summary}</span>}
        </summary>
        {result.plan?.steps?.length ? (
          <ol>
            {result.plan.steps.map((step, index) => (
              <li key={`${index}-${step}`}>{step}</li>
            ))}
          </ol>
        ) : !result.plan?.summary ? (
          <p className="run-pending">{planFallback}</p>
        ) : (
          <RichText text={result.plan.summary} />
        )}
      </details>
      <section className="run-card-section run-result">
        <h3>Предложение Veltrics</h3>
        <p className="run-result-disclosure">
          Текстовое предложение · автоматические изменения проекта не применялись.
        </p>
        {resultPreview ? (
          <RichText text={resultPreview} />
        ) : (
          <p className="run-pending">{resultFallback}</p>
        )}
        {developerResult.length > previewLimit && (
          <details className="run-full-result">
            <summary>Показать полный ответ Veltrics</summary>
            <RichText text={developerResult} />
          </details>
        )}
        {developerResult && (
          <div className="run-result-actions">
            <button
              className="run-result-copy"
              type="button"
              onClick={() => void copyFullResult()}
            >
              Копировать полный ответ
            </button>
            {copyResultStatus && (
              <span className="run-result-copy-status" role="status" aria-live="polite">
                {copyResultStatus}
              </span>
            )}
          </div>
        )}
      </section>
      <details
        className="run-card-section run-events-disclosure"
        key={`events-${String(focusMode)}`}
        open={!focusMode}
      >
        <summary>
          <h3>Ход выполнения</h3>
          <span>{formatRussianCount(detail.events.length, "событие", "события", "событий")}</span>
        </summary>
        {detail.events.length ? (
          <ol className="run-event-list">
            {detail.events.map((event, index) => (
              <li key={`${event.created_at}-${index}`}>
                <span className="run-event-actor">{event.actor}</span>
                <span>{event.detail}</span>
                <time>{timeLabel(event.created_at)}</time>
              </li>
            ))}
          </ol>
        ) : (
          <p className="run-pending">События появятся по мере выполнения задачи.</p>
        )}
      </details>
    </section>
  );
}
