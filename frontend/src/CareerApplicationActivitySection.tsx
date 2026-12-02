import type { FormEvent, RefObject } from "react";
import type { CareerActivityType, CareerApplicationActivity } from "./api";
import {
  careerActivityDiscardButtonLabel,
  careerActivityDiscardPrompt,
  type CareerActivityDiscardAction,
} from "./career-application-utils";
import {
  careerApplicationActivityLabel,
  formatCareerActivityTimestamp,
} from "./career-application-presentation";

interface CareerApplicationActivitySectionProps {
  activity: CareerApplicationActivity[];
  activityError: string | null;
  activityLoading: boolean;
  formOpen: boolean;
  discardAction: CareerActivityDiscardAction | null;
  note: string;
  type: CareerActivityType;
  saveError: string | null;
  saving: boolean;
  statusSaving: boolean;
  formToggleRef: RefObject<HTMLButtonElement | null>;
  discardStayRef: RefObject<HTMLButtonElement | null>;
  noteInputRef: RefObject<HTMLTextAreaElement | null>;
  onToggleForm: () => void;
  onRefresh: () => void;
  onContinueEditing: () => void;
  onDiscardDraft: () => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void | Promise<void>;
  onTypeChange: (type: CareerActivityType) => void;
  onNoteChange: (note: string) => void;
}

export function CareerApplicationActivitySection({
  activity,
  activityError,
  activityLoading,
  formOpen,
  discardAction,
  note,
  type,
  saveError,
  saving,
  statusSaving,
  formToggleRef,
  discardStayRef,
  noteInputRef,
  onToggleForm,
  onRefresh,
  onContinueEditing,
  onDiscardDraft,
  onSubmit,
  onTypeChange,
  onNoteChange,
}: CareerApplicationActivitySectionProps) {
  return (
    <section className="career-activity" aria-labelledby="career-activity-title">
      <header>
        <h3 id="career-activity-title">История</h3>
        <div>
          <button ref={formToggleRef} type="button" disabled={saving} onClick={onToggleForm}>
            {formOpen ? "Отмена" : "Записать действие"}
          </button>
          <button type="button" onClick={onRefresh} disabled={activityLoading}>
            {activityLoading ? "Обновляю…" : "Обновить"}
          </button>
        </div>
      </header>
      {discardAction && (
        <section className="career-discard-warning career-activity-discard-warning" aria-labelledby="career-activity-discard-title" aria-live="assertive">
          <p id="career-activity-discard-title">{careerActivityDiscardPrompt(discardAction, Boolean(note.trim()))}</p>
          <div className="career-discard-actions">
            <button ref={discardStayRef} className="career-secondary-button" type="button" onClick={onContinueEditing} disabled={saving}>
              Продолжить редактирование
            </button>
            <button
              className="career-discard-button"
              type="button"
              aria-label={discardAction === "close-form"
                ? "Удалить черновик и закрыть форму"
                : discardAction === "close-details"
                  ? "Удалить черновик и закрыть карточку"
                  : "Заменить заметку"}
              onClick={onDiscardDraft}
              disabled={saving || (discardAction === "close-details" && statusSaving)}
            >
              {careerActivityDiscardButtonLabel(discardAction)}
            </button>
          </div>
        </section>
      )}
      {formOpen && (
        <form className="career-activity-form" onSubmit={(event) => void onSubmit(event)}>
          <label>
            Действие
            <select disabled={saving} value={type} onChange={(event) => onTypeChange(event.target.value as CareerActivityType)}>
              <option value="contact">Связался с работодателем</option>
              <option value="interview">Прошёл собеседование</option>
              <option value="research">Изучил компанию</option>
              <option value="follow_up">Отправил follow-up</option>
              <option value="other">Другое</option>
            </select>
          </label>
          <label>
            Короткая заметка
            <textarea disabled={saving} rows={3} maxLength={1000} required value={note}
              ref={noteInputRef}
              onChange={(event) => onNoteChange(event.target.value)}
              placeholder="Например: поговорили с рекрутером, ждут ответ до пятницы." />
          </label>
          {saveError && <p className="career-form-error" role="alert">{saveError}</p>}
          <footer>
            <small>Запись добавится в историю вакансии и не редактируется отдельно. Entropy не отправляет сообщения.</small>
            <button type="submit" disabled={saving || !note.trim()}>
              {saving ? "Сохраняю…" : "Сохранить запись"}
            </button>
          </footer>
        </form>
      )}
      {activityError ? (
        <p className="career-activity-state" role="alert">{activityError}</p>
      ) : activityLoading && !activity.length ? (
        <p className="career-activity-state" role="status">Загружаю историю…</p>
      ) : activity.length ? (
        <ol>
          {[...activity].reverse().map((event) => (
            <li key={event.id}>
              <span className="career-activity-marker" aria-hidden="true" />
              <span className="career-activity-copy">
                <b>{careerApplicationActivityLabel(event)}</b>
                {event.note && <span>{event.note}</span>}
                <time dateTime={event.created_at}>{formatCareerActivityTimestamp(event.created_at)}</time>
              </span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="career-activity-state">Для этой вакансии пока нет записей.</p>
      )}
    </section>
  );
}
