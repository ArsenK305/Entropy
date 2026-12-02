import type { Task } from "./api";
import { observabilityActivityLabel } from "./observability-utils";
import { statusLabel } from "./task-presentation";
import { formatConversationTime } from "./conversation-utils";
import type { WorkspaceActivityItem } from "./workspace-activity";
import { CareerNextActionWidget } from "./CareerNextActionWidget";
export type { WorkspaceActivityItem } from "./workspace-activity";

interface WorkspaceActivityPanelProps {
  loadError: string | null;
  hasSnapshot: boolean;
  busy: boolean;
  live: boolean;
  careerWorkspace: boolean;
  showCareerNextAction: boolean;
  events: WorkspaceActivityItem[];
  systemEventCount: number;
  eventLoadState: "loading" | "ready" | "error";
  tasks: Task[];
  onRetryEvents: () => void;
  onOpenEvent: (event: WorkspaceActivityItem) => void;
  onOpenComposer: () => void;
  onRefresh: () => void;
  onOpenTask: (taskId: string) => void;
  onOpenCareerTracker: () => void;
  onOpenLocalAgent: () => void;
}

export function WorkspaceActivityPanel({
  loadError,
  hasSnapshot,
  busy,
  live,
  careerWorkspace,
  showCareerNextAction,
  events,
  systemEventCount,
  eventLoadState,
  tasks,
  onRetryEvents,
  onOpenEvent,
  onOpenComposer,
  onRefresh,
  onOpenTask,
  onOpenCareerTracker,
  onOpenLocalAgent,
}: WorkspaceActivityPanelProps) {
  return (
    <aside className="activity-panel">
      <div className="panel-heading">
        <div>
          <span className="panel-kicker">ENTROPY WORKSPACE</span>
          <h2>Ход работы</h2>
        </div>
      </div>
      <div className={`panel-status ${loadError ? "stale" : ""}`}>
        <span className="status-orb" />
        <span>
          {loadError
            ? hasSnapshot ? "Показан прошлый статус" : "Статус backend не подтверждён"
            : busy ? "Выполняется задача" : "Система готова"}
        </span>
        <span className="status-time">{loadError ? "API · ERROR" : live ? "API · LIVE" : "ЛОКАЛЬНО"}</span>
      </div>

      {showCareerNextAction && (
        <CareerNextActionWidget onOpenTracker={onOpenCareerTracker} />
      )}

      <div className="panel-section">
        <div className="section-heading">
          ЕДИНАЯ ЛЕНТА <span>{String(events.length).padStart(2, "0")}</span>
        </div>
        {eventLoadState === "loading" && systemEventCount > 0 && (
          <div className="activity-feed-updating" role="status" aria-busy="true">
            Обновляю события; последняя выборка остаётся на экране.
          </div>
        )}
        {eventLoadState === "error" && (
          <div className="activity-feed-warning" role="status">
            <span>
              {systemEventCount
                ? "Обновление не удалось. Последняя успешно загруженная выборка сохранена."
                : "Не удалось загрузить события Argus."}
            </span>
            <button type="button" onClick={onRetryEvents}>Повторить</button>
          </div>
        )}
        <div className="activity-list">
          {events.length ? events.map((event) => (
            <button
              className="activity-item"
              type="button"
              key={event.key}
              aria-label={observabilityActivityLabel(
                event.actor,
                event.detail,
                event.taskId ? "Открыть задачу" : "Открыть события Argus",
              )}
              onClick={() => onOpenEvent(event)}
            >
              <span className="activity-icon">
                {event.actor === "Veltrics" ? "V" : event.actor === "Entropy" ? "E" : event.actor === "Psyche" ? "Ψ" : "↗"}
              </span>
              <span className="activity-copy">
                <b>{event.actor}</b>{event.detail}
                <time>{formatConversationTime(event.created_at)}</time>
              </span>
              <span className="activity-open" aria-hidden="true">↗</span>
            </button>
          )) : eventLoadState === "loading" ? (
            <div className="empty-activity" role="status" aria-busy="true">
              <span className="empty-glyph">⌁</span><b>Загружаю ленту…</b>
            </div>
          ) : eventLoadState === "error" ? (
            <div className="empty-activity" role="status">
              <span className="empty-glyph">!</span><b>Проверить ленту не удалось</b>
              <span>Повтори загрузку выше.</span>
            </div>
          ) : (
            <div className="empty-activity">
              <span className="empty-glyph">⌁</span><b>Пока тихо</b>
              <span>События задач и подключённых<br />workflow появятся здесь.</span>
              <button type="button" onClick={onOpenComposer}>
                {careerWorkspace ? "Начать разбор вакансии →" : "Дать задачу →"}
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="panel-section task-section">
        <div className="section-heading">
          ПОСЛЕДНИЕ ЗАДАЧИ
          <button type="button" className="text-button" onClick={onRefresh}>ОБНОВИТЬ</button>
        </div>
        <div className="task-list">
          {tasks.length ? tasks.map((task) => (
            <button
              type="button"
              className="task-card"
              data-task-id={task.id}
              key={task.id}
              onClick={() => onOpenTask(task.id)}
            >
              <span className="task-card-top">
                <span className="task-card-title">{task.request}</span>
                <span className={`task-card-status ${task.status}`}>{statusLabel(task.status)}</span>
              </span>
              <span className="task-card-time">{formatConversationTime(task.created_at)}</span>
            </button>
          )) : <div className="empty-tasks">Задачи появятся здесь</div>}
        </div>
      </div>

      <div className="panel-bottom">
        <div className="approval-card">
          <div className="approval-icon">✓</div>
          <div>
            <b>Ты управляешь действиями</b>
            <span>Веб-агенты не меняют файлы. Локальный агент показывает изменения и ждёт твоего подтверждения перед записью.</span>
            <button className="agent-detail-action" type="button" onClick={onOpenLocalAgent}>Как запустить локального агента →</button>
          </div>
        </div>
        <div className="version-line"><span>ENTROPY PROTOTYPE</span><span>v0.1.0</span></div>
      </div>
    </aside>
  );
}
