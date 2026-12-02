import type { CareerApplicationStatus } from "./api";
import { careerApplicationStatusMeta } from "./career-application-presentation";
import {
  effectiveCareerSort,
  toggleCareerFilter,
  type CareerFilter,
  type CareerSortOrder,
} from "./career-application-utils";

type CareerApplicationToolbarProps = {
  filter: CareerFilter;
  search: string;
  sortOrder: CareerSortOrder;
  viewMode: "list" | "board";
  filteredCount: number;
  applicationMatchCount: number;
  followUpCount: number;
  upcomingFollowUpCount: number;
  forcedFollowUpSort: boolean;
  sortHint: string | null;
  onSearchChange: (search: string) => void;
  onSortOrderChange: (sortOrder: CareerSortOrder) => void;
  onFilterChange: (filter: CareerFilter) => void;
  onViewModeChange: (viewMode: "list" | "board") => void;
};

const statuses = Object.keys(careerApplicationStatusMeta) as CareerApplicationStatus[];

export function CareerApplicationToolbar({
  filter,
  search,
  sortOrder,
  viewMode,
  filteredCount,
  applicationMatchCount,
  followUpCount,
  upcomingFollowUpCount,
  forcedFollowUpSort,
  sortHint,
  onSearchChange,
  onSortOrderChange,
  onFilterChange,
  onViewModeChange,
}: CareerApplicationToolbarProps) {
  const selectFilter = (status: CareerFilter) => onFilterChange(status);
  const toggleFilter = (status: CareerFilter) => onFilterChange(toggleCareerFilter(filter, status));

  return (
    <div className="career-list-toolbar">
      <div className="career-list-heading">
        <h2>Мои вакансии</h2>
        <span>{viewMode === "board"
          ? "Доска по этапам"
          : `${filteredCount} показано${filteredCount !== applicationMatchCount ? ` из ${applicationMatchCount} найденных` : ""}`}</span>
      </div>
      <div className="career-toolbar-controls">
        <label className="career-search">
          <span aria-hidden="true">⌕</span>
          <input
            value={search}
            onChange={(event) => onSearchChange(event.target.value)}
            placeholder="Компания, должность, текст вакансии, контакт или заметки"
            aria-label="Поиск вакансии"
          />
          {search && (
            <button type="button" onClick={() => onSearchChange("")} aria-label="Очистить поиск">
              ×
            </button>
          )}
        </label>
        <label className="career-sort">
          <span>Сортировка</span>
          <select
            aria-label="Сортировка вакансий"
            value={effectiveCareerSort(filter, sortOrder)}
            disabled={forcedFollowUpSort}
            aria-describedby={sortHint ? "career-sort-hint" : undefined}
            title={sortHint || undefined}
            onChange={(event) => onSortOrderChange(event.target.value as CareerSortOrder)}
          >
            <option value="updated">Недавно обновлены</option>
            <option value="follow_up">По дате связи</option>
            <option value="company">Компания А–Я</option>
            <option value="interest">Сначала интересные</option>
          </select>
          {sortHint && <small className="career-sort-hint" id="career-sort-hint">{sortHint}</small>}
        </label>
      </div>
      <div className="career-view-toggle" role="group" aria-label="Вид списка вакансий">
        <button
          type="button"
          aria-pressed={viewMode === "list"}
          onClick={() => onViewModeChange("list")}
        >
          Список
        </button>
        <button
          type="button"
          aria-pressed={viewMode === "board"}
          onClick={() => {
            if (filter !== "all") selectFilter("all");
            onViewModeChange("board");
          }}
        >
          Доска по этапам
        </button>
      </div>
      <div className="career-filter-row" role="group" aria-label="Фильтр вакансий">
        <button
          className={filter === "all" ? "active" : ""}
          type="button"
          aria-pressed={filter === "all"}
          onClick={() => selectFilter("all")}
        >
          Все
        </button>
        <button
          className={filter === "follow_up" ? "active" : ""}
          type="button"
          aria-pressed={filter === "follow_up"}
          onClick={() => toggleFilter("follow_up")}
        >
          Связаться · {followUpCount}
        </button>
        <button
          className={filter === "follow_up_week" ? "active" : ""}
          type="button"
          aria-pressed={filter === "follow_up_week"}
          onClick={() => toggleFilter("follow_up_week")}
        >
          На неделе · {upcomingFollowUpCount}
        </button>
        {statuses.map((status) => (
          <button
            key={status}
            className={filter === status ? "active" : ""}
            type="button"
            aria-pressed={filter === status}
            aria-label={`Показать вакансии на этапе «${careerApplicationStatusMeta[status].label}»`}
            onClick={() => toggleFilter(status)}
          >
            {careerApplicationStatusMeta[status].short}
          </button>
        ))}
      </div>
    </div>
  );
}
