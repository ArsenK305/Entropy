import { useEffect, useRef, useState } from "react";
import { api, ApiError, type MemorySnapshot, type MemoryWorkspace } from "./api";
import "./memory-center.css";

interface MemoryCenterProps {
  initialWorkspace: MemoryWorkspace;
  initialEditSourceId: string | null;
  onBack: () => void;
}

const modifiedLabel = (value: string | null) => {
  if (!value) return "дата не определена";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "дата не определена";
  return new Intl.DateTimeFormat("ru", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
};

export default function MemoryCenter({ initialWorkspace, initialEditSourceId, onBack }: MemoryCenterProps) {
  const [workspace, setWorkspace] = useState<MemoryWorkspace>(initialWorkspace);
  const [snapshot, setSnapshot] = useState<MemorySnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [reloadTick, setReloadTick] = useState(0);
  const [savingSourceId, setSavingSourceId] = useState<string | null>(null);
  const savingPreference = useRef(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [pendingSensitiveSource, setPendingSensitiveSource] = useState<MemorySnapshot["sources"][number] | null>(null);
  const sensitiveDialog = useRef<HTMLDialogElement>(null);
  const [editingSource, setEditingSource] = useState<MemorySnapshot["sources"][number] | null>(null);
  const [editText, setEditText] = useState("");
  const [editError, setEditError] = useState<string | null>(null);
  const [revisionConflict, setRevisionConflict] = useState(false);
  const [savingContent, setSavingContent] = useState(false);
  const [discardPrompt, setDiscardPrompt] = useState(false);
  const [contentSavedMessage, setContentSavedMessage] = useState<string | null>(null);
  const editorDialog = useRef<HTMLDialogElement>(null);
  const editorTextarea = useRef<HTMLTextAreaElement>(null);
  const initialEditHandled = useRef(false);
  const editDirty = Boolean(editingSource && editText !== editingSource.content);
  const editBytes = new TextEncoder().encode(editText).length;
  const summaryRagSource = snapshot?.dynamic_sources.find((source) => source.id === (workspace === "career" ? "career-rag" : "telegram-product-rag"));
  const ragStatus = !summaryRagSource
    ? "ЗАГРУЗКА"
    : !summaryRagSource.endpoint_configured
    ? "НЕТ WEBHOOK"
    : !summaryRagSource.authentication_configured
      ? "НУЖЕН ТОКЕН"
      : summaryRagSource.connection_verified
        ? "СВЯЗЬ ПРОВЕРЕНА"
        : "НЕ ПРОВЕРЕНО";
  const ragStatusDetail = !summaryRagSource
    ? "Получаю состояние интеграции"
    : !summaryRagSource.endpoint_configured
      ? "Адрес webhook не задан"
      : !summaryRagSource.authentication_configured
        ? "Токен webhook не задан"
        : summaryRagSource.connection_verified
          ? "Последняя проверка связи прошла"
          : "URL и токен заданы; связь не проверялась";

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    api.memory(workspace)
      .then((result) => { if (!cancelled) setSnapshot(result); })
      .catch((reason: Error) => { if (!cancelled) setError(reason.message); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [workspace, reloadTick]);

  useEffect(() => {
    if (!initialEditSourceId || workspace !== "career" || loading || !snapshot || initialEditHandled.current) return;
    initialEditHandled.current = true;
    const source = snapshot.sources.find((item) => item.id === initialEditSourceId);
    if (!source?.editable || !source.content_revision) {
      setSaveError("Карьерный профиль сейчас недоступен для редактирования. Проверь локальный контекст и повтори попытку.");
      return;
    }
    openEditor(source);
  }, [initialEditSourceId, loading, snapshot, workspace]);

  useEffect(() => {
    const dialog = sensitiveDialog.current;
    if (!dialog) return;
    if (pendingSensitiveSource && !dialog.open) dialog.showModal();
    if (!pendingSensitiveSource && dialog.open) dialog.close();
  }, [pendingSensitiveSource]);

  useEffect(() => {
    const dialog = editorDialog.current;
    if (!dialog) return;
    if (editingSource && !dialog.open) {
      dialog.showModal();
      editorTextarea.current?.focus();
    }
    if (!editingSource && dialog.open) dialog.close();
  }, [editingSource]);

  async function saveSourcePreference(sourceId: string, enabled: boolean) {
    if (savingPreference.current) return false;
    savingPreference.current = true;
    setSavingSourceId(sourceId);
    setSaveError(null);
    try {
      const result = await api.setMemorySourcePreference(workspace, sourceId, enabled);
      setSnapshot((current) => current ? {
        ...current,
        sources: current.sources.map((source) => source.id === sourceId
          ? { ...source, selected: result.selected, included: result.included }
          : source),
      } : current);
      return true;
    } catch (reason) {
      setSaveError(reason instanceof Error ? reason.message : "Не удалось сохранить настройку.");
      return false;
    } finally {
      savingPreference.current = false;
      setSavingSourceId(null);
    }
  }

  function selectWorkspace(nextWorkspace: MemoryWorkspace) {
    if (savingPreference.current) return;
    setPendingSensitiveSource(null);
    setSaveError(null);
    setWorkspace(nextWorkspace);
  }

  function toggleSource(source: MemorySnapshot["sources"][number]) {
    const nextEnabled = !source.selected;
    if (nextEnabled && source.sensitive && (workspace === "general" || source.id === "career-tracker")) {
      setPendingSensitiveSource(source);
      return;
    }
    void saveSourcePreference(source.id, nextEnabled);
  }

  async function confirmSensitiveSource() {
    if (!pendingSensitiveSource) return;
    const saved = await saveSourcePreference(pendingSensitiveSource.id, true);
    if (saved) setPendingSensitiveSource(null);
  }

  function openEditor(source: MemorySnapshot["sources"][number]) {
    if (!source.editable || !source.content_revision) return;
    setEditText(source.content);
    setEditError(null);
    setRevisionConflict(false);
    setDiscardPrompt(false);
    setContentSavedMessage(null);
    setEditingSource(source);
  }

  function requestCloseEditor() {
    if (savingContent) return;
    if (editDirty) {
      setDiscardPrompt(true);
      return;
    }
    setEditingSource(null);
  }

  function discardEditorChanges() {
    setEditingSource(null);
    setEditText("");
    setEditError(null);
    setDiscardPrompt(false);
  }

  async function saveContextFile() {
    if (!editingSource?.content_revision || savingContent) return;
    setSavingContent(true);
    setEditError(null);
    try {
      await api.saveMemoryContent(
        editingSource.id,
        editText,
        editingSource.content_revision,
      );
      setEditingSource(null);
      setEditText("");
      setReloadTick((tick) => tick + 1);
      setContentSavedMessage(
        `Источник «${editingSource.title}» сохранён. Он попадёт в запросы, если включён для этой рабочей области.`,
      );
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 409) {
        setRevisionConflict(true);
        try {
          const latest = await api.memory(workspace);
          setSnapshot(latest);
          setEditError(
            "Файл изменился после открытия редактора. Твои правки не сохранены. Скопируй текст из поля, закрой окно с отменой правок и снова открой источник, чтобы перенести их в актуальную версию.",
          );
        } catch {
          setEditError(
            "Файл изменился после открытия редактора, и твои правки не сохранены. Скопируй текст из поля и перечитай источник перед повторным сохранением.",
          );
        }
      } else {
        setEditError(reason instanceof Error ? reason.message : "Не удалось сохранить контекст.");
      }
    } finally {
      setSavingContent(false);
    }
  }

  return <section className="memory-center" aria-labelledby="memory-title">
    <header className="memory-header">
      <div>
      <div className="memory-eyebrow"><span /> КОНТЕКСТ ENTROPY · ИСТОЧНИКИ НА ВЫБОР</div>
        <h1 id="memory-title">Память и данные</h1>
        <p>Посмотри, какие источники участвуют в контексте и где они используются.</p>
      </div>
      <button className="memory-back" type="button" onClick={onBack}>← Назад</button>
    </header>

    <div className={`memory-mode ${!snapshot ? "loading" : snapshot.model_requests_enabled ? "live" : "demo"}`} role="status" aria-live="polite">
      <span className="memory-mode-dot" />
      {!snapshot
        ? error ? "Режим работы не удалось проверить." : "Проверяю режим работы и загружаю источники…"
        : snapshot.model_requests_enabled
          ? "Live-режим: общие источники и выбранный контекст отправляются настроенной модели при запросе."
          : "Demo-режим: ответы синтетические; внешняя модель не вызывается."}
    </div>

    <div className="memory-workspace-tabs" role="group" aria-label="Контекст рабочей области">
      <button type="button" aria-pressed={workspace === "general"} disabled={Boolean(savingSourceId)} onClick={() => selectWorkspace("general")}>Диалог Entropy</button>
      <button type="button" aria-pressed={workspace === "career"} disabled={Boolean(savingSourceId)} onClick={() => selectWorkspace("career")}>Поиск работы</button>
    </div>

    {loading && <div className="memory-feedback" role="status">Загружаю список источников…</div>}
    {error && <div className="memory-feedback error" role="alert"><b>Не удалось прочитать контекст.</b><span>{error}</span><button type="button" onClick={() => setReloadTick((tick) => tick + 1)}>Повторить</button></div>}
    {saveError && !pendingSensitiveSource && <div className="memory-feedback error" role="alert"><b>Настройка не сохранена.</b><span>{saveError}</span><button type="button" onClick={() => setSaveError(null)}>Закрыть</button></div>}
    {contentSavedMessage && <div className="memory-feedback success" role="status"><b>Контекст обновлён.</b><span>{contentSavedMessage}</span><button type="button" onClick={() => setContentSavedMessage(null)}>Закрыть</button></div>}

    {!loading && !error && snapshot && <>
      <div className="memory-summary-grid">
        <article><span>ИСТОЧНИКОВ В КОНТЕКСТЕ</span><b>{snapshot.sources.filter((source) => source.included).length}</b><small>{workspace === "career" ? "для поиска работы" : "для общего диалога"}</small></article>
        <article><span>ИСТОРИЯ ДИАЛОГА</span><b>{snapshot.history_limit}</b><small>предыдущих из текущего диалога; другие не входят</small></article>
        <article><span>{workspace === "career" ? "RAG · КАРЬЕРА" : "RAG · TELEGRAM"}</span><b>{ragStatus}</b><small>{ragStatusDetail}</small></article>
      </div>

      <section className="memory-sources" aria-labelledby="memory-sources-title">
        <div className="memory-section-heading"><div><span>ИСТОЧНИКИ НА ЭТОМ КОМПЬЮТЕРЕ</span><h2 id="memory-sources-title">Выбранный контекст</h2></div><small>Личная память и профиль доступны для редактирования; снимок трекера обновляется при каждом запросе</small></div>
        <div className="memory-source-list">
          {snapshot.sources.map((source) => <article className={`memory-source ${source.included ? "included" : "excluded"} ${source.available ? "" : "unavailable"}`} key={source.id}>
            <div className="memory-source-head">
              <details className="memory-source-details">
                <summary>
                  <span className="memory-source-mark">{source.included ? "✓" : "—"}</span>
                  <span className="memory-source-main"><b>{source.title}</b><small>{source.path}</small></span>
                  <span className="memory-source-status">{!source.available ? "НЕДОСТУПЕН" : !source.content ? "ПУСТОЙ" : source.included ? "В ЗАПРОСЕ" : "ВЫКЛЮЧЕН"}</span>
                  <span className="memory-chevron" aria-hidden="true">⌄</span>
                </summary>
                <div className="memory-source-content">
                  <p>{source.purpose}</p>
                  <div className="memory-source-meta"><span>{source.content.length.toLocaleString("ru")} знаков</span><span>{source.id === "career-tracker" ? "Снимок сформирован" : "Изменён"}: {modifiedLabel(source.modified_at)}</span>{source.truncated && <b>Показана часть источника, лимит контекста достигнут</b>}</div>
                  {source.content
                    ? <pre>{source.content}</pre>
                    : <div className="memory-file-empty">{source.available ? "В источнике нет текста для контекста." : "Источник отсутствует или не читается. Сейчас он не добавляется в контекст."}</div>}
                </div>
              </details>
              {source.editable && <button
                className="memory-source-edit"
                type="button"
                aria-label={`${source.available ? "Изменить" : "Создать"} источник «${source.title}»`}
                disabled={!source.content_revision || savingContent || Boolean(savingSourceId)}
                onClick={() => openEditor(source)}
              >
                {source.available ? "Изменить" : "Создать"}
              </button>}
              <button
                className="memory-source-toggle"
                type="button"
                aria-pressed={source.selected}
                aria-label={`${source.selected ? "Отключить" : "Включить"} источник «${source.title}» ${workspace === "career" ? "для поиска работы" : "для общего диалога"}`}
                disabled={(!source.selected && (!source.available || !source.content)) || Boolean(savingSourceId)}
                title={source.sensitive && !source.selected ? "Проверь состав личных данных перед включением источника" : undefined}
                onClick={() => toggleSource(source)}
              >
                {savingSourceId === source.id ? "Сохраняю…" : source.selected ? "Отключить" : !source.available || !source.content ? "Недоступен" : "Включить"}
              </button>
            </div>
          </article>)}
        </div>
      </section>

      <section className="memory-dynamic" aria-labelledby="memory-dynamic-title">
        <div className="memory-section-heading"><div><span>ДОБАВЛЯЕТСЯ ПО СЦЕНАРИЮ</span><h2 id="memory-dynamic-title">Не хранится как общая память</h2></div></div>
        <div className="memory-dynamic-grid">
          {snapshot.dynamic_sources.map((source) => <article className={source.enabled ? "enabled" : "disabled"} key={source.id}>
            <span className="memory-dynamic-state">{source.id === "conversation-history" ? "ДОСТУПНО" : !source.endpoint_configured ? "WEBHOOK НЕ ЗАДАН" : !source.authentication_configured ? "НУЖЕН ТОКЕН" : source.enabled ? "НАСТРОЕНО · БЕЗ ПРОВЕРКИ" : "ТОЛЬКО ДЛЯ ПОИСКА РАБОТЫ"}</span>
            <h3>{source.title}</h3>
            <p>{source.description}</p>
          </article>)}
        </div>
      </section>

      <p className="memory-privacy-note">Встроенный редактор меняет только локальные файлы личной памяти и карьерного профиля; остальные источники доступны только для чтения. Переключатель выбирает источники для следующих запросов. Карьерный профиль выключен в общем диалоге по умолчанию. Снимок трекера доступен только для поиска работы, выключен по умолчанию и включается после подтверждения. Отключение не удаляет прошлые ответы из диалога. В live-режиме включённый контекст передаётся настроенной модели. Demo не вызывает OpenAI; отдельно настроенные RAG-интеграции могут обращаться к n8n и Qdrant.</p>
    </>}

    <dialog
      ref={sensitiveDialog}
      className="memory-confirm-dialog"
      aria-labelledby="memory-confirm-title"
      aria-describedby="memory-confirm-description"
      onCancel={(event) => { event.preventDefault(); setPendingSensitiveSource(null); }}
    >
      <span className="memory-confirm-kicker">ЛИЧНЫЙ КОНТЕКСТ</span>
      <h2 id="memory-confirm-title">Включить источник «{pendingSensitiveSource?.title}»?</h2>
      <p id="memory-confirm-description">
        Источник <code>{pendingSensitiveSource?.path}</code> будет добавляться к следующим сообщениям в разделе «{workspace === "career" ? "Поиск работы" : "Диалог Entropy"}».
        {pendingSensitiveSource?.id === "career-tracker" && " Снимок содержит названия компаний, ролей, этапы, названия личных задач и сроки. Он обновляется при каждом запросе; поля контактов, заметок и текстов вакансий не передаются. Проверь заголовки, если добавлял в них личные данные."}
        {snapshot?.model_requests_enabled
          ? " В live-режиме его содержимое отправится выбранной модели."
          : " Сейчас работает demo-режим без внешнего вызова модели."}
      </p>
      {saveError && <p className="memory-dialog-error" role="alert">Настройка не сохранена: {saveError}</p>}
      <div className="memory-confirm-actions">
        <button type="button" onClick={() => setPendingSensitiveSource(null)}>Отмена</button>
        <button type="button" className="confirm" disabled={savingSourceId === pendingSensitiveSource?.id} onClick={() => void confirmSensitiveSource()}>
          {savingSourceId === pendingSensitiveSource?.id ? "Сохраняю…" : "Включить источник"}
        </button>
      </div>
    </dialog>
    <dialog
      ref={editorDialog}
      className="memory-editor-dialog"
      aria-labelledby="memory-editor-title"
      aria-describedby="memory-editor-description"
      onCancel={(event) => { event.preventDefault(); requestCloseEditor(); }}
    >
      <span className="memory-confirm-kicker">ЛИЧНЫЙ КОНТЕКСТ · ЛОКАЛЬНЫЙ ФАЙЛ</span>
      <h2 id="memory-editor-title">
        {editingSource?.available ? "Редактировать контекст" : "Создать контекст"}
      </h2>
      <p id="memory-editor-description">
        {editingSource?.title} · <code>{editingSource?.path}</code>. Изменения сохраняются на этом компьютере.
        {snapshot?.model_requests_enabled && editingSource?.selected
          ? " Источник включён для этой области, поэтому его текст отправляется выбранной модели в следующих запросах."
          : " Сейчас этот источник не включён в запросы этой области."}
      </p>
      {editingSource?.id === "career-profile" && <details className="career-profile-guidance" open>
        <summary>Что добавить, чтобы разборы были точнее</summary>
        <ul>
          <li>Желаемая роль, уровень, город или часовой пояс, формат работы и ожидания по зарплате.</li>
          <li>Опыт по местам работы: период, задачи, твой вклад, подтверждённый результат и использованный стек.</li>
          <li>Проекты: что сделал лично, какие технологии использовал, ссылка на код или демо.</li>
          <li>Отдельно укажи, что уже применял в работе, а что пока изучаешь.</li>
        </ul>
        <p>Оставляй только факты, которые сможешь подтвердить на интервью. Не добавляй пароли, токены или чужие личные данные.</p>
      </details>}
      <label className="memory-editor-label" htmlFor="memory-editor-content">Текст источника</label>
      <textarea
        ref={editorTextarea}
        id="memory-editor-content"
        className="memory-editor-textarea"
        aria-label={`Текст источника «${editingSource?.title ?? "контекста"}»`}
        value={editText}
        disabled={savingContent}
        spellCheck
        onChange={(event) => setEditText(event.target.value)}
      />
      <div className={`memory-editor-size ${editingSource && editBytes > (editingSource.editable_limit_bytes ?? 0) ? "over-limit" : ""}`}>
        {editBytes.toLocaleString("ru")} / {(editingSource?.editable_limit_bytes ?? 0).toLocaleString("ru")} байт
      </div>
      {editError && <p className="memory-dialog-error" role="alert">{editError}</p>}
      {discardPrompt ? <div className="memory-editor-discard" role="alert">
        <p>Есть несохранённые правки. Отменить их?</p>
        <div className="memory-confirm-actions">
          <button type="button" onClick={() => setDiscardPrompt(false)}>Продолжить редактирование</button>
          <button type="button" className="confirm" onClick={discardEditorChanges}>Отменить правки</button>
        </div>
      </div> : <div className="memory-confirm-actions">
        <button type="button" onClick={requestCloseEditor} disabled={savingContent}>
          {editDirty ? "Закрыть без сохранения…" : "Закрыть"}
        </button>
        <button
          type="button"
          className="confirm"
          disabled={savingContent || revisionConflict || !editDirty || !editingSource?.content_revision || !editingSource.editable_limit_bytes || editBytes > editingSource.editable_limit_bytes}
          onClick={() => void saveContextFile()}
        >
          {savingContent ? "Сохраняю…" : "Сохранить контекст"}
        </button>
      </div>}
    </dialog>
  </section>;
}
