import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  createManagedUser,
  listManagedUsers,
  updateManagedUserSkills,
  type ManagedUser,
} from "./user-management-api";
import "./user-management.css";

const MANAGEABLE_SKILL = "angel_paint";

interface UserManagementDialogProps {
  open: boolean;
  onClose: () => void;
}

const sortUsers = (users: ManagedUser[]) => [...users].sort((left, right) =>
  left.username.localeCompare(right.username, "ru"));

export function UserManagementDialog({ open, onClose }: UserManagementDialogProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [draftSkills, setDraftSkills] = useState<Record<string, string[]>>({});
  const [loading, setLoading] = useState(false);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [createBusy, setCreateBusy] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [formError, setFormError] = useState("");
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [grantAngelPaint, setGrantAngelPaint] = useState(true);

  const orderedUsers = useMemo(() => sortUsers(users), [users]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || !open) return;
    if (!dialog.open) dialog.showModal();

    const controller = new AbortController();
    setLoading(true);
    setLoadError("");
    setFormError("");
    setNotice("");
    listManagedUsers(controller.signal)
      .then((result) => {
        setUsers(result);
        setDraftSkills(Object.fromEntries(result.map((user) => [user.id, user.skills])));
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setLoadError(error instanceof Error ? error.message : "Не удалось загрузить пользователей.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => {
      controller.abort();
      if (dialog.open) dialog.close();
    };
  }, [open]);

  const submitNewUser = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError("");
    setNotice("");
    if (password !== confirmation) {
      setFormError("Пароли не совпадают.");
      return;
    }
    if (password.length < 10) {
      setFormError("Пароль должен содержать не менее 10 символов.");
      return;
    }

    setCreateBusy(true);
    try {
      const created = await createManagedUser(
        username.trim(),
        password,
        grantAngelPaint ? [MANAGEABLE_SKILL] : [],
      );
      setUsers((current) => sortUsers([...current, created]));
      setDraftSkills((current) => ({ ...current, [created.id]: created.skills }));
      setUsername("");
      setPassword("");
      setConfirmation("");
      setGrantAngelPaint(true);
      setNotice(`Аккаунт ${created.username} создан.`);
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Не удалось создать аккаунт.");
    } finally {
      setCreateBusy(false);
    }
  };

  const toggleAngelPaint = (user: ManagedUser, enabled: boolean) => {
    setDraftSkills((current) => ({
      ...current,
      [user.id]: enabled ? [MANAGEABLE_SKILL] : [],
    }));
    setRowErrors((current) => ({ ...current, [user.id]: "" }));
  };

  const saveSkills = async (user: ManagedUser) => {
    const skills = draftSkills[user.id] ?? user.skills;
    setSavingId(user.id);
    setNotice("");
    setRowErrors((current) => ({ ...current, [user.id]: "" }));
    try {
      await updateManagedUserSkills(user.id, skills);
      setUsers((current) => current.map((entry) => entry.id === user.id
        ? { ...entry, skills }
        : entry));
      setNotice(`Доступы для ${user.username} обновлены. Пользователю нужно войти снова.`);
    } catch (error) {
      setRowErrors((current) => ({
        ...current,
        [user.id]: error instanceof Error ? error.message : "Не удалось обновить доступы.",
      }));
    } finally {
      setSavingId(null);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      className="user-management-dialog"
      aria-labelledby="user-management-title"
      aria-describedby="user-management-description"
      onCancel={(event) => {
        event.preventDefault();
        if (!createBusy && !savingId) onClose();
      }}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget && !createBusy && !savingId) {
          event.currentTarget.close();
        }
      }}
    >
      <div className="user-management-shell">
        <header className="user-management-header">
          <div>
            <p className="entropy-auth-eyebrow">АККАУНТЫ И МОДУЛИ</p>
            <h2 id="user-management-title">Пользователи</h2>
          </div>
          <button
            type="button"
            className="password-change-close"
            aria-label="Закрыть управление пользователями"
            disabled={Boolean(createBusy || savingId)}
            onClick={() => dialogRef.current?.close()}
          >
            ×
          </button>
        </header>
        <p id="user-management-description" className="password-change-description">
          Создавай аккаунты и управляй доступом к отдельным модулям. Сейчас для обычного аккаунта
          доступен только Angel Paint: данные остальных разделов пока не разделены по пользователям.
        </p>

        {notice && <p className="entropy-auth-success" role="status">{notice}</p>}
        {loadError && <p className="entropy-auth-error" role="alert">{loadError}</p>}

        <section className="user-management-list" aria-labelledby="user-management-list-title">
          <div className="user-management-section-heading">
            <h3 id="user-management-list-title">Доступные аккаунты</h3>
            {loading && <span role="status">Загружаю…</span>}
          </div>
          {!loading && !loadError && orderedUsers.length === 0 && (
            <p className="user-management-empty">Аккаунтов пока нет.</p>
          )}
          {orderedUsers.map((user) => {
            const currentSkills = draftSkills[user.id] ?? user.skills;
            const hasAngelPaint = currentSkills.includes(MANAGEABLE_SKILL);
            const isDirty = currentSkills.join("|") !== user.skills.join("|");
            return (
              <article className="user-management-user" key={user.id}>
                <div className="user-management-user-heading">
                  <strong>{user.username}</strong>
                  <span>{user.is_admin ? "Администратор" : "Пользователь"}</span>
                </div>
                {user.is_admin ? (
                  <p className="user-management-admin-skills">Все системные модули</p>
                ) : (
                  <div className="user-management-skill-row">
                    <label>
                      <input
                        type="checkbox"
                        checked={hasAngelPaint}
                        disabled={loading || Boolean(savingId)}
                        onChange={(event) => toggleAngelPaint(user, event.currentTarget.checked)}
                      />
                      <span>Angel Paint</span>
                    </label>
                    <button
                      type="button"
                      className="password-change-cancel"
                      disabled={!isDirty || Boolean(savingId)}
                      onClick={() => void saveSkills(user)}
                    >
                      {savingId === user.id ? "Сохраняю…" : "Сохранить"}
                    </button>
                  </div>
                )}
                {!user.is_admin && !hasAngelPaint && (
                  <small className="user-management-muted">Модули не подключены</small>
                )}
                {rowErrors[user.id] && <p className="entropy-auth-error" role="alert">{rowErrors[user.id]}</p>}
              </article>
            );
          })}
        </section>

        <section className="user-management-create" aria-labelledby="user-management-create-title">
          <h3 id="user-management-create-title">Создать аккаунт</h3>
          <form className="password-change-form" onSubmit={(event) => void submitNewUser(event)}>
            <label>
              Логин или email
              <input
                autoComplete="username"
                maxLength={32}
                value={username}
                onChange={(event) => setUsername(event.currentTarget.value)}
                required
              />
            </label>
            <label>
              Пароль (не менее 10 символов)
              <input
                type="password"
                autoComplete="new-password"
                minLength={10}
                maxLength={256}
                value={password}
                onChange={(event) => setPassword(event.currentTarget.value)}
                required
              />
            </label>
            <label>
              Повтори пароль
              <input
                type="password"
                autoComplete="new-password"
                minLength={10}
                maxLength={256}
                value={confirmation}
                onChange={(event) => setConfirmation(event.currentTarget.value)}
                required
              />
            </label>
            <label className="user-management-create-skill">
              <input
                type="checkbox"
                checked={grantAngelPaint}
                onChange={(event) => setGrantAngelPaint(event.currentTarget.checked)}
              />
              <span>Подключить Angel Paint</span>
            </label>
            {formError && <p className="entropy-auth-error" role="alert">{formError}</p>}
            <div className="password-change-actions">
              <button type="submit" className="entropy-auth-submit" disabled={createBusy || loading || Boolean(savingId)}>
                {createBusy ? "Создаю…" : "Создать аккаунт"}
              </button>
            </div>
          </form>
        </section>
      </div>
    </dialog>
  );
}
