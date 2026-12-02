import { useEffect, useMemo, useRef, useState } from "react";
import type {
  CareerApplication,
  CareerApplicationStatus,
  CareerApplicationsCursor,
} from "./api";
import { api } from "./api";
import {
  careerApplicationStatusMeta,
  careerFollowUpState,
  formatCareerDate,
} from "./career-application-presentation";
import {
  filterAndSortCareerApplications,
  isCareerApplicationClosed,
  needsFollowUp,
  type CareerSortOrder,
} from "./career-application-utils";
import {
  careerBoardCursorError,
  careerBoardMoreAction,
  mergeCareerBoardPage,
  nextCareerBoardVisibleCount,
} from "./career-application-board";
import { formatRussianCount } from "./text-formatting";
import "./career-application-board.css";

const statuses = Object.keys(careerApplicationStatusMeta) as CareerApplicationStatus[];
const cardPageSize = 20;
const serverPageSize = 100;

type BoardColumnState = {
  applications: CareerApplication[];
  totalCount: number;
  nextCursor: CareerApplicationsCursor | null;
  hasMore: boolean;
  ready: boolean;
  firstLoading: boolean;
  loadingMore: boolean;
  error: string | null;
  loadMoreError: string | null;
  visibleCount: number;
};

function emptyColumnState(firstLoading: boolean): BoardColumnState {
  return {
    applications: [],
    totalCount: 0,
    nextCursor: null,
    hasMore: false,
    ready: false,
    firstLoading,
    loadingMore: false,
    error: null,
    loadMoreError: null,
    visibleCount: cardPageSize,
  };
}

function emptyColumns(firstLoading: boolean) {
  return Object.fromEntries(
    statuses.map((status) => [status, emptyColumnState(firstLoading)]),
  ) as Record<CareerApplicationStatus, BoardColumnState>;
}

export default function CareerApplicationBoard({
  search,
  sortOrder,
  today,
  reloadVersion,
  onOpen,
  onStatusChanged,
}: {
  search: string;
  sortOrder: CareerSortOrder;
  today: string;
  reloadVersion: number;
  onOpen: (application: CareerApplication, trigger: HTMLElement) => void;
  onStatusChanged: () => void;
}) {
  const [columns, setColumns] = useState(() => emptyColumns(true));
  const [movingApplicationIds, setMovingApplicationIds] = useState<Set<string>>(() => new Set());
  const [moveErrors, setMoveErrors] = useState<Record<string, string>>({});
  const [moveAnnouncement, setMoveAnnouncement] = useState("");
  const requestGeneration = useRef(0);
  const requestSequence = useRef(0);
  const pendingPageRequests = useRef(new Map<CareerApplicationStatus, number>());
  const pendingStatusUpdates = useRef(new Set<string>());

  const changeApplicationStatus = async (
    application: CareerApplication,
    status: CareerApplicationStatus,
  ) => {
    if (status === application.status || pendingStatusUpdates.current.has(application.id)) return;
    pendingStatusUpdates.current.add(application.id);
    setMovingApplicationIds((current) => new Set(current).add(application.id));
    setMoveErrors((current) => {
      const next = { ...current };
      delete next[application.id];
      return next;
    });
    setMoveAnnouncement("");

    try {
      await api.updateCareerApplication(application.id, { status });
      setMoveAnnouncement(
        `«${application.job_title}» перемещена на этап «${careerApplicationStatusMeta[status].label}».`,
      );
      onStatusChanged();
    } catch (error) {
      const message = error instanceof Error ? error.message : "Не удалось изменить этап.";
      setMoveErrors((current) => ({ ...current, [application.id]: message }));
    } finally {
      pendingStatusUpdates.current.delete(application.id);
      setMovingApplicationIds((current) => {
        const next = new Set(current);
        next.delete(application.id);
        return next;
      });
    }
  };

  const loadFirstPage = async (
    status: CareerApplicationStatus,
    generation: number,
    query: string,
  ) => {
    setColumns((current) => ({ ...current, [status]: emptyColumnState(true) }));
    try {
      const page = await api.careerApplications(null, { search: query, filter: status });
      if (generation !== requestGeneration.current) return;
      const cursorError = careerBoardCursorError(page.has_more, page.next_cursor);
      if (cursorError) throw new Error(cursorError);
      setColumns((current) => ({
        ...current,
        [status]: {
          ...emptyColumnState(false),
          applications: page.applications,
          totalCount: page.total_count,
          nextCursor: page.next_cursor,
          hasMore: page.has_more,
          ready: true,
        },
      }));
    } catch (error) {
      if (generation !== requestGeneration.current) return;
      setColumns((current) => ({
        ...current,
        [status]: {
          ...emptyColumnState(false),
          ready: true,
          error: error instanceof Error ? error.message : "Не удалось загрузить этот этап.",
        },
      }));
    }
  };

  useEffect(() => {
    const generation = ++requestGeneration.current;
    pendingPageRequests.current.clear();
    setColumns(emptyColumns(true));
    const query = search.trim();
    const timer = window.setTimeout(() => {
      statuses.forEach((status) => {
        void loadFirstPage(status, generation, query);
      });
    }, query ? 220 : 0);
    return () => {
      window.clearTimeout(timer);
      if (requestGeneration.current === generation) requestGeneration.current += 1;
      pendingPageRequests.current.clear();
    };
  }, [search, reloadVersion]);

  const loadNextPage = async (status: CareerApplicationStatus) => {
    const column = columns[status];
    if (!column.hasMore || !column.nextCursor || column.loadingMore || !column.ready) return;
    if (pendingPageRequests.current.has(status)) return;

    const generation = requestGeneration.current;
    const requestId = ++requestSequence.current;
    const cursor = column.nextCursor;
    pendingPageRequests.current.set(status, requestId);
    setColumns((current) => ({
      ...current,
      [status]: { ...current[status], loadingMore: true, loadMoreError: null },
    }));

    try {
      const page = await api.careerApplications(cursor, {
        search: search.trim(),
        filter: status,
      });
      if (generation !== requestGeneration.current) return;
      const cursorError = careerBoardCursorError(page.has_more, page.next_cursor, cursor);
      if (cursorError) throw new Error(cursorError);
      setColumns((current) => ({
        ...current,
        [status]: {
          ...current[status],
          applications: mergeCareerBoardPage(current[status].applications, page),
          totalCount: page.total_count,
          nextCursor: page.next_cursor,
          hasMore: page.has_more,
          loadingMore: false,
          loadMoreError: null,
        },
      }));
    } catch (error) {
      if (generation !== requestGeneration.current) return;
      setColumns((current) => ({
        ...current,
        [status]: {
          ...current[status],
          loadingMore: false,
          loadMoreError: error instanceof Error ? error.message : "Не удалось загрузить следующие вакансии.",
        },
      }));
    } finally {
      if (pendingPageRequests.current.get(status) === requestId) {
        pendingPageRequests.current.delete(status);
      }
    }
  };

  const sortedColumns = useMemo(
    () => Object.fromEntries(statuses.map((status) => [
      status,
      filterAndSortCareerApplications(columns[status].applications, "all", search, sortOrder, today),
    ])) as Record<CareerApplicationStatus, CareerApplication[]>,
    [columns, search, sortOrder, today],
  );
  const ready = statuses.every((status) => columns[status].ready);
  const failedCount = statuses.filter((status) => Boolean(columns[status].error)).length;
  const totalCount = statuses.reduce((total, status) => total + columns[status].totalCount, 0);
  const boardHelpMessage = !ready
    ? "Загружаю этапы вакансий…"
    : failedCount
      ? `Не удалось загрузить ${formatRussianCount(failedCount, "этап", "этапа", "этапов")}. ` +
        "Повтори загрузку в соответствующей колонке."
      : `Найдено ${formatRussianCount(totalCount, "вакансия", "вакансии", "вакансий")}. ` +
        "Сортировка применяется к загруженным карточкам. Нажми карточку, чтобы открыть детали.";

  return (
    <section className="career-board" aria-label="Вакансии по этапам поиска работы">
      <p className="career-board-help" role="status" aria-live="polite">
        {moveAnnouncement || boardHelpMessage}
      </p>
      <div className="career-board-columns">
        {statuses.map((status) => {
          const column = columns[status];
          const stageApplications = sortedColumns[status];
          const visibleApplications = stageApplications.slice(0, column.visibleCount);
          const moreAction = careerBoardMoreAction(
            column.visibleCount,
            stageApplications.length,
            column.hasMore,
          );
          const visibleMoreCount = Math.min(cardPageSize, stageApplications.length - column.visibleCount);
          const remainingServerCount = Math.max(column.totalCount - column.applications.length, 0);
          const titleId = `career-board-${status}-title`;

          return (
            <section
              className={`career-board-column stage-${status}`}
              key={status}
              aria-labelledby={titleId}
            >
              <header className="career-board-column-header">
                <h3 id={titleId}>{careerApplicationStatusMeta[status].label}</h3>
                <span aria-label={`${formatRussianCount(
                  column.totalCount,
                  "вакансия",
                  "вакансии",
                  "вакансий",
                )} на этом этапе`}>
                  {column.totalCount}
                </span>
              </header>
              {column.firstLoading ? (
                <p className="career-board-empty" role="status">Загружаю…</p>
              ) : column.error ? (
                <div className="career-board-column-error" role="alert">
                  <p>{column.error}</p>
                  <button
                    type="button"
                    onClick={() => void loadFirstPage(status, requestGeneration.current, search.trim())}
                  >
                    Повторить
                  </button>
                </div>
              ) : visibleApplications.length ? (
                <ul className="career-board-cards">
                  {visibleApplications.map((application) => (
                    <li key={application.id}>
                      <article className="career-board-card">
                        <button
                          className="career-board-card-open"
                          type="button"
                          aria-label={
                            `${application.job_title} в ${application.company}. ` +
                            `Этап: ${careerApplicationStatusMeta[application.status].label}.` +
                            `${application.interest_rating ? ` Интерес: ${application.interest_rating} из 5.` : ""} Открыть карточку`
                          }
                          onClick={(event) => onOpen(application, event.currentTarget)}
                        >
                          <span className="career-board-card-company">{application.company}</span>
                          <span className="career-board-card-title">{application.job_title}</span>
                          {application.interest_rating !== null && (
                            <span className="career-interest-rating" aria-label={`Интерес ${application.interest_rating} из 5`}>
                              Интерес {application.interest_rating}/5
                            </span>
                          )}
                          {application.location && (
                            <span className="career-board-card-location">{application.location}</span>
                          )}
                          {application.follow_up_date && !isCareerApplicationClosed(application) && (
                            <span
                              className={`career-board-card-follow-up ${
                                needsFollowUp(application, today) ? "due" : ""
                              }`}
                            >
                              {careerFollowUpState(application.follow_up_date, today)}
                            </span>
                          )}
                          <time dateTime={application.updated_at}>
                            Обновлена {formatCareerDate(application.updated_at)}
                          </time>
                        </button>
                        <label className="career-board-stage-control">
                          <span>Этап</span>
                          <select
                            aria-label={`Изменить этап вакансии «${application.job_title}» в компании «${application.company}»`}
                            value={application.status}
                            disabled={movingApplicationIds.has(application.id)}
                            aria-busy={movingApplicationIds.has(application.id)}
                            onChange={(event) => {
                              void changeApplicationStatus(
                                application,
                                event.currentTarget.value as CareerApplicationStatus,
                              );
                            }}
                          >
                            {statuses.map((option) => (
                              <option key={option} value={option}>
                                {careerApplicationStatusMeta[option].label}
                              </option>
                            ))}
                          </select>
                        </label>
                        {moveErrors[application.id] && (
                          <p className="career-board-move-error" role="alert">
                            Не удалось изменить этап: {moveErrors[application.id]}
                          </p>
                        )}
                      </article>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="career-board-empty">Пока пусто</p>
              )}
              {column.loadMoreError && (
                <div className="career-board-load-more-error" role="alert">
                  <span>{column.loadMoreError}</span>
                  <button
                    type="button"
                    disabled={column.loadingMore}
                    onClick={() => void loadNextPage(status)}
                  >
                    Повторить
                  </button>
                </div>
              )}
              {moreAction !== "none" && !column.error && !column.loadMoreError && (
                <button
                  className="career-board-more"
                  type="button"
                  disabled={column.loadingMore}
                  onClick={() => {
                    if (moreAction === "reveal") {
                      setColumns((current) => ({
                        ...current,
                        [status]: {
                          ...current[status],
                          visibleCount: nextCareerBoardVisibleCount(
                            current[status].visibleCount,
                            stageApplications.length,
                            cardPageSize,
                          ),
                        },
                      }));
                    } else {
                      void loadNextPage(status);
                    }
                  }}
                >
                  {column.loadingMore
                    ? "Загружаю вакансии…"
                    : moreAction === "reveal"
                      ? `Показать ещё ${visibleMoreCount}`
                      : `Загрузить ещё ${Math.min(serverPageSize, remainingServerCount)}`}
                </button>
              )}
            </section>
          );
        })}
      </div>
    </section>
  );
}
