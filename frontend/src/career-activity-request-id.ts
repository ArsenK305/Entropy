import type { CareerActivityType } from "./api";
import { scopedStorageKey } from "./demo-mode";

export const MAX_PENDING_CAREER_ACTIVITY_REQUESTS = 24;
export const PENDING_CAREER_ACTIVITY_REQUESTS_STORAGE_KEY = scopedStorageKey("entropy.pendingCareerActivityRequests.v1");

interface SessionStorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

const SHA256_SIGNATURE = /^sha256:[a-f0-9]{64}$/u;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/iu;

export async function createCareerActivitySignature(
  applicationId: string,
  activityType: CareerActivityType,
  note: string,
  cryptoProvider: Crypto = globalThis.crypto,
) {
  const serialized = JSON.stringify([applicationId, activityType, note.trim()]);
  try {
    const digest = await cryptoProvider.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(serialized),
    );
    const hex = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
    return `sha256:${hex}`;
  } catch {
    // Keep an in-memory retry path when Web Crypto is unavailable; never persist the note.
    return serialized;
  }
}

function persistPendingCareerActivityRequestIds(
  pendingRequests: Map<string, string>,
  storage?: SessionStorageLike,
) {
  if (!storage) return;
  try {
    const persistentEntries = [...pendingRequests.entries()]
      .filter(([signature, requestId]) => SHA256_SIGNATURE.test(signature) && UUID.test(requestId));
    if (persistentEntries.length) {
      storage.setItem(PENDING_CAREER_ACTIVITY_REQUESTS_STORAGE_KEY, JSON.stringify(persistentEntries));
    } else {
      storage.removeItem(PENDING_CAREER_ACTIVITY_REQUESTS_STORAGE_KEY);
    }
  } catch {
    // Session storage is optional; the in-memory retry path remains available.
  }
}

export function restorePendingCareerActivityRequestIds(
  pendingRequests: Map<string, string>,
  storage?: SessionStorageLike,
) {
  if (!storage) return;
  try {
    const serialized = storage.getItem(PENDING_CAREER_ACTIVITY_REQUESTS_STORAGE_KEY);
    if (!serialized) return;
    const entries: unknown = JSON.parse(serialized);
    if (!Array.isArray(entries)) throw new Error("Invalid pending career activity request data.");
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
    while (pendingRequests.size > MAX_PENDING_CAREER_ACTIVITY_REQUESTS) {
      const oldestSignature = pendingRequests.keys().next().value;
      if (oldestSignature === undefined) break;
      pendingRequests.delete(oldestSignature);
    }
    persistPendingCareerActivityRequestIds(pendingRequests, storage);
  } catch {
    try {
      storage.removeItem(PENDING_CAREER_ACTIVITY_REQUESTS_STORAGE_KEY);
    } catch {
      // Ignore unavailable browser storage.
    }
  }
}

export function getOrCreatePendingCareerActivityRequestId(
  pendingRequests: Map<string, string>,
  signature: string,
  createId: () => string,
  storage?: SessionStorageLike,
) {
  const existingId = pendingRequests.get(signature);
  if (existingId) return existingId;

  const requestId = createId();
  pendingRequests.set(signature, requestId);
  while (pendingRequests.size > MAX_PENDING_CAREER_ACTIVITY_REQUESTS) {
    const oldestSignature = pendingRequests.keys().next().value;
    if (oldestSignature === undefined) break;
    pendingRequests.delete(oldestSignature);
  }
  persistPendingCareerActivityRequestIds(pendingRequests, storage);
  return requestId;
}

export function clearPendingCareerActivityRequestId(
  pendingRequests: Map<string, string>,
  signature: string,
  requestId: string,
  storage?: SessionStorageLike,
) {
  if (pendingRequests.get(signature) !== requestId) return;
  pendingRequests.delete(signature);
  persistPendingCareerActivityRequestIds(pendingRequests, storage);
}
