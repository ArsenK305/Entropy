import { fetchWithTimeout } from "./fetchWithTimeout";
import { requestAuthSessionRecheckForResponse } from "./sessionStorage";

export interface ManagedUser {
  id: string;
  username: string;
  is_admin: boolean;
  skills: string[];
}

const isManagedUser = (value: unknown): value is ManagedUser => {
  if (!value || typeof value !== "object") return false;
  const user = value as Record<string, unknown>;
  return typeof user.id === "string"
    && typeof user.username === "string"
    && typeof user.is_admin === "boolean"
    && Array.isArray(user.skills)
    && user.skills.every((skill) => typeof skill === "string");
};

const parseResponse = async (response: Response) => {
  if (typeof window !== "undefined") {
    requestAuthSessionRecheckForResponse(window, response);
  }
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const message = payload && typeof payload === "object"
      ? (payload as Record<string, unknown>).error
      : null;
    throw new Error(typeof message === "string" ? message : "Не удалось выполнить запрос.");
  }
  if (!payload || typeof payload !== "object") {
    throw new Error("Сервер вернул неверный ответ.");
  }
  return payload as Record<string, unknown>;
};

export async function listManagedUsers(signal?: AbortSignal): Promise<ManagedUser[]> {
  const response = await fetchWithTimeout(fetch, "/api/auth/users", {
    credentials: "same-origin",
    cache: "no-store",
    signal,
  });
  const payload = await parseResponse(response);
  if (!Array.isArray(payload.users) || !payload.users.every(isManagedUser)) {
    throw new Error("Сервер вернул неверный список пользователей.");
  }
  return payload.users;
}

export async function createManagedUser(
  username: string,
  password: string,
  skills: string[],
): Promise<ManagedUser> {
  const response = await fetchWithTimeout(fetch, "/api/auth/users", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password, skills }),
  });
  const payload = await parseResponse(response);
  if (!isManagedUser(payload.user)) {
    throw new Error("Сервер создал пользователя, но вернул неверные данные.");
  }
  return payload.user;
}

export async function updateManagedUserSkills(userId: string, skills: string[]): Promise<void> {
  const response = await fetchWithTimeout(fetch, `/api/auth/users/${encodeURIComponent(userId)}/skills`, {
    method: "PUT",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ skills }),
  });
  const payload = await parseResponse(response);
  if (payload.updated !== true) {
    throw new Error("Сервер не подтвердил изменение модулей.");
  }
}
