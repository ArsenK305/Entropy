import { useEffect, useRef } from "react";
import type { CareerApplication } from "./api";

export interface CareerApplicationMatchChoices {
  conversationId: string;
  count: number;
  applications: CareerApplication[];
}

interface CareerApplicationMatchDialogProps {
  choices: CareerApplicationMatchChoices | null;
  onSelect: (application: CareerApplication) => void;
  onOpenAll: () => void;
  onClose: () => void;
}

export default function CareerApplicationMatchDialog({
  choices,
  onSelect,
  onOpenAll,
  onClose,
}: CareerApplicationMatchDialogProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const firstChoiceRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (choices && !dialog.open) {
      dialog.showModal();
      firstChoiceRef.current?.focus();
    } else if (!choices && dialog.open) {
      dialog.close();
    }
  }, [choices]);

  return (
    <dialog
      className="application-match-dialog"
      ref={dialogRef}
      aria-labelledby="application-match-title"
      aria-describedby="application-match-description"
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      {choices && <>
        <header className="application-match-header">
          <div>
            <span className="workspace-help-kicker">ENTROPY · СВЯЗЬ С ОТКЛИКАМИ</span>
            <h2 id="application-match-title">Выбери карточку вакансии</h2>
          </div>
          <button className="workspace-help-close" type="button" onClick={onClose} aria-label="Закрыть выбор карточки">×</button>
        </header>
        <p id="application-match-description" className="workspace-help-intro">
          С этим диалогом связано несколько карточек. Выбери нужную — Entropy откроет её. Новая карточка не создавалась.
        </p>
        <div className="application-match-list">
          {choices.applications.map((application, index) => (
            <button
              className="application-match-option"
              type="button"
              key={application.id}
              ref={index === 0 ? firstChoiceRef : undefined}
              aria-label={`Открыть карточку: ${application.job_title || "Без названия"}, ${application.company}`}
              onClick={() => onSelect(application)}
            >
              <span><b>{application.job_title || "Без названия"}</b><small>{application.company}</small></span>
              <span aria-hidden="true">Открыть →</span>
            </button>
          ))}
        </div>
        <p className="application-match-count" role="status">
          Найдено карточек: {choices.count}.
          {choices.count > choices.applications.length
            ? ` Показаны ${choices.applications.length}; остальные доступны в полном списке.`
            : ""}
        </p>
        <footer className="application-match-footer">
          <button type="button" onClick={onOpenAll}>Открыть все отклики</button>
          <button type="button" onClick={onClose}>Отмена</button>
        </footer>
      </>}
    </dialog>
  );
}
