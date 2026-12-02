import type { Task, TaskEvent, TaskStatus } from "./api";
import { taskMilestones } from "./task-workspace-utils";

export interface TaskResult {
  plan?: { summary?: string; steps?: string[] };
  developer_result?: string;
  psyche_review?: {
    status?: string;
    mode?: string;
    verdict?: string | null;
    summary?: string;
    findings?: Array<{ severity: string; issue: string; recommendation: string }>;
  };
}

const TASK_STATUS_LABELS: Record<TaskStatus, string> = {
  queued: "в очереди",
  planning: "планирует",
  running: "выполняется",
  delegated: "у Veltrics",
  completed: "завершено",
  failed: "ошибка",
  interrupted: "прервана",
};

export const statusLabel = (status: TaskStatus) => TASK_STATUS_LABELS[status];

export function readTaskResult(task: Task): TaskResult {
  try {
    const result: unknown = task.result ? JSON.parse(task.result) : {};
    return typeof result === "object" && result !== null ? result as TaskResult : {};
  } catch {
    return {};
  }
}

export function taskTitle(request: string) {
  const firstLine = request
    .split("\n")
    .map((line) => line.trim())
    .find(Boolean) || "Без названия";
  return firstLine.length > 88 ? `${firstLine.slice(0, 87).trimEnd()}…` : firstLine;
}

export function taskListStatusLabel(task: Task) {
  const review = readTaskResult(task).psyche_review;
  const status = task.review_status ?? review?.status;
  const verdict = task.review_verdict ?? review?.verdict;
  if (task.status === "completed" && verdict === "needs_revision") return "нужна доработка";
  if (task.status === "completed" && verdict === "blocked") return "есть блокер";
  if (task.status === "completed" && status === "unavailable") return "проверка недоступна";
  return statusLabel(task.status);
}

export function taskFeedTitle(status: TaskStatus, live: boolean) {
  if (status === "interrupted") return "Задача прервана при перезапуске backend";
  if (!live) return status === "failed" ? "Демо-handoff остановлен" : "Демо-handoff · синтетический ответ";
  if (status === "failed") return "Задача Veltrics остановлена";
  if (status === "completed") return "Ход задачи завершён";
  return "Entropy передал задачу Veltrics";
}

export function reviewLabel(review: NonNullable<TaskResult["psyche_review"]>) {
  if (review.mode === "local-demo" || review.verdict === "demo_review") return "Синтетическая демо-проверка";
  if (review.status === "unavailable") return "Проверка недоступна";
  if (review.verdict === "clear") return "Существенных замечаний нет";
  if (review.verdict === "needs_revision") return "Нужна доработка";
  if (review.verdict === "blocked") return "Есть блокирующее замечание";
  return "Проверка завершена";
}

export function reviewTone(review: NonNullable<TaskResult["psyche_review"]>) {
  if (review.verdict === "clear") return "positive";
  if (review.verdict === "needs_revision" || review.verdict === "blocked") return "attention";
  return "neutral";
}

export function findingSeverityLabel(severity: string) {
  if (severity === "critical") return "Критично";
  if (severity === "warning") return "Замечание";
  return "Информация";
}

export function runStages(detail: { task: Task; events: TaskEvent[] }) {
  const { planDone, executionDone, reviewDone } = taskMilestones(detail.events);
  const completed = detail.task.status === "completed";
  const done = [planDone, executionDone, reviewDone, completed];
  const activeIndex = completed ? 4 : done.findIndex((isDone) => !isDone);
  const labels = ["План", "Выполнение", "Проверка", "Итог"];
  return labels.map((label, index) => ({
    label,
    state: done[index]
      ? "complete"
      : ["failed", "interrupted"].includes(detail.task.status) && index === activeIndex
        ? "failed"
        : index === activeIndex ? "active" : "pending",
  }));
}

export const timeLabel = (value?: string) => value
  ? new Intl.DateTimeFormat("ru", { hour: "2-digit", minute: "2-digit" }).format(new Date(value))
  : "только что";

export const dateTimeLabel = (value?: string) => value
  ? new Intl.DateTimeFormat("ru", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value))
  : "дата неизвестна";
