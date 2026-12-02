import type { RefObject } from "react";
import type { CareerApplicationStatus } from "./api";
import type { CareerMessageDraftSaveStatus } from "./career-message-draft";

interface CareerApplicationMessageDraftProps {
  applicationStatus: CareerApplicationStatus;
  draft: string;
  saveStatus: CareerMessageDraftSaveStatus;
  feedback: string;
  contactEmailDraftHref: string | null;
  inputRef: RefObject<HTMLTextAreaElement | null>;
  activitySaving: boolean;
  onDraftChange: (text: string) => void;
  onClose: () => void;
  onCopy: () => void;
  onRetrySave: () => void;
  onRecordSent: () => void;
}

export function CareerApplicationMessageDraft({
  applicationStatus,
  draft,
  saveStatus,
  feedback,
  contactEmailDraftHref,
  inputRef,
  activitySaving,
  onDraftChange,
  onClose,
  onCopy,
  onRetrySave,
  onRecordSent,
}: CareerApplicationMessageDraftProps) {
  const title = applicationStatus === "interview"
    ? "Письмо после интервью"
    : applicationStatus === "offer" ? "Ответ по предложению" : "Follow-up по отклику";
  const statusMessage = feedback || (
    saveStatus === "dirty" ? "Есть несохранённые изменения."
      : saveStatus === "saving" ? "Сохраняю черновик в локальную базу Entropy…"
        : saveStatus === "error" ? "Не удалось сохранить черновик. Текст пока остаётся в открытой карточке."
          : "Черновик сохранён локально. Entropy не отправляет письмо."
  );

  return (
    <section className="career-message-draft" aria-labelledby="career-message-draft-title">
      <header>
        <div>
          <span>ЧЕРНОВИК · НЕ ОТПРАВЛЯЕТСЯ</span>
          <h3 id="career-message-draft-title">{title}</h3>
        </div>
        <button type="button" onClick={onClose} aria-label="Удалить черновик">×</button>
      </header>
      <textarea
        ref={inputRef}
        aria-label="Редактируемый черновик сообщения работодателю"
        rows={6}
        maxLength={2000}
        value={draft}
        onChange={(event) => onDraftChange(event.target.value)}
      />
      <footer>
        <p role={saveStatus === "error" ? "alert" : "status"} aria-live="polite">{statusMessage}</p>
        <div className="career-message-draft-actions">
          {contactEmailDraftHref && (
            <a className="career-message-draft-email" href={contactEmailDraftHref}>
              Открыть в почте
            </a>
          )}
          <button type="button" onClick={onCopy} disabled={!draft.trim()}>Скопировать текст</button>
          {saveStatus === "error" && (
            <button type="button" onClick={onRetrySave}>Повторить сохранение</button>
          )}
          <button type="button" onClick={onRecordSent} disabled={!draft.trim() || activitySaving}>
            {applicationStatus === "applied" ? "Уже отправил — записать" : "Уже отправил — записать контакт"}
          </button>
        </div>
      </footer>
    </section>
  );
}
