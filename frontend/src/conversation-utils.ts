import type { ChatMessage, Conversation } from "./api";

export const CAREER_CONVERSATION_PREFIX = "entropy-career-";

export function isCareerConversationId(id: string) {
  return id === "entropy-career-workspace" || id.startsWith(CAREER_CONVERSATION_PREFIX);
}

export function formatConversationTime(value?: string) {
  if (!value) return "только что";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "время неизвестно";
  return new Intl.DateTimeFormat("ru", { hour: "2-digit", minute: "2-digit" }).format(date);
}

export function conversationTitle(conversation?: Conversation | null) {
  const title = String(conversation?.title || "").trim();
  const generic = /^(оцени|разбери|проанализируй|помоги|напиши|расскажи|что ты думаешь|вот вакансия)(?=$|[^\p{L}\p{N}_])/iu.test(title);
  if (title && title.length <= 42 && !generic && title !== "Поиск работы" && title !== "Разбор вакансии") return title;

  const career = Boolean(conversation && isCareerConversationId(conversation.id));
  const timestamp = conversation?.created_at || conversation?.updated_at;
  if (!timestamp) return career ? "Сохранённый разбор" : "Сохранённый диалог";

  const date = new Date(timestamp);
  if (!Number.isFinite(date.getTime())) return career ? "Сохранённый разбор" : "Сохранённый диалог";
  const stamp = new Intl.DateTimeFormat("ru", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
  return `${career ? "Разбор" : "Диалог"} · ${stamp}`;
}

export function mergeConversationMessages(existing: ChatMessage[], incoming: ChatMessage[]) {
  const messages = new Map(existing.map((message) => [message.id, message]));
  incoming.forEach((message) => messages.set(message.id, message));
  return [...messages.values()].sort((left, right) =>
    (left.created_at || "").localeCompare(right.created_at || ""),
  );
}
