import { afterEach, describe, expect, it, vi } from "vitest";
import { API_CONTRACT_HEADER, API_CONTRACT_VERSION } from "../api-contract";
import {
  createManagedUser,
  listManagedUsers,
  updateManagedUserSkills,
} from "./user-management-api";

const response = (payload: unknown, status = 200) => new Response(JSON.stringify(payload), {
  status,
  headers: {
    "Content-Type": "application/json",
    [API_CONTRACT_HEADER]: String(API_CONTRACT_VERSION),
  },
});

afterEach(() => vi.unstubAllGlobals());

describe("user-management API", () => {
  it("loads only a validated user list without caching", async () => {
    const fetchMock = vi.fn().mockResolvedValue(response({
      users: [{ id: "user-1", username: "angie", is_admin: false, skills: ["angel_paint"] }],
    }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(listManagedUsers()).resolves.toEqual([
      { id: "user-1", username: "angie", is_admin: false, skills: ["angel_paint"] },
    ]);
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/users", expect.objectContaining({
      cache: "no-store",
      credentials: "same-origin",
    }));
  });

  it("rejects malformed users instead of rendering untrusted response data", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response({ users: [{ username: "broken" }] })));

    await expect(listManagedUsers()).rejects.toThrow("неверный список пользователей");
  });

  it("creates an account with only the explicitly selected module", async () => {
    const fetchMock = vi.fn().mockResolvedValue(response({
      user: { id: "user-1", username: "angie", is_admin: false, skills: ["angel_paint"] },
    }, 201));
    vi.stubGlobal("fetch", fetchMock);

    await createManagedUser("angie", "long-enough-password", ["angel_paint"]);

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({
      username: "angie",
      password: "long-enough-password",
      skills: ["angel_paint"],
    });
  });

  it("shows the safe API error when a module is not released", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response({
      error: "Этот модуль пока нельзя подключить отдельному аккаунту.",
    }, 400)));

    await expect(updateManagedUserSkills("user-1", ["career"]))
      .rejects.toThrow("Этот модуль пока нельзя подключить отдельному аккаунту.");
  });
});
