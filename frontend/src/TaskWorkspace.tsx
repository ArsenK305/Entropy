import type { Conversation, Task, TaskEvent } from "./api";
import { countTaskFilters, filterTasks, taskNeedsAttention, taskPrimaryActionLabel, type TaskFilter } from "./task-workspace-utils";
import { formatRussianCount } from "./text-formatting";
import { TaskRun } from "./TaskRun";
import { dateTimeLabel, readTaskResult, statusLabel, taskListStatusLabel, taskTitle } from "./task-presentation";
export type { TaskFilter } from "./task-workspace-utils";
interface TaskCenterProps {
  tasks: Task[];
  conversations: Conversation[];
  formatConversationTitle: (conversation: Conversation) => string;
  selectedTask: Task | null;
  selectedEvents: TaskEvent[];
  selectedId: string | null;
  filter: TaskFilter;
  loadError: string | null;
  live: boolean;
  focusMode: boolean;
  onToggleFocus: () => void;
  onFilter: (filter: TaskFilter) => void;
  onSelect: (taskId: string | null) => void;
  onRefresh: () => void;
  onBack: () => void;
  onOpenConversation: (conversationId: string) => void;
  onContinue: (task: Task) => void;
}

export default function TaskCenter({
  tasks,
  conversations,
  formatConversationTitle,
  selectedTask,
  selectedEvents,
  selectedId,
  filter,
  loadError,
  live,
  focusMode,
  onToggleFocus,
  onFilter,
  onSelect,
  onRefresh,
  onBack,
  onOpenConversation,
  onContinue,
}: TaskCenterProps) {
  const visibleTasks = filterTasks(tasks, filter);
  const changeFilter = (nextFilter: TaskFilter) => {
    const nextTasks = filterTasks(tasks, nextFilter);
    onFilter(nextFilter);
    if (!nextTasks.some((task) => task.id === selectedId)) {
      onSelect(nextTasks[0]?.id || null);
    }
  };
  const counts = countTaskFilters(tasks);
  const conversation = selectedTask ? conversations.find((item) => item.id === selectedTask.conversation_id) : null;
  const planSummary = selectedTask ? readTaskResult(selectedTask).plan?.summary?.trim() : "";
  const selectedTaskTitle = selectedTask
    ? taskTitle(planSummary || selectedTask.request)
    : "";
  const primaryActionLabel = selectedTask ? taskPrimaryActionLabel(selectedTask.status) : null;
  const canContinue = Boolean(selectedTask && primaryActionLabel);
  const filters: Array<{ id: TaskFilter; label: string }> = [
    { id: "all", label: "Все" },
    { id: "active", label: "Активные" },
    { id: "completed", label: "Завершённые" },
    { id: "attention", label: "Требуют внимания" },
  ];
  const taskCountSummary = focusMode
    ? "Показана выбранная задача; список и навигация скрыты."
    : tasks.length
      ? [
        `Всего ${formatRussianCount(tasks.length, "задача", "задачи", "задач")}`,
        formatRussianCount(counts.active, "активная задача", "активные задачи", "активных задач"),
        formatRussianCount(counts.completed, "завершённая задача", "завершённые задачи", "завершённых задач"),
        formatRussianCount(counts.attention, "задача требует внимания", "задачи требуют внимания", "задач требуют внимания"),
      ].join(" · ")
      : "Здесь будет общий список технических задач и их результатов.";

  return (
    <section className="tasks-page" aria-label="Задачи Veltrics">
      <header className="tasks-page-header">
        <div>
          <span className="panel-kicker">РАБОЧЕЕ ПРОСТРАНСТВО / ЗАДАЧИ</span>
          <h1 tabIndex={-1}>Задачи Veltrics</h1>
          <p>{taskCountSummary}</p>
        </div>
        <div className="tasks-page-actions">
          <button
            className="tasks-focus-button"
            type="button"
            aria-pressed={focusMode}
            disabled={!selectedTask}
            onClick={onToggleFocus}
          >
            {focusMode ? "Показать список" : "Фокус на задаче"}
          </button>
          <button type="button" className="tasks-refresh-button" onClick={onRefresh}>
            Обновить список
          </button>
          <button type="button" className="tasks-back-button" onClick={onBack}>
            Вернуться
          </button>
        </div>
      </header>
      <div className="tasks-layout">
        <aside className="tasks-list-pane">
          <div className="tasks-filter-list" role="group" aria-label="Фильтр задач">
            {filters.map((item) => (
              <button
                key={item.id}
                type="button"
                aria-pressed={filter === item.id}
                aria-label={`${item.label}: ${counts[item.id]}`}
                className={filter === item.id ? "selected" : ""}
                onClick={() => changeFilter(item.id)}
              >
                <span>{item.label}</span>
                <b>{counts[item.id]}</b>
              </button>
            ))}
          </div>
          <div className="tasks-list" aria-label="Список задач">
            {visibleTasks.length ? visibleTasks.map((task) => {
              const sourceConversation = conversations.find(
                (item) => item.id === task.conversation_id,
              );
              const reviewNeedsAttention = task.status === "completed"
                && taskNeedsAttention(task);
              return (
                <button
                  key={task.id}
                  type="button"
                  className={`tasks-list-item ${task.id === selectedId ? "selected" : ""}`}
                  onClick={() => onSelect(task.id)}
                  aria-current={task.id === selectedId ? "true" : undefined}
                  aria-label={`${taskTitle(task.request)}; ${taskListStatusLabel(task)}${sourceConversation ? `; диалог: ${formatConversationTitle(sourceConversation)}` : ""}`}
                >
                  <span className="tasks-list-item-top">
                    <b>{taskTitle(task.request)}</b>
                    <span className={`task-card-status ${reviewNeedsAttention ? "review-attention" : task.status}`}>
                      {taskListStatusLabel(task)}
                    </span>
                  </span>
                  <span className="tasks-list-item-conversation">
                    {sourceConversation
                      ? formatConversationTitle(sourceConversation)
                      : "Исходный диалог не в недавней истории"}
                  </span>
                  <time>{dateTimeLabel(task.updated_at || task.created_at)}</time>
                </button>
              );
            }) : (
              <div className="tasks-empty-list">
                {tasks.length ? (
                  <>
                    <span>В этом фильтре пока нет задач.</span>
                    <button type="button" onClick={() => changeFilter("all")}>
                      Показать все задачи
                    </button>
                  </>
                ) : (
                  "Задач пока нет. Техническое поручение появится здесь после передачи Veltrics."
                )}
              </div>
            )}
          </div>
        </aside>
        <section className="tasks-detail-pane" aria-label="Выбранная задача">
          {loadError ? (
            <div className="tasks-detail-empty" role="alert">
              <b>Не удалось загрузить задачу</b>
              <span>{loadError}</span>
              <button type="button" onClick={onRefresh}>Повторить</button>
            </div>
          ) : selectedTask ? (
            <>
              <header className="tasks-selected-header">
                <div>
                  <span className={`detail-status ${selectedTask.status}`}>
                    {selectedTask.status === "completed"
                      ? "Ход завершён"
                      : statusLabel(selectedTask.status)}
                  </span>
                  <time>
                    Обновлена {dateTimeLabel(selectedTask.updated_at || selectedTask.created_at)}
                  </time>
                  <h2>{selectedTaskTitle}</h2>
                  <p>{selectedTask.request}</p>
                </div>
                <div className="tasks-selected-actions">
                  {conversation && (
                    <button
                      type="button"
                      onClick={() => onOpenConversation(selectedTask.conversation_id)}
                    >
                      Открыть диалог
                    </button>
                  )}
                  {canContinue && (
                    <button
                      type="button"
                      className="primary"
                      onClick={() => onContinue(selectedTask)}
                    >
                      {primaryActionLabel}
                    </button>
                  )}
                </div>
              </header>
              <TaskRun
                detail={{ task: selectedTask, events: selectedEvents }}
                live={live}
                focusMode={focusMode}
              />
            </>
          ) : selectedId ? (
            <div className="tasks-detail-empty">
              <b>Загружаю задачу…</b>
              <span>Загружаю сохранённый план, события и результат.</span>
            </div>
          ) : tasks.length ? (
            <div className="tasks-detail-empty">
              <b>Выбери задачу</b>
              <span>План, ход выполнения и результат появятся здесь.</span>
            </div>
          ) : (
            <div className="tasks-detail-empty">
              <b>Пока нет задач Veltrics</b>
              <span>
                Когда Entropy передаст техническое поручение, здесь появятся его план, состояние и итог.
              </span>
              <button type="button" onClick={onBack}>Вернуться в диалог</button>
            </div>
          )}
        </section>
      </div>
    </section>
  );
}

