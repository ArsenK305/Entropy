import type { CareerApplication, CareerApplicationStatus } from "./api";
import {
  careerFollowUpState,
  careerApplicationStatusMeta,
  formatCareerDate,
} from "./career-application-presentation";
import { isCareerApplicationClosed, needsFollowUp } from "./career-application-utils";

interface CareerApplicationDetailsFieldsProps {
  application: CareerApplication;
  statuses: CareerApplicationStatus[];
  today: string;
  statusSaving: boolean;
  contactEmailHref: string | null;
  contactUrl: string | null;
  calendarExportStatus: string | null;
  onStatusChange: (status: CareerApplicationStatus) => void;
  onDownloadFollowUpCalendar: () => void;
}

export function CareerApplicationDetailsFields({
  application,
  statuses,
  today,
  statusSaving,
  contactEmailHref,
  contactUrl,
  calendarExportStatus,
  onStatusChange,
  onDownloadFollowUpCalendar,
}: CareerApplicationDetailsFieldsProps) {
  return (
    <div className="career-detail-fields">
      <label>
        Этап
        <select
          disabled={statusSaving}
          value={application.status}
          onChange={(event) => onStatusChange(event.target.value as CareerApplicationStatus)}
        >
          {statuses.map((status) => (
            <option key={status} value={status}>{careerApplicationStatusMeta[status].label}</option>
          ))}
        </select>
      </label>
      {statusSaving && <p className="career-status-saving" role="status">Сохраняю этап…</p>}
      {application.interest_rating !== null && (
        <div><span>Интерес к вакансии</span><b>{application.interest_rating} из 5</b></div>
      )}
      {application.salary_range && (
        <div><span>Зарплата</span><b>{application.salary_range}</b></div>
      )}
      {application.follow_up_date && !isCareerApplicationClosed(application) && (
        <div className={needsFollowUp(application, today) ? "career-follow-up-detail due" : "career-follow-up-detail"}>
          <span>{application.status === "offer" ? "Срок ответа / следующий контакт" : "Следующий контакт"}</span>
          <b>{careerFollowUpState(application.follow_up_date, today)}</b>
          <button className="career-follow-up-calendar" type="button" onClick={onDownloadFollowUpCalendar}>
            Скачать дату для календаря (.ics)
          </button>
          {calendarExportStatus && <small className="career-calendar-status" role="status">{calendarExportStatus}</small>}
        </div>
      )}
      {(application.contact_name || contactEmailHref || contactUrl) && (
        <div className="career-contact-detail">
          <span>Контакт / рекрутер</span>
          {application.contact_name && <b>{application.contact_name}</b>}
          {contactEmailHref && <a href={contactEmailHref}>{application.contact_email}</a>}
          {contactUrl && (
            <a href={contactUrl} target="_blank" rel="noopener noreferrer">Открыть профиль ↗</a>
          )}
        </div>
      )}
      <div><span>Добавлена</span><b>{formatCareerDate(application.created_at)}</b></div>
      <div><span>Обновлена</span><b>{formatCareerDate(application.updated_at)}</b></div>
    </div>
  );
}
