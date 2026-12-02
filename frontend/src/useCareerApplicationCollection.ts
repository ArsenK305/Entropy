import { useEffect, useRef, useState } from "react";
import {
  api,
  type CareerApplication,
  type CareerApplicationsFilters,
  type CareerApplicationsCursor,
  type CareerApplicationSummary,
} from "./api";
import { buildCareerApplicationsCsv } from "./career-application-csv";
import { collectAllCareerApplications } from "./career-application-pagination";
import { createCareerFollowUpCalendarCollection } from "./career-calendar";
import { careerApplicationStatusMeta } from "./career-application-presentation";
import {
  isCareerApplicationClosed,
  isCurrentCareerApplicationsRead,
  type CareerFilter,
} from "./career-application-utils";
import { formatLocalDate } from "./local-date";

type CareerApplicationCollectionOptions = {
  search: string;
  filter: CareerFilter;
  viewMode: "list" | "board";
  asOfDate: string;
};

function sortCareerApplications(applications: CareerApplication[]) {
  return [...applications].sort((left, right) =>
    right.updated_at.localeCompare(left.updated_at)
    || right.created_at.localeCompare(left.created_at)
    || right.id.localeCompare(left.id));
}

function downloadCareerApplicationsCsv(applications: CareerApplication[]) {
  const csv = buildCareerApplicationsCsv(
    applications,
    (status) => careerApplicationStatusMeta[status].label,
  );
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `entropy-job-tracker-${formatLocalDate()}.csv`;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
}

export function useCareerApplicationCollection({
  search,
  filter,
  viewMode,
  asOfDate,
}: CareerApplicationCollectionOptions) {
  const [applications, setApplications] = useState<CareerApplication[]>([]);
  const [summary, setSummary] = useState<CareerApplicationSummary | null>(null);
  const [summaryError, setSummaryError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [hasMoreApplications, setHasMoreApplications] = useState(false);
  const [nextApplicationsCursor, setNextApplicationsCursor] = useState<CareerApplicationsCursor | null>(null);
  const [loadingMoreApplications, setLoadingMoreApplications] = useState(false);
  const [loadingAllApplications, setLoadingAllApplications] = useState(false);
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null);
  const [exportingApplications, setExportingApplications] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [exportingCalendar, setExportingCalendar] = useState(false);
  const [calendarCollectionError, setCalendarCollectionError] = useState<string | null>(null);
  const [calendarCollectionStatus, setCalendarCollectionStatus] = useState("");
  const [boardReloadVersion, setBoardReloadVersion] = useState(0);
  const [applicationMatchCount, setApplicationMatchCount] = useState(0);
  const applicationsPageRequest = useRef<number | null>(null);
  const applicationsPageRequestSequence = useRef(0);
  const applicationsReadRequest = useRef(0);
  const applicationsDataRevision = useRef(0);
  const summaryRequest = useRef(0);

  const currentApplicationFilters = (): CareerApplicationsFilters => ({
    search: search.trim(),
    filter,
    ...(filter === "follow_up" || filter === "follow_up_week" ? { as_of_date: asOfDate } : {}),
  });

  const refreshSummary = async () => {
    const requestId = ++summaryRequest.current;
    try {
      const result = await api.careerApplicationSummary(asOfDate);
      if (requestId !== summaryRequest.current) return;
      setSummary(result);
      setSummaryError(null);
    } catch (error) {
      if (requestId !== summaryRequest.current) return;
      setSummaryError(error instanceof Error ? error.message : "Не удалось обновить сводку.");
    }
  };

  const refresh = async () => {
    const requestId = ++applicationsReadRequest.current;
    const dataRevision = applicationsDataRevision.current;
    setLoading(true);
    try {
      const result = await api.careerApplications(null, currentApplicationFilters());
      if (!isCurrentCareerApplicationsRead(requestId, applicationsReadRequest.current, dataRevision, applicationsDataRevision.current)) return;
      setApplications(result.applications);
      setApplicationMatchCount(result.total_count);
      setHasMoreApplications(result.has_more);
      setNextApplicationsCursor(result.next_cursor);
      setLoadMoreError(null);
      setLoadError(null);
      void refreshSummary();
    } catch (error) {
      if (isCurrentCareerApplicationsRead(requestId, applicationsReadRequest.current, dataRevision, applicationsDataRevision.current)) {
        setLoadError(error instanceof Error ? error.message : "Не удалось загрузить отклики.");
      }
    } finally {
      if (requestId === applicationsReadRequest.current) setLoading(false);
    }
  };

  const invalidateFilterRead = () => {
    applicationsReadRequest.current += 1;
    setLoading(true);
    setLoadError(null);
  };

  const invalidateApplicationReads = () => {
    applicationsDataRevision.current += 1;
    applicationsReadRequest.current += 1;
    setLoading(false);
    setLoadError(null);
    if (viewMode === "board") setBoardReloadVersion((current) => current + 1);
  };

  const refreshAfterMutation = () => {
    invalidateApplicationReads();
    if (viewMode === "board") {
      void refreshSummary();
      return;
    }
    void refresh();
  };

  const loadMoreApplications = async () => {
    if (!hasMoreApplications || !nextApplicationsCursor || applicationsPageRequest.current) return;
    const pageRequestId = ++applicationsPageRequestSequence.current;
    applicationsPageRequest.current = pageRequestId;
    const requestId = ++applicationsReadRequest.current;
    const dataRevision = applicationsDataRevision.current;
    setLoadingMoreApplications(true);
    setLoadMoreError(null);
    try {
      const result = await api.careerApplications(nextApplicationsCursor, currentApplicationFilters());
      if (!isCurrentCareerApplicationsRead(requestId, applicationsReadRequest.current, dataRevision, applicationsDataRevision.current)) return;
      setApplications((current) => {
        const byId = new Map(current.map((application) => [application.id, application]));
        result.applications.forEach((application) => byId.set(application.id, application));
        return sortCareerApplications([...byId.values()]);
      });
      setHasMoreApplications(result.has_more);
      setNextApplicationsCursor(result.next_cursor);
      setApplicationMatchCount(result.total_count);
    } catch (error) {
      if (isCurrentCareerApplicationsRead(requestId, applicationsReadRequest.current, dataRevision, applicationsDataRevision.current)) {
        setLoadMoreError(error instanceof Error ? error.message : "Не удалось загрузить следующие вакансии.");
      }
    } finally {
      if (applicationsPageRequest.current === pageRequestId) {
        applicationsPageRequest.current = null;
        if (isCurrentCareerApplicationsRead(requestId, applicationsReadRequest.current, dataRevision, applicationsDataRevision.current)) {
          setLoading(false);
        }
        setLoadingMoreApplications(false);
      }
    }
  };

  const fetchAllApplications = async (
    expectedDataRevision = applicationsDataRevision.current,
    filters = currentApplicationFilters(),
  ) => {
    const firstPage = await api.careerApplications(null, filters);
    if (expectedDataRevision !== applicationsDataRevision.current) {
      throw new Error("Список откликов изменился во время загрузки. Повтори действие.");
    }
    const allApplications = await collectAllCareerApplications(firstPage, async (cursor) => {
      const page = await api.careerApplications(cursor, filters);
      if (expectedDataRevision !== applicationsDataRevision.current) {
        throw new Error("Список откликов изменился во время загрузки. Повтори действие.");
      }
      return page;
    });
    return sortCareerApplications(allApplications);
  };

  const loadAllForImportComparison = async () => {
    const expectedDataRevision = applicationsDataRevision.current;
    const allApplications = await fetchAllApplications(expectedDataRevision, { search: "", filter: "all" });
    if (expectedDataRevision !== applicationsDataRevision.current) {
      throw new Error("Трекер изменился во время проверки. Выбери CSV ещё раз.");
    }
    return allApplications;
  };

  const loadAllApplications = async () => {
    if (!hasMoreApplications || applicationsPageRequest.current) return;
    const pageRequestId = ++applicationsPageRequestSequence.current;
    applicationsPageRequest.current = pageRequestId;
    const filterRequestId = applicationsReadRequest.current;
    const dataRevision = applicationsDataRevision.current;
    setLoadingAllApplications(true);
    setLoadMoreError(null);
    try {
      const allApplications = await fetchAllApplications(dataRevision, currentApplicationFilters());
      if (!isCurrentCareerApplicationsRead(
        filterRequestId,
        applicationsReadRequest.current,
        dataRevision,
        applicationsDataRevision.current,
      )) return;
      setApplications(allApplications);
      setApplicationMatchCount(allApplications.length);
      setHasMoreApplications(false);
      setNextApplicationsCursor(null);
    } catch (error) {
      if (dataRevision === applicationsDataRevision.current) {
        setLoadMoreError(error instanceof Error ? error.message : "Не удалось загрузить все вакансии.");
      }
    } finally {
      if (applicationsPageRequest.current === pageRequestId) {
        applicationsPageRequest.current = null;
        setLoadingAllApplications(false);
      }
    }
  };

  const exportAllApplications = async () => {
    if (!(summary?.total_count ?? applications.length) || applicationsPageRequest.current) return;
    const pageRequestId = ++applicationsPageRequestSequence.current;
    applicationsPageRequest.current = pageRequestId;
    const dataRevision = applicationsDataRevision.current;
    setExportingApplications(true);
    setExportError(null);
    try {
      const allApplications = await fetchAllApplications(dataRevision, { search: "", filter: "all" });
      if (dataRevision !== applicationsDataRevision.current) return;
      downloadCareerApplicationsCsv(allApplications);
    } catch (error) {
      if (dataRevision === applicationsDataRevision.current) {
        setExportError(error instanceof Error ? error.message : "Не удалось собрать полный экспорт.");
      }
    } finally {
      if (applicationsPageRequest.current === pageRequestId) {
        applicationsPageRequest.current = null;
        setExportingApplications(false);
      }
    }
  };

  const exportAllFollowUpsToCalendar = async () => {
    if (!(summary?.total_count ?? applications.length) || applicationsPageRequest.current) return;
    const pageRequestId = ++applicationsPageRequestSequence.current;
    applicationsPageRequest.current = pageRequestId;
    const dataRevision = applicationsDataRevision.current;
    setExportingCalendar(true);
    setCalendarCollectionError(null);
    setCalendarCollectionStatus("");
    try {
      const allApplications = await fetchAllApplications(dataRevision, { search: "", filter: "all" });
      if (dataRevision !== applicationsDataRevision.current) return;
      const scheduled = allApplications
        .filter((application) => application.follow_up_date && !isCareerApplicationClosed(application))
        .sort((left, right) =>
          (left.follow_up_date || "9999-12-31").localeCompare(right.follow_up_date || "9999-12-31")
          || left.company.localeCompare(right.company, "ru", { sensitivity: "base" })
          || left.job_title.localeCompare(right.job_title, "ru", { sensitivity: "base" }),
        );
      if (!scheduled.length) {
        setCalendarCollectionStatus("У открытых вакансий нет дат следующего контакта — файл не создан.");
        return;
      }
      const calendar = createCareerFollowUpCalendarCollection(scheduled.map((application) => ({
        id: application.id,
        company: application.company,
        job_title: application.job_title,
        follow_up_date: application.follow_up_date || "",
      })), new Date());
      const file = new Blob([calendar], { type: "text/calendar;charset=utf-8" });
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = `entropy-follow-ups-${formatLocalDate()}.ics`;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
      setCalendarCollectionStatus(`Скачан календарь с датами контакта: ${scheduled.length}. Entropy не подключается к календарю и не отправляет напоминания.`);
    } catch (error) {
      if (dataRevision === applicationsDataRevision.current) {
        setCalendarCollectionError(error instanceof Error ? error.message : "Не удалось собрать даты контакта в календарь.");
      }
    } finally {
      if (applicationsPageRequest.current === pageRequestId) {
        applicationsPageRequest.current = null;
        setExportingCalendar(false);
      }
    }
  };

  useEffect(() => {
    if (viewMode === "board") {
      setBoardReloadVersion((current) => current + 1);
      void refreshSummary();
      return;
    }
    const timer = window.setTimeout(() => void refresh(), search ? 220 : 0);
    return () => window.clearTimeout(timer);
  }, [search, filter, viewMode, asOfDate]);

  return {
    applications,
    summary,
    summaryError,
    loading,
    loadError,
    hasMoreApplications,
    loadingMoreApplications,
    loadingAllApplications,
    loadMoreError,
    exportingApplications,
    exportError,
    exportingCalendar,
    calendarCollectionError,
    calendarCollectionStatus,
    boardReloadVersion,
    applicationMatchCount,
    refresh,
    refreshSummary,
    invalidateFilterRead,
    invalidateApplicationReads,
    refreshAfterMutation,
    loadMoreApplications,
    loadAllApplications,
    loadAllForImportComparison,
    exportAllApplications,
    exportAllFollowUpsToCalendar,
  };
}
