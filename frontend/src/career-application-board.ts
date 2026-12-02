import type {
  CareerApplication,
  CareerApplicationsCursor,
  CareerApplicationsPage,
} from "./api";

export type CareerBoardMoreAction = "reveal" | "fetch" | "none";

export function careerBoardCursorError(
  hasMore: boolean,
  nextCursor: CareerApplicationsCursor | null,
  previousCursor: CareerApplicationsCursor | null = null,
): string | null {
  if (!hasMore) return null;
  if (!nextCursor) return "Сервер не вернул курсор для следующей страницы.";
  if (
    previousCursor &&
    nextCursor.created_at === previousCursor.created_at &&
    nextCursor.id === previousCursor.id
  ) {
    return "Сервер не продвинул курсор страницы. Повтори загрузку этапа.";
  }
  return null;
}

export function mergeCareerBoardPage(
  current: CareerApplication[],
  nextPage: CareerApplicationsPage,
): CareerApplication[] {
  const byId = new Map(current.map((application) => [application.id, application]));
  nextPage.applications.forEach((application) => byId.set(application.id, application));
  return [...byId.values()];
}

export function careerBoardMoreAction(
  visibleCount: number,
  loadedCount: number,
  hasMore: boolean,
): CareerBoardMoreAction {
  if (visibleCount < loadedCount) return "reveal";
  if (hasMore) return "fetch";
  return "none";
}

export function nextCareerBoardVisibleCount(
  visibleCount: number,
  loadedCount: number,
  pageSize: number,
): number {
  return Math.min(visibleCount + pageSize, loadedCount);
}
