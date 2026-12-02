import type {
  CareerApplication,
  CareerApplicationsCursor,
  CareerApplicationsPage,
} from "./api";

type FetchCareerApplicationsPage = (
  cursor: CareerApplicationsCursor,
) => Promise<CareerApplicationsPage>;

function cursorKey(cursor: CareerApplicationsCursor) {
  return JSON.stringify([cursor.created_at, cursor.id]);
}

export async function collectAllCareerApplications(
  firstPage: CareerApplicationsPage,
  fetchPage: FetchCareerApplicationsPage,
): Promise<CareerApplication[]> {
  const applicationsById = new Map(
    firstPage.applications.map((application) => [application.id, application]),
  );
  const requestedCursors = new Set<string>();
  let cursor = firstPage.next_cursor;
  let hasMore = firstPage.has_more;

  while (hasMore) {
    if (!cursor) {
      throw new Error("Сервер не вернул курсор для следующей страницы.");
    }

    const currentCursorKey = cursorKey(cursor);
    if (requestedCursors.has(currentCursorKey)) {
      throw new Error("Сервер повторил курсор страницы. Обнови приложение и повтори действие.");
    }
    requestedCursors.add(currentCursorKey);

    const page = await fetchPage(cursor);
    page.applications.forEach((application) => {
      applicationsById.set(application.id, application);
    });

    if (page.has_more && page.next_cursor && cursorKey(page.next_cursor) === currentCursorKey) {
      throw new Error("Сервер не продвинул курсор страницы. Обнови приложение и повтори действие.");
    }

    cursor = page.next_cursor;
    hasMore = page.has_more;
  }

  return [...applicationsById.values()];
}
