import { describe, expect, it, vi } from "vitest";
import { AUTH_REQUIRED_HEADER } from "../api-contract";
import {
  AUTH_SESSION_RECHECK_EVENT,
  AUTH_USER_ID_STORAGE_KEY,
  persistAuthenticatedUserId,
  requestAuthSessionRecheck,
  requestAuthSessionRecheckForResponse,
  subscribeToAuthSessionRechecks,
  subscribeToAccountSessionChanges,
} from "./sessionStorage";

const storageEvent = (key: string | null, storageArea: Storage) => Object.assign(
  new Event("storage"),
  { key, storageArea },
);

describe("account session storage sync", () => {
  it("persists the current user ID and clears it after logout", () => {
    const values = new Map<string, string>();
    const storage = {
      setItem: vi.fn((key: string, value: string) => values.set(key, value)),
      removeItem: vi.fn((key: string) => values.delete(key)),
    };

    persistAuthenticatedUserId(storage, "account-a");
    expect(values.get(AUTH_USER_ID_STORAGE_KEY)).toBe("account-a");

    persistAuthenticatedUserId(storage, null);
    expect(values.has(AUTH_USER_ID_STORAGE_KEY)).toBe(false);
  });

  it("reloads other tabs when the account changes or local storage is cleared", () => {
    const target = new EventTarget();
    const localStorage = {} as Storage;
    const reload = vi.fn();
    subscribeToAccountSessionChanges(target, localStorage, reload);

    target.dispatchEvent(storageEvent(AUTH_USER_ID_STORAGE_KEY, localStorage));
    target.dispatchEvent(storageEvent(null, localStorage));

    expect(reload).toHaveBeenCalledTimes(2);
  });

  it("ignores unrelated keys and changes from a different storage area", () => {
    const target = new EventTarget();
    const localStorage = {} as Storage;
    const sessionStorage = {} as Storage;
    const reload = vi.fn();
    subscribeToAccountSessionChanges(target, localStorage, reload);

    target.dispatchEvent(storageEvent("unrelated", localStorage));
    target.dispatchEvent(storageEvent(AUTH_USER_ID_STORAGE_KEY, sessionStorage));

    expect(reload).not.toHaveBeenCalled();
  });

  it("removes the listener when the subscriber is disposed", () => {
    const target = new EventTarget();
    const localStorage = {} as Storage;
    const reload = vi.fn();
    const unsubscribe = subscribeToAccountSessionChanges(target, localStorage, reload);

    unsubscribe();
    target.dispatchEvent(storageEvent(AUTH_USER_ID_STORAGE_KEY, localStorage));

    expect(reload).not.toHaveBeenCalled();
  });

  it("requests a session recheck and removes the listener when disposed", () => {
    const target = new EventTarget();
    const recheck = vi.fn();
    const unsubscribe = subscribeToAuthSessionRechecks(target, recheck);

    requestAuthSessionRecheck(target);
    expect(recheck).toHaveBeenCalledTimes(1);

    unsubscribe();
    target.dispatchEvent(new Event(AUTH_SESSION_RECHECK_EVENT));
    expect(recheck).toHaveBeenCalledTimes(1);
  });

  it("rechecks only for a marked Entropy authentication 401", () => {
    const target = new EventTarget();
    const recheck = vi.fn();
    const unsubscribe = subscribeToAuthSessionRechecks(target, recheck);
    const response = (status: number, marker: string | null) => ({
      status,
      headers: { get: (name: string) => name === AUTH_REQUIRED_HEADER ? marker : null },
    }) as unknown as Response;

    expect(requestAuthSessionRecheckForResponse(target, response(401, "true"))).toBe(true);
    expect(requestAuthSessionRecheckForResponse(target, response(401, null))).toBe(false);
    expect(requestAuthSessionRecheckForResponse(target, response(403, "true"))).toBe(false);
    expect(recheck).toHaveBeenCalledTimes(1);

    unsubscribe();
  });
});
