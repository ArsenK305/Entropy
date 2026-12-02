import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  PASSWORD_CHANGE_MAX_LENGTH,
  PASSWORD_CHANGE_MIN_LENGTH,
  validatePasswordChange,
} from "./auth/passwordChangePolicy";

interface PasswordChangeDialogProps {
  open: boolean;
  onClose: () => void;
  onChange: (currentPassword: string, newPassword: string) => Promise<void>;
}

export function PasswordChangeDialog({
  open,
  onClose,
  onChange,
}: PasswordChangeDialogProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || !open) return;
    setCurrentPassword("");
    setNewPassword("");
    setConfirmation("");
    setError("");
    setSaving(false);
    if (!dialog.open) dialog.showModal();
    return () => {
      if (dialog.open) dialog.close();
    };
  }, [open]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    const validationError = validatePasswordChange(newPassword, confirmation);
    if (validationError) {
      setError(validationError);
      return;
    }

    setSaving(true);
    try {
      await onChange(currentPassword, newPassword);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сменить пароль.");
      setSaving(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      className="password-change-dialog"
      aria-labelledby="password-change-title"
      aria-describedby="password-change-description"
      onCancel={onClose}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget && !saving) event.currentTarget.close();
      }}
    >
      <div className="password-change-shell">
        <header className="password-change-header">
          <div>
            <p className="entropy-auth-eyebrow">АККАУНТ</p>
            <h2 id="password-change-title">Сменить пароль</h2>
          </div>
          <button type="button" className="password-change-close" aria-label="Закрыть" disabled={saving} onClick={() => dialogRef.current?.close()}>
            ×
          </button>
        </header>
        <p id="password-change-description" className="password-change-description">
          Понадобится текущий пароль. После смены Entropy завершит все сеансы, и нужно будет войти заново.
        </p>
        <form className="password-change-form" onSubmit={(event) => void submit(event)}>
          <label>
            Текущий пароль
            <input
              type="password"
              autoComplete="current-password"
              maxLength={256}
              value={currentPassword}
              onChange={(event) => setCurrentPassword(event.target.value)}
              required
            />
          </label>
          <label>
            Новый пароль
            <input
              type="password"
              autoComplete="new-password"
              minLength={PASSWORD_CHANGE_MIN_LENGTH}
              maxLength={PASSWORD_CHANGE_MAX_LENGTH}
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
              required
            />
          </label>
          <label>
            Повтори новый пароль
            <input
              type="password"
              autoComplete="new-password"
              minLength={PASSWORD_CHANGE_MIN_LENGTH}
              maxLength={PASSWORD_CHANGE_MAX_LENGTH}
              value={confirmation}
              onChange={(event) => setConfirmation(event.target.value)}
              required
            />
          </label>
          {error && <p className="entropy-auth-error" role="alert">{error}</p>}
          <div className="password-change-actions">
            <button type="button" className="password-change-cancel" disabled={saving} onClick={() => dialogRef.current?.close()}>
              Отмена
            </button>
            <button type="submit" className="entropy-auth-submit" disabled={saving}>
              {saving ? "Сохраняю…" : "Сменить пароль"}
            </button>
          </div>
        </form>
      </div>
    </dialog>
  );
}
