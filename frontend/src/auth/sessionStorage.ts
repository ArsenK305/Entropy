import { AUTH_REQUIRED_HEADER } from "../api-contract";
import { scopedStorageKey } from "../demo-mode";

export const AUTH_USER_ID_STORAGE_KEY = scopedStorageKey("entropy.auth.userId");
export const AUTH_SESSION_RECHECK_EVENT = scopedStorageKey("entropy.auth.session-recheck");

type UserIdStorage = Pick<Storage, "setItem" | "removeItem">;
type EventListenerTarget = Pick<EventTarget, "addEventListener" | "removeEventListener">;
type SessionRecheckEventTarget = Pick<EventTarget, "dispatchEvent">;

export function persistAuthenticatedUserId(
  storage: UserIdStorage | null,
  userId: string | null,
): void {
  try {
    if (userId) storage?.setItem(AUTH_USER_ID_STORAGE_KEY, userId);
    else storage?.removeItem(AUTH_USER_ID_STORAGE_KEY);
  } catch {
    // This browser hint scopes local Paint data; it never grants API access.
  }
}

export function subscribeToAccountSessionChanges(
  target: EventListenerTarget,
  storage: Storage | null,
  reload: () => void,
): () => void {
  if (!storage) return () => undefined;

  const handleStorage: EventListener = (event) => {
    const change = event as StorageEvent;
    if (
      change.storageArea === storage
      && (change.key === AUTH_USER_ID_STORAGE_KEY || change.key === null)
    ) {
      reload();
    }
  };

  target.addEventListener("storage", handleStorage);
  return () => target.removeEventListener("storage", handleStorage);
}

export function requestAuthSessionRecheck(target: SessionRecheckEventTarget): void {
  target.dispatchEvent(new Event(AUTH_SESSION_RECHECK_EVENT));
}

export function requestAuthSessionRecheckForResponse(
  target: SessionRecheckEventTarget,
  response: Pick<Response, "status" | "headers">,
): boolean {
  if (response.status !== 401 || response.headers?.get(AUTH_REQUIRED_HEADER) !== "true") {
    return false;
  }
  requestAuthSessionRecheck(target);
  return true;
}

export function subscribeToAuthSessionRechecks(
  target: EventListenerTarget,
  recheck: () => void,
): () => void {
  const handleRecheck: EventListener = () => recheck();
  target.addEventListener(AUTH_SESSION_RECHECK_EVENT, handleRecheck);
  return () => target.removeEventListener(AUTH_SESSION_RECHECK_EVENT, handleRecheck);
}
