import type {
  Dispatch,
  FormEvent,
  RefObject,
  SetStateAction,
} from "react";
import type {
  CareerApplication,
  CareerApplicationInput,
  CareerApplicationStatus,
  Conversation,
} from "./api";
import { careerApplicationStatusMeta, formatCareerDate } from "./career-application-presentation";
import {
  CAREER_APPLICATION_DESCRIPTION_LIMIT,
  type CareerApplicationDraftField,
} from "./career-application-workflow";

const careerDraftFieldLabels: Record<CareerApplicationDraftField, string> = {
  company: "компания",
  job_title: "должность",
  source_url: "ссылка",
  location: "локация",
  salary_range: "зарплата",
};

export type CareerApplicationFormValues = Omit<
  CareerApplicationInput,
  "company" | "job_title"
> & {
  company: string;
  job_title: string;
  conversation_id: string;
};

type CareerApplicationFormContentProps = {
  editing: CareerApplication | null;
  values: CareerApplicationFormValues;
  sourceMessagePrefilled: boolean;
  sourceMessageTruncated: boolean;
  sourceMessageExtractedFields: CareerApplicationDraftField[];
  conversations: Conversation[];
  saving: boolean;
  saveError: string | null;
  discardConfirmationOpen: boolean;
  discardStayButton: RefObject<HTMLButtonElement | null>;
  onValuesChange: Dispatch<SetStateAction<CareerApplicationFormValues>>;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onClose: () => void;
  onContinueEditing: () => void;
  onDiscardAndClose: () => void;
};

export function CareerApplicationFormContent({
  editing,
  values,
  sourceMessagePrefilled,
  sourceMessageTruncated,
  sourceMessageExtractedFields,
  conversations,
  saving,
  saveError,
  discardConfirmationOpen,
  discardStayButton,
  onValuesChange,
  onSubmit,
  onClose,
  onContinueEditing,
  onDiscardAndClose,
}: CareerApplicationFormContentProps) {
  return (
    <form onSubmit={onSubmit}>
      <header className="career-dialog-header">
        <div>
          <span className="career-tracker-eyebrow">МОЙ ТРЕКЕР</span>
          <h2 id="career-form-title">{editing ? "Изменить вакансию" : "Новая вакансия"}</h2>
        </div>
        <button
          className="career-dialog-close"
          type="button"
          onClick={onClose}
          disabled={saving}
          aria-label="Закрыть окно"
        >
          ×
        </button>
      </header>
      {!editing && values.conversation_id && (
        <p className="career-linked-draft-note" role="status">
          {sourceMessagePrefilled
            ? "Первое сообщение разбора подставлено в поле описания. Проверь текст: удали инструкции для Entropy и оставь описание вакансии. Запись появится после нажатия «Сохранить вакансию»."
            : "Текущий разбор уже выбран. Заполни компанию и должность; запись появится после нажатия «Сохранить вакансию»."}
          {sourceMessageTruncated && ` Скопированы первые ${CAREER_APPLICATION_DESCRIPTION_LIMIT.toLocaleString("ru")} знаков — проверь конец описания.`}
          {sourceMessageExtractedFields.length > 0 && (
            <span> По явным подписям предварительно заполнены поля: {sourceMessageExtractedFields.map((field) => careerDraftFieldLabels[field]).join(", ")}. Проверь их перед сохранением.</span>
          )}
        </p>
      )}
      <fieldset className="career-form-fields" disabled={saving} aria-label="Поля карточки вакансии">
        <label>
          Компания
          <input
            required
            maxLength={160}
            autoComplete="organization"
            value={values.company}
            onChange={(event) => onValuesChange({ ...values, company: event.target.value })}
            placeholder="Например, Example"
          />
        </label>
        <label>
          Должность
          <input
            required
            maxLength={160}
            value={values.job_title}
            onChange={(event) => onValuesChange({ ...values, job_title: event.target.value })}
            placeholder="Backend-разработчик"
          />
        </label>
        <label className="career-field-wide">
          Ссылка на вакансию
          <input
            type="url"
            maxLength={2048}
            value={values.source_url || ""}
            onChange={(event) => onValuesChange({ ...values, source_url: event.target.value })}
            placeholder="https://…"
          />
        </label>
        <label className="career-field-wide">
          Описание вакансии
          <textarea
            id="career-job-description"
            rows={8}
            maxLength={12000}
            value={values.job_description || ""}
            onChange={(event) => onValuesChange({ ...values, job_description: event.target.value })}
            placeholder="Вставь текст вакансии, чтобы сохранить требования рядом с откликом. Ссылка сама не считывается."
          />
          <small>{sourceMessagePrefilled
            ? "Текст взят из первого сообщения диалога и пока не сохранён. Проверь его перед сохранением карточки."
            : "Сохраняется локально. До явной отправки разбора Entropy текст никуда не передаёт."}</small>
        </label>
        <label>
          Контакт / рекрутер
          <input
            maxLength={120}
            autoComplete="name"
            value={values.contact_name || ""}
            onChange={(event) => onValuesChange({ ...values, contact_name: event.target.value })}
            placeholder="Например, Алия Иванова"
          />
        </label>
        <label>
          Email контакта
          <input
            type="email"
            maxLength={254}
            autoComplete="email"
            value={values.contact_email || ""}
            onChange={(event) => onValuesChange({ ...values, contact_email: event.target.value })}
            placeholder="recruiter@example.com"
          />
        </label>
        <label>
          Профиль контакта
          <input
            type="url"
            maxLength={2048}
            value={values.contact_url || ""}
            onChange={(event) => onValuesChange({ ...values, contact_url: event.target.value })}
            placeholder="https://…"
          />
        </label>
        <label>
          Город / формат
          <input
            maxLength={160}
            value={values.location || ""}
            onChange={(event) => onValuesChange({ ...values, location: event.target.value })}
            placeholder="Алматы · удалённо"
          />
        </label>
        <label>
          Зарплата
          <input
            maxLength={120}
            value={values.salary_range || ""}
            onChange={(event) => onValuesChange({ ...values, salary_range: event.target.value })}
            placeholder="По договорённости"
          />
        </label>
        <label>
          Интерес к вакансии
          <select
            aria-describedby="career-interest-rating-hint"
            value={values.interest_rating ?? ""}
            onChange={(event) => onValuesChange({
              ...values,
              interest_rating: event.target.value ? Number(event.target.value) : null,
            })}
          >
            <option value="">Не оценено</option>
            <option value="1">1 — пока неинтересно</option>
            <option value="2">2 — скорее нет</option>
            <option value="3">3 — можно рассмотреть</option>
            <option value="4">4 — интересно</option>
            <option value="5">5 — очень интересно</option>
          </select>
          <small id="career-interest-rating-hint">Личная оценка помогает сначала просматривать самые интересные роли.</small>
        </label>
        <label>
          {values.status === "offer" ? "Срок ответа / следующий контакт" : "Следующий контакт"}
          <input
            id="career-follow-up-date"
            type="date"
            value={values.follow_up_date || ""}
            onChange={(event) => onValuesChange({
              ...values,
              follow_up_date: event.target.value || null,
            })}
          />
        </label>
        <label>
          Этап
          <select
            value={values.status || "saved"}
            onChange={(event) => onValuesChange({
              ...values,
              status: event.target.value as CareerApplicationStatus,
            })}
          >
            {Object.keys(careerApplicationStatusMeta).map((status) => (
              <option key={status} value={status}>
                {careerApplicationStatusMeta[status as CareerApplicationStatus].label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Связать с разбором
          <select
            value={values.conversation_id || ""}
            onChange={(event) => onValuesChange({ ...values, conversation_id: event.target.value })}
          >
            <option value="">Не связывать</option>
            {conversations.map((conversation) => (
              <option key={conversation.id} value={conversation.id}>
                {conversation.title || formatCareerDate(conversation.updated_at)}
              </option>
            ))}
          </select>
        </label>
        <label className="career-field-wide">
          Заметки
          <textarea
            rows={4}
            maxLength={4000}
            value={values.notes || ""}
            onChange={(event) => onValuesChange({ ...values, notes: event.target.value })}
            placeholder="Что важно уточнить, что обсудить и о чём спросить…"
          />
        </label>
      </fieldset>
      {saveError && <p className="career-form-error" role="alert">{saveError}</p>}
      {discardConfirmationOpen && (
        <section className="career-discard-warning" aria-labelledby="career-discard-title" aria-live="assertive">
          <p id="career-discard-title">Есть несохранённые изменения. Выйти без сохранения?</p>
          <div className="career-discard-actions">
            <button
              ref={discardStayButton}
              className="career-secondary-button"
              type="button"
              onClick={onContinueEditing}
              disabled={saving}
            >
              Продолжить редактирование
            </button>
            <button
              className="career-discard-button"
              type="button"
              onClick={onDiscardAndClose}
              disabled={saving}
            >
              Выйти без сохранения
            </button>
          </div>
        </section>
      )}
      <footer className="career-dialog-footer">
        <span>Entropy хранит эти заметки локально. Он не отправляет отклик.</span>
        <button className="career-primary-button" type="submit" disabled={saving}>
          {saving ? "Сохраняю…" : editing ? "Сохранить изменения" : "Сохранить вакансию"}
        </button>
      </footer>
    </form>
  );
}
