import type { Turn } from "./api";

type TurnProgress = Pick<Turn, "status" | "job_status" | "queue_position">;

export function chatTurnProgressLabel(turn: TurnProgress | null | undefined): string {
  if (turn?.status === "delegating") return "Entropy передал задачу Veltrics…";
  if (turn?.job_status === "queued") {
    return Number.isInteger(turn.queue_position) && (turn.queue_position ?? 0) > 0
      ? `В очереди · позиция ${turn.queue_position}`
      : "В очереди";
  }
  if (turn?.job_status === "running") return "Entropy готовит ответ…";
  return "Entropy думает…";
}
