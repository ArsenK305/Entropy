import { useEffect, useRef, useState } from "react";
import type { ChatMessage, Conversation, Role, Workspace } from "./api";
import RichText from "./RichText";
import { accessibleActionName } from "./accessibility";
import { copyTextToClipboard } from "./clipboard";
import { conversationTitle, formatConversationTime } from "./conversation-utils";

export const MIN_OUTPUT_TOKENS = 300;

export type AgentId = "entropy" | "veltrics" | "ophira" | "psyche";
interface AgentProfile {
  name: string;
  description: string;
  demoStatus: string;
  liveStatus: string;
  action?: "chat" | "tasks";
}

export const agentProfiles: Record<AgentId, AgentProfile> = {
  entropy: {
    name: "Entropy",
    description: "Ведёт диалог, помогает с планом и решает, передавать ли технический запрос Veltrics. Не открывает вакансии по ссылкам и не совершает внешние действия.",
    demoStatus: "В демо ответ синтетический.",
    liveStatus: "Отвечает выбранная модель API; запросы могут расходовать лимит.",
    action: "chat",
  },
  veltrics: {
    name: "Veltrics",
    description: "Получает ограниченную задачу и выбранный текстовый контекст. Не имеет прямого доступа к диску, не запускает команды и не меняет файлы автоматически.",
    demoStatus: "В демо handoff и результат синтетические.",
    liveStatus: "Live-модель формирует текстовый результат без доступа к репозиторию.",
    action: "tasks",
  },
  ophira: {
    name: "Ophira",
    description: "Исследовательский агент пока не подключён к рабочему сценарию. Карточка показывает направление команды, а не доступную функцию.",
    demoStatus: "Пока не подключён.",
    liveStatus: "Пока не подключён.",
  },
  psyche: {
    name: "Psyche",
    description: "Проверяет текстовый результат Veltrics относительно запроса и плана. Такая проверка сама по себе не запускает код и не подтверждает, что изменения работают.",
    demoStatus: "В демо review синтетический.",
    liveStatus: "Live-модель проверяет текстовое предложение, но не выполняет тесты.",
    action: "tasks",
  },
};

export function ConversationHistoryPanel({
  workspace,
  conversations,
  activeId,
  canLoadMore,
  loading,
  disabled,
  error,
  onSelect,
  onLoadMore,
}: {
  workspace: Workspace;
  conversations: Conversation[];
  activeId: string | null;
  canLoadMore: boolean;
  loading: boolean;
  disabled: boolean;
  error: string | null;
  onSelect: (conversation: Conversation) => void;
  onLoadMore: () => void;
}) {
  const career = workspace === "career";
  return <>
    <nav className="conversation-list" aria-label={career ? "История разборов вакансий" : "История диалогов"}>
      {conversations.length ? conversations.map((item) => <button key={item.id} className={`conversation-item ${item.id === activeId ? "active" : ""}`} type="button" aria-current={item.id === activeId ? "page" : undefined} title={item.title} onClick={() => onSelect(item)}><span className="conversation-item-title">{conversationTitle(item)}</span><span className="conversation-item-date">{formatConversationTime(item.updated_at)}</span></button>) : <div className="conversation-empty">{career ? "Сохранённые разборы появятся здесь" : "Сохранённые диалоги появятся здесь"}</div>}
    </nav>
    {canLoadMore && <button className="history-more" type="button" disabled={disabled} aria-busy={loading} onClick={onLoadMore}>{loading ? "Загружаю…" : "Показать более ранние"}</button>}
    {error && <p className="history-error" role="alert">{error}</p>}
  </>;
}

export function Agent({
  id,
  initials,
  subtitle,
  type,
  dim = false,
  stateText,
  selected,
  onClick,
}: {
  id: AgentId;
  initials: string;
  subtitle: string;
  type: string;
  dim?: boolean;
  stateText?: string;
  selected: boolean;
  onClick: () => void;
}) {
  const { name } = agentProfiles[id];
  const stateClass = stateText?.toLowerCase() === "demo" ? "state-demo" : "state-api";
  const statusText = stateText || (dim ? "Пока не подключён" : "Статус не указан");
  const accessibleName = accessibleActionName(`Показать информацию об агенте ${name}`, name, subtitle, statusText);
  return <button id={`agent-${id}`} className={`agent-row ${dim ? "dimmed" : ""} ${selected ? "selected" : ""}`} type="button" aria-expanded={selected} aria-controls={selected ? "agent-detail-panel" : undefined} aria-label={accessibleName} onClick={onClick}><span className={`agent-avatar ${type}`}>{initials}</span><span className="agent-name">{name}<small>{subtitle}</small></span>{stateText ? <span className={`agent-state ${stateClass}`}>{stateText}</span> : dim ? <span className="soon">позже</span> : <span className={`presence ${name === "Veltrics" ? "idle" : ""}`} />}</button>;
}

export function TokenControl({
  role,
  cap,
  value,
  onChange,
}: {
  role: Role;
  cap: number;
  value: number;
  onChange: (role: Role, value: number) => void;
}) {
  const [draft, setDraft] = useState(String(value));
  useEffect(() => setDraft(String(value)), [value]);
  const min = Math.min(MIN_OUTPUT_TOKENS, cap);
  const position = cap <= min ? 1000 : Math.round(Math.log(value / min) / Math.log(cap / min) * 1000);
  const fromPosition = (n: number) => cap <= min ? cap : Math.round(min * (cap / min) ** (n / 1000));
  const roleLabel = role === "entropy" ? "Entropy · ответ" : role === "veltrics" ? "Veltrics · ответ" : "Psyche · review";
  return <div className="token-setting-row"><label htmlFor={`${role}-token-limit`}>{roleLabel}</label><div className="token-setting-control"><input id={`${role}-token-limit`} type="number" min={min} max={cap} value={draft} onChange={(event) => setDraft(event.target.value)} onBlur={() => { const parsed = Number(draft); if (draft.trim() && Number.isFinite(parsed)) onChange(role, parsed); else setDraft(String(value)); }} /><input className="token-slider" type="range" min="0" max="1000" value={position} aria-label={`Лимит ответа ${role}`} onChange={(event) => onChange(role, fromPosition(Number(event.target.value)))} /></div></div>;
}

export function Message({ message }: { message: ChatMessage }) {
  const [copyStatus, setCopyStatus] = useState("");
  const contentRef = useRef<HTMLDivElement>(null);
  const copyTimerRef = useRef<number | null>(null);
  const user = message.speaker === "Kars";
  const initials = message.speaker === "Entropy" ? "E" : message.speaker === "Veltrics" ? "V" : message.speaker === "Psyche" ? "Ψ" : "A";
  const speakerClass = message.speaker === "Veltrics" ? "veltrics" : message.speaker === "Psyche" ? "psyche" : "";
  useEffect(() => () => { if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current); }, []);
  const copyMessage = async () => {
    try {
      await copyTextToClipboard(contentRef.current?.innerText || message.body);
      setCopyStatus("Скопировано");
    } catch {
      setCopyStatus("Не удалось скопировать");
    }
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => setCopyStatus(""), 1800);
  };
  return <article className={`message ${user ? "user" : "agent"} ${speakerClass}`}>{!user && <div className="message-avatar">{initials}</div>}<div><div className="message-meta"><span>{user ? "Kars" : message.speaker}</span>{!user && <><button className="message-copy" type="button" onClick={() => void copyMessage()} aria-label={`Скопировать ответ ${message.speaker}`} title={`Скопировать ответ ${message.speaker}`}>Копировать</button><span className="message-copy-status" role="status" aria-live="polite">{copyStatus}</span></>}</div><div className="message-content" ref={contentRef}><RichText text={message.body} /></div></div>{user && <div className="message-avatar kars">K</div>}</article>;
}

export function CopyableCommand({ label, command }: { label: string; command: string }) {
  const [copyState, setCopyState] = useState<"idle" | "copied" | "error">("idle");
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => () => {
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
  }, []);

  const copyCommand = async () => {
    try {
      await copyTextToClipboard(command);
      setCopyState("copied");
    } catch {
      setCopyState("error");
    }
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => setCopyState("idle"), 1800);
  };

  return <>
    <div className="workspace-help-command-row">
      <code className="workspace-help-command">{command}</code>
      <button type="button" className="workspace-help-command-copy" onClick={() => void copyCommand()} aria-label={`Скопировать ${label}`}>
        {copyState === "copied" ? "Скопировано" : "Копировать"}
      </button>
    </div>
    {copyState === "error" && <small className="workspace-help-command-error">Не удалось скопировать. Выдели команду и нажми Ctrl+C.</small>}
    <span className="sr-only" role="status" aria-live="polite">{copyState === "copied" ? "Команда скопирована." : copyState === "error" ? "Не удалось скопировать команду." : ""}</span>
  </>;
}

export function GeneralWelcome({ onSelect }: { onSelect: (prompt: string) => void }) {
  return <div className="welcome"><div className="orb-wrap"><div className="orb-halo" /><div className="orb"><div className="orb-core" /><i /><i /><i /></div><span className="orb-label">E / 01</span></div><div className="eyebrow"><span className="eyebrow-line" /> YOUR PERSONAL AI WORKSPACE <span className="eyebrow-line" /></div><h1>Думай о цели.<br /><span>Entropy разберётся с путём.</span></h1><p className="welcome-copy">Ты говоришь с Entropy. План, ход работы, результат и проверка появятся прямо в диалоге.</p><div className="suggestions"><button type="button" className="suggestion" onClick={() => onSelect("Помоги спланировать первую версию Entropy и выдели подзадачу для Veltrics.")}><span className="suggestion-icon violet">✳</span><span><b>Спланировать Entropy</b><small>Разложить идею на шаги</small></span><span className="arrow">↗</span></button><button type="button" className="suggestion" onClick={() => onSelect("Изучи структуру проекта и предложи следующий небольшой шаг для разработки.")}><span className="suggestion-icon blue">⌘</span><span><b>Продвинуть проект</b><small>Найти следующий шаг</small></span><span className="arrow">↗</span></button></div></div>;
}

interface CareerWelcomeProps {
  onSelect: (prompt: string) => void;
  onOpenTracker: () => void;
  onEditProfile: () => void;
  onOpenMemory: () => void;
}

export function CareerWelcome({
  onSelect,
  onOpenTracker,
  onEditProfile,
  onOpenMemory,
}: CareerWelcomeProps) {
  return (
    <div className="welcome career-welcome">
      <div className="eyebrow">
        <span className="eyebrow-line" /> CAREER WORKSPACE <span className="eyebrow-line" />
      </div>
      <h1>
        Поиск работы —<br />
        <span>по шагам.</span>
      </h1>
      <p className="welcome-copy">
        Вставь описание вакансии — Entropy сопоставит требования с твоим опытом,
        отметит пробелы и подготовит черновик отклика на основе подтверждённых фактов.
      </p>
      <button
        className="career-profile-shortcut"
        type="button"
        onClick={onEditProfile}
      >
        <span>
          <b>Настроить карьерный профиль</b>
          <small>Опыт, навыки и проекты для более точных разборов</small>
        </span>
        <span aria-hidden="true">↗</span>
      </button>
      <p className="career-note">
        В live-режиме профиль и вакансия передаются выбранной модели через API. Если
        отправишь только ссылку, Entropy попросит вставить текст. Отклики за тебя не
        отправляются.
      </p>
      <div className="career-quick-starts">
        <button
          type="button"
          onClick={() => onSelect(
            "Вакансия: Backend-разработчик. Требования: Python, FastAPI, PostgreSQL. "
            + "Составь краткий разбор: совпадения, возможные пробелы и честный черновик "
            + "отклика на основе моего профиля.",
          )}
        >
          <b>Разобрать вакансию</b>
          <small>Python · FastAPI · PostgreSQL</small>
          <span aria-hidden="true">↗</span>
        </button>
        <button
          type="button"
          onClick={() => onSelect(
            "Что делать дальше по моему карьерному плану? Покажи ближайшее действие, "
            + "компанию и срок. Если свежего снимка трекера нет, подскажи, как его включить.",
          )}
        >
          <b>Что делать дальше?</b>
          <small>Приоритеты из моего карьерного плана</small>
          <span aria-hidden="true">↗</span>
        </button>
      </div>
      <button className="career-tracker-shortcut" type="button" onClick={onOpenMemory}>
        Выбрать контекст плана <span aria-hidden="true">↗</span>
      </button>
      <button
        className="career-tracker-shortcut"
        type="button"
        onClick={onOpenTracker}
      >
        Открыть мой трекер откликов <span aria-hidden="true">→</span>
      </button>
    </div>
  );
}
