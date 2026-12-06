import { scopedStorageKey } from "./demo-mode";

export const MAX_PENDING_CHAT_REQUESTS = 24;
export const PENDING_CHAT_REQUESTS_STORAGE_KEY = scopedStorageKey("entropy.pendingChatRequests.v1");

interface SessionStorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

const SHA256_SIGNATURE = /^sha256:[a-f0-9]{64}$/u;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/iu;

export async function createChatRequestSignature(payload: unknown, cryptoProvider: Crypto = globalThis.crypto) {
  const serialized = JSON.stringify(payload);
  try {
    const digest = await cryptoProvider.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(serialized),
    );
    const hex = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
    return `sha256:${hex}`;
  } catch {
    // The in-memory retry path still works if Web Crypto or browser storage is unavailable.
    return serialized;
  }
}

function persistPendingChatRequestIds(
  pendingRequests: Map<string, string>,
  storage?: SessionStorageLike,
) {
  if (!storage) return;
  try {
    const persistentEntries = [...pendingRequests.entries()]
      .filter(([signature, requestId]) => SHA256_SIGNATURE.test(signature) && UUID.test(requestId));
    if (persistentEntries.length) {
      storage.setItem(PENDING_CHAT_REQUESTS_STORAGE_KEY, JSON.stringify(persistentEntries));
    } else {
      storage.removeItem(PENDING_CHAT_REQUESTS_STORAGE_KEY);
    }
  } catch {
    // Session storage is optional; the in-memory retry path remains available.
  }
}

export function restorePendingChatRequestIds(
  pendingRequests: Map<string, string>,
  storage?: SessionStorageLike,
) {
  if (!storage) return;
  try {
    const serialized = storage.getItem(PENDING_CHAT_REQUESTS_STORAGE_KEY);
    if (!serialized) return;
    const entries: unknown = JSON.parse(serialized);
    if (!Array.isArray(entries)) throw new Error("Invalid pending chat request data.");
    for (const entry of entries) {
      if (
        Array.isArray(entry)
        && entry.length === 2
        && typeof entry[0] === "string"
        && SHA256_SIGNATURE.test(entry[0])
        && typeof entry[1] === "string"
        && UUID.test(entry[1])
      ) {
        pendingRequests.set(entry[0], entry[1]);
      }
    }
    while (pendingRequests.size > MAX_PENDING_CHAT_REQUESTS) {
      const oldestSignature = pendingRequests.keys().next().value;
      if (oldestSignature === undefined) break;
      pendingRequests.delete(oldestSignature);
    }
    persistPendingChatRequestIds(pendingRequests, storage);
  } catch {
    try {
      storage.removeItem(PENDING_CHAT_REQUESTS_STORAGE_KEY);
    } catch {
      // Ignore unavailable browser storage.
    }
  }
}

export function getOrCreatePendingChatRequestId(
  pendingRequests: Map<string, string>,
  signature: string,
  createId: () => string,
  storage?: SessionStorageLike,
) {
  const existingId = pendingRequests.get(signature);
  if (existingId) return existingId;

  const requestId = createId();
  pendingRequests.set(signature, requestId);
  while (pendingRequests.size > MAX_PENDING_CHAT_REQUESTS) {
    const oldestSignature = pendingRequests.keys().next().value;
    if (oldestSignature === undefined) break;
    pendingRequests.delete(oldestSignature);
  }
  persistPendingChatRequestIds(pendingRequests, storage);
  return requestId;
}

export function clearPendingChatRequestId(
  pendingRequests: Map<string, string>,
  signature: string,
  requestId: string,
  storage?: SessionStorageLike,
) {
  if (pendingRequests.get(signature) !== requestId) return;
  pendingRequests.delete(signature);
  persistPendingChatRequestIds(pendingRequests, storage);
}

export function clearPendingChatRequestIdById(
  pendingRequests: Map<string, string>,
  requestId: string,
  storage?: SessionStorageLike,
) {
  let changed = false;
  for (const [signature, pendingRequestId] of pendingRequests) {
    if (pendingRequestId === requestId) {
      pendingRequests.delete(signature);
      changed = true;
    }
  }
  if (changed) persistPendingChatRequestIds(pendingRequests, storage);
}

export function clearConfirmedChatRequestIds(
  pendingRequests: Map<string, string>,
  messages: readonly { client_request_id?: string | null }[],
  storage?: SessionStorageLike,
) {
  for (const message of messages) {
    if (message.client_request_id) {
      clearPendingChatRequestIdById(
        pendingRequests,
        message.client_request_id,
        storage,
      );
    }
  }
}
