import { useEffect, useState, type FormEvent } from "react";
import { api, type CareerApplication, type CareerApplicationActionItem, type CareerApplicationStatus, type CareerActionItemStatus } from "./api";
import {
  addCareerCalendarDays,
  careerActionItemDueLabel,
  careerActionItemStatusLabel,
  formatCareerActionItemDate,
  getCareerActionSuggestions,
  isCareerActionItemDueToday,
  isCareerActionItemOverdue,
  sortCareerActionItems,
} from "./career-action-items";
import { careerApplicationStatusMeta } from "./career-application-presentation";
import { useLocalDate } from "./useLocalDate";

interface CareerApplicationActionItemsProps {
  applicationId: string;
  applicationStatus: CareerApplicationStatus;
  application: Pick<CareerApplication, "job_description" | "source_url" | "contact_name" | "contact_email">;
  disabled?: boolean;
  onItemsChanged?: () => void;
}

function errorMessage(error: unknown, fallback: string) {
  return error instanceof Error && error.message ? error.message : fallback;
}

export function CareerApplicationActionItems({
  applicationId,
  applicationStatus,
  application,
  disabled = false,
  onItemsChanged,
}: CareerApplicationActionItemsProps) {
  const [items, setItems] = useState<CareerApplicationActionItem[]>([]);
  const [title, setTitle] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savingItemId, setSavingItemId] = useState<string | null>(null);
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [editingDueDate, setEditingDueDate] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const editing = Boolean(editingItemId);
  const today = useLocalDate();
  const suggestions = getCareerActionSuggestions(applicationStatus, {
    hasJobDescription: Boolean(application.job_description.trim()),
    hasSourceUrl: Boolean(application.source_url.trim()),
    hasContact: Boolean(application.contact_name.trim() || application.contact_email.trim()),
  });

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    void api.careerApplicationActionItems(applicationId)
      .then(({ items: loadedItems }) => {
        if (active) setItems(sortCareerActionItems(loadedItems));
      })
      .catch((requestError: unknown) => {
        if (active) setError(errorMessage(requestError, "Не удалось загрузить планы по вакансии."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [applicationId, reloadKey]);

  const addActionItem = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const normalizedTitle = title.trim();
    if (disabled || saving || savingItemId || editing || !normalizedTitle || !dueDate) return;
    setSaving(true);
    setError(null);
    setStatusMessage("");
    try {
      const { item } = await api.createCareerApplicationActionItem(applicationId, {
        title: normalizedTitle,
        due_date: dueDate,
      });
      setItems((current) => sortCareerActionItems([...current, item]));
      setTitle("");
      setStatusMessage(`Добавлен шаг: ${item.title}.`);
      onItemsChanged?.();
    } catch (requestError) {
      setError(errorMessage(requestError, "Не удалось добавить шаг."));
    } finally {
      setSaving(false);
    }
  };

  const updateStatus = async (item: CareerApplicationActionItem, status: CareerActionItemStatus) => {
    if (disabled || savingItemId) return;
    setSavingItemId(item.id);
    setError(null);
    setStatusMessage("");
    try {
      const { item: updatedItem } = await api.updateCareerApplicationActionItemStatus(
        applicationId,
        item.id,
        status,
      );
      setItems((current) => sortCareerActionItems(
        current.map((candidate) => candidate.id === updatedItem.id ? updatedItem : candidate),
      ));
      setStatusMessage(`«${item.title}»: ${careerActionItemStatusLabel(status).toLowerCase()}.`);
      onItemsChanged?.();
    } catch (requestError) {
      setError(errorMessage(requestError, "Не удалось обновить шаг."));
    } finally {
      setSavingItemId(null);
    }
  };

  const beginEdit = (item: CareerApplicationActionItem) => {
    setEditingItemId(item.id);
    setEditingTitle(item.title);
    setEditingDueDate(item.due_date);
    setError(null);
    setStatusMessage("");
  };

  const cancelEdit = () => {
    if (savingItemId) return;
    setEditingItemId(null);
    setEditingTitle("");
    setEditingDueDate("");
  };

  const saveEdit = async (event: FormEvent<HTMLFormElement>, item: CareerApplicationActionItem) => {
    event.preventDefault();
    const normalizedTitle = editingTitle.trim();
    if (disabled || savingItemId || !normalizedTitle || !editingDueDate) return;
    setSavingItemId(item.id);
    setError(null);
    setStatusMessage("");
    try {
      const { item: updatedItem } = await api.updateCareerApplicationActionItem(
        applicationId,
        item.id,
        { title: normalizedTitle, due_date: editingDueDate },
      );
      setItems((current) => sortCareerActionItems(
        current.map((candidate) => candidate.id === updatedItem.id ? updatedItem : candidate),
      ));
      setEditingItemId(null);
      setEditingTitle("");
      setEditingDueDate("");
      setStatusMessage(`Обновлён шаг: ${updatedItem.title}.`);
      onItemsChanged?.();
    } catch (requestError) {
      setError(errorMessage(requestError, "Не удалось изменить шаг."));
    } finally {
      setSavingItemId(null);
    }
  };

  return (
    <section className="career-action-items" aria-labelledby="career-action-items-title">
      <header>
        <div>
          <span>ПЛАН ПО ВАКАНСИИ</span>
          <h3 id="career-action-items-title">Следующие шаги</h3>
        </div>
        <button type="button" onClick={() => setReloadKey((value) => value + 1)} disabled={loading || saving || Boolean(savingItemId) || editing}>
          {loading ? "Загружаю…" : "Обновить"}
        </button>
      </header>
      <form className="career-action-item-form" onSubmit={(event) => void addActionItem(event)}>
        <label>
          Что сделать
          <input
            type="text"
            maxLength={160}
            required
            value={title}
            disabled={disabled || saving || Boolean(savingItemId) || editing}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="Например: уточнить статус у рекрутера"
          />
        </label>
        <label>
          Срок
          <input
            type="date"
            required
            value={dueDate}
            disabled={disabled || saving || Boolean(savingItemId) || editing}
            onChange={(event) => setDueDate(event.target.value)}
          />
        </label>
        <button type="submit" disabled={disabled || saving || Boolean(savingItemId) || editing || !title.trim() || !dueDate}>
          {saving ? "Добавляю…" : "Добавить шаг"}
        </button>
      </form>
      <p className="career-action-item-note">Это личный план. Entropy не отправляет напоминания и сообщения.</p>
      {!loading && !error && !items.length && suggestions.length > 0 && (
        <div className="career-action-suggestions" aria-label="Идеи следующих шагов">
          <span>Идеи для этапа «{careerApplicationStatusMeta[applicationStatus].label.toLowerCase()}»</span>
          <div>
            {suggestions.map((suggestion) => {
              const dueDate = addCareerCalendarDays(today, suggestion.dueInDays);
              return (
                <button
                  key={suggestion.title}
                  type="button"
                  disabled={disabled || saving || Boolean(savingItemId) || editing}
                  aria-label={`Подставить шаг «${suggestion.title}» со сроком ${formatCareerActionItemDate(dueDate)}`}
                  onClick={() => {
                    setTitle(suggestion.title);
                    setDueDate(dueDate);
                    setStatusMessage("Подсказка подставлена в форму. Проверь название и срок перед добавлением.");
                  }}
                >
                  <b>{suggestion.title}</b>
                  <small>Срок: {formatCareerActionItemDate(dueDate)} →</small>
                </button>
              );
            })}
          </div>
          <small>Кнопка только заполняет форму. Шаг появится в плане после нажатия «Добавить шаг».</small>
        </div>
      )}
      {statusMessage && <p className="career-action-item-status" role="status">{statusMessage}</p>}
      {error && (
        <div className="career-action-item-error" role="alert">
          <span>{error}</span>
          <button type="button" onClick={() => setReloadKey((value) => value + 1)} disabled={loading}>
            Повторить
          </button>
        </div>
      )}
      {loading && !items.length ? (
        <p className="career-action-item-empty" role="status">Загружаю шаги…</p>
      ) : !error && !items.length ? (
        <p className="career-action-item-empty">Пока нет запланированных шагов.</p>
      ) : (
        <ul className="career-action-item-list">
          {items.map((item) => {
            const overdue = isCareerActionItemOverdue(item, today);
            const dueToday = isCareerActionItemDueToday(item, today);
            const changing = savingItemId === item.id;
            return (
              <li key={item.id} className={`career-action-item career-action-item--${item.status}`}>
                {editingItemId === item.id ? (
                  <form className="career-action-item-edit" onSubmit={(event) => void saveEdit(event, item)}>
                    <label>
                      Название шага
                      <input
                        type="text"
                        maxLength={160}
                        required
                        value={editingTitle}
                        disabled={disabled || Boolean(savingItemId)}
                        onChange={(event) => setEditingTitle(event.target.value)}
                        autoFocus
                      />
                    </label>
                    <label>
                      Срок
                      <input
                        type="date"
                        required
                        value={editingDueDate}
                        disabled={disabled || Boolean(savingItemId)}
                        onChange={(event) => setEditingDueDate(event.target.value)}
                      />
                    </label>
                    <div className="career-action-item-edit-actions">
                      <button type="submit" disabled={disabled || Boolean(savingItemId) || !editingTitle.trim() || !editingDueDate}>
                        {changing ? "Сохраняю…" : "Сохранить"}
                      </button>
                      <button type="button" onClick={cancelEdit} disabled={Boolean(savingItemId)}>Отмена</button>
                    </div>
                  </form>
                ) : (
                  <>
                    <div className="career-action-item-copy">
                      <span className="career-action-item-badge">{careerActionItemStatusLabel(item.status)}</span>
                      <b>{item.title}</b>
                      <time
                        dateTime={item.due_date}
                        className={
                          overdue ? "is-overdue" : dueToday ? "is-due-today" : undefined
                        }
                      >
                        {careerActionItemDueLabel(item, today)}
                      </time>
                    </div>
                    <div className="career-action-item-actions">
                      {item.status === "planned" ? (
                        <>
                          <button
                            type="button"
                            onClick={() => beginEdit(item)}
                            disabled={disabled || Boolean(savingItemId) || editing}
                            aria-label={`Изменить шаг «${item.title}»`}
                          >Изменить</button>
                          <button
                            type="button"
                            onClick={() => void updateStatus(item, "completed")}
                            disabled={disabled || Boolean(savingItemId) || editing}
                            aria-label={`Отметить шаг «${item.title}» выполненным`}
                          >
                            {changing ? "Сохраняю…" : "Готово"}
                          </button>
                          <button
                            type="button"
                            onClick={() => void updateStatus(item, "cancelled")}
                            disabled={disabled || Boolean(savingItemId) || editing}
                            aria-label={`Убрать шаг «${item.title}» из плана`}
                          >Снять</button>
                        </>
                      ) : (
                        <button
                          type="button"
                          onClick={() => void updateStatus(item, "planned")}
                          disabled={disabled || Boolean(savingItemId) || editing}
                          aria-label={`Вернуть шаг «${item.title}» в план`}
                        >Вернуть в план</button>
                      )}
                    </div>
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
