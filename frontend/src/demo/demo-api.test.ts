import { afterEach, describe, expect, it, vi } from "vitest";
import { createDemoApi } from "./demo-api";
import { appHref, DEMO_SCENARIO_STORAGE_KEY, isDemoPage, isDemoPath, scopedStorageKey, workspacePath } from "../demo-mode";
import { api } from "../api";
import { API_CONTRACT_HEADER, API_CONTRACT_VERSION } from "../api-contract";
import { fetchWithTimeout } from "../auth/fetchWithTimeout";
import { latestOrderEventGroup } from "../argus-utils";

const clock = () => new Date("2026-12-05T12:00:00Z");
const make = () => createDemoApi(clock);
const send = async (demo: ReturnType<typeof make>, path: string, data?: unknown, method = data === undefined ? "GET" : "POST") => {
  const response = await demo.fetch(path, { method, ...(data === undefined ? {} : { body: JSON.stringify(data) }) });
  return { status: response.status, data: await response.json(), headers: response.headers };
};
afterEach(() => vi.unstubAllGlobals());

describe("Public demo route and storage boundary", () => {
  it.each(["/demo", "/demo/", "/demo/argus", "/demo/angel-paint/app/"])("recognizes %s", (path) => expect(isDemoPath(path)).toBe(true));
  it.each(["/", "/argus", "/democracy", "/demo-other/", "/api/state?demo=1"])("does not change working mode for %s", (path) => expect(isDemoPath(path)).toBe(false));
  it("keeps navigation and keys in their own namespace without double-prefixing", () => {
    vi.stubGlobal("window", { location: { pathname: "/demo/" } });
    expect(isDemoPage()).toBe(true);
    expect(appHref("/argus#events")).toBe("/demo/argus#events");
    expect(appHref("/demo/")).toBe("/demo/");
    expect(appHref("//other.test/")).toBe("//other.test/");
    expect(workspacePath("/demo/argus")).toBe("/argus");
    expect(scopedStorageKey("entropy.auth.userId")).toBe("entropy.public-demo:entropy.auth.userId");
    expect(scopedStorageKey(scopedStorageKey("key"))).toBe(scopedStorageKey("key"));
    vi.stubGlobal("window", { location: { pathname: "/" } });
    expect(appHref("/argus")).toBe("/argus");
    expect(scopedStorageKey("entropy.auth.userId")).toBe("entropy.auth.userId");
  });
});

describe("Browser-only demo API", () => {
  it("provides synthetic state without calling the network or real authentication", async () => {
    const network = vi.fn(() => { throw new Error("Working API must never be called"); });
    vi.stubGlobal("fetch", network);
    const demo = make();
    const session = await send(demo, "/api/auth/session");
    expect(session.data.user.id).toBe("public-demo");
    expect(session.headers.get(API_CONTRACT_HEADER)).toBe(String(API_CONTRACT_VERSION));
    expect((await send(demo, "/api/state")).data.mode).toBe("local-demo");
    expect((await send(demo, "/api/career/applications")).data.applications).toHaveLength(3);
    for (const path of ["/api/auth/password", "/api/auth/users", "/api/unknown", "https://other.test/api/state", "/private/file"]) {
      expect((await send(demo, path, { password: "never-transmit" })).status).toBeGreaterThanOrEqual(400);
    }
    expect(network).not.toHaveBeenCalled();
  });
  it("isolates two visitors and validates new cards instead of inheriting another card's data", async () => {
    const first = make(), second = make();
    const created = await send(first, "/api/career/applications", { company: "Visitor one", job_title: "Python" });
    expect(created.status).toBe(201);
    expect(created.data.application.follow_up_date).toBeNull();
    expect(created.data.application.notes).toBe("");
    expect((await send(first, "/api/career/applications")).data.total_count).toBe(4);
    expect((await send(second, "/api/career/applications")).data.total_count).toBe(3);
    expect((await send(first, "/api/career/applications", { company: "" })).status).toBe(400);
  });
  it("keeps edits, action completion, draft and activity consistent across views", async () => {
    const demo = make();
    const id = (await send(demo, "/api/career/applications")).data.applications[0].id;
    const base = "/api/career/applications/" + id;
    expect((await send(demo, base, { status: "offer" }, "PATCH")).status).toBe(200);
    expect((await send(demo, base + "/activity")).data.events.at(-1).event_type).toBe("status_changed");
    expect((await send(demo, base + "/message-draft", { text: "Review before sending" })).status).toBe(200);
    expect((await send(demo, base + "/message-draft")).data.draft.text).toBe("Review before sending");
    const action = await send(demo, base + "/action-items", { title: "Review", due_date: "2026-12-05" });
    expect(action.status).toBe(201);
    expect((await send(demo, base + "/action-items/" + action.data.item.id, { status: "completed" }, "PATCH")).data.item.status).toBe("completed");
    const summary = await send(demo, "/api/career/applications/summary?as_of_date=2026-12-05");
    expect(summary.data.status_counts.offer).toBe(1);
    expect((await send(demo, base, undefined, "DELETE")).status).toBe(200);
    expect((await send(demo, base + "/message-draft")).status).toBe(404);
  });
  it("updates a bounded memory source with optimistic revision checking", async () => {
    const demo = make();
    const snapshot = await send(demo, "/api/memory?workspace=career");
    const source = snapshot.data.sources.find((item: { id: string }) => item.id === "career-profile");
    const payload = { source_id: source.id, expected_revision: source.content_revision, content: "Synthetic changed profile" };
    expect((await send(demo, "/api/memory/content", payload)).status).toBe(200);
    expect((await send(demo, "/api/memory/content", payload)).status).toBe(409);
    await send(demo, "/api/memory/preferences", { workspace: "career", source_id: "career-tracker", enabled: true });
    const fresh = await send(demo, "/api/memory?workspace=career");
    expect(fresh.data.sources.find((item: { id: string }) => item.id === "career-tracker").included).toBe(true);
    expect((await send(make(), "/api/memory?workspace=career")).data.sources.find((item: { id: string }) => item.id === "career-tracker").included).toBe(false);
  });
  it("accepts a chat once, creates a synthetic handoff, and exposes its persisted view", async () => {
    const demo = make();
    const input = { message: "Исправь код API", workspace: "general", request_id: crypto.randomUUID(), conversation_id: null };
    const accepted = await send(demo, "/api/chat", input);
    expect(accepted.status).toBe(202);
    expect((await send(demo, "/api/chat", input)).data).toEqual(accepted.data);
    expect((await send(demo, "/api/chat", { ...input, message: "Другая задача" })).status).toBe(409);
    const state = (await send(demo, "/api/state")).data;
    expect(state.turns).toHaveLength(1);
    expect(state.tasks).toHaveLength(1);
    const transcript = await send(demo, "/api/conversations/" + accepted.data.conversation_id);
    expect(transcript.data.messages).toHaveLength(2);
    expect(transcript.data.messages[1].body).toContain("модель не вызывается");
    const task = await send(demo, "/api/tasks/" + state.tasks[0].id);
    expect(task.data.events).toHaveLength(3);
    expect(task.data.task.result).toContain("файлы не изменялись");
  });
  it("makes career replies and next-action data available without external inference", async () => {
    const demo = make();
    const result = await send(demo, "/api/chat", { message: "Что делать дальше?", workspace: "career", request_id: crypto.randomUUID() });
    const transcript = await send(demo, "/api/conversations/" + result.data.conversation_id);
    expect(transcript.data.messages[1].body).toContain("Проверить черновик follow-up");
    const overview = await send(demo, "/api/career/action-items?as_of_date=2026-12-05");
    expect(overview.data.planned_count).toBe(2);
    expect(overview.data.due_count).toBe(1);
    expect(overview.data.upcoming_count).toBe(1);
  });
  it("provides a catalog and idempotent local demo order without payments", async () => {
    const demo = make();
    expect((await send(demo, "/api/miniapp/catalog")).data.products).toHaveLength(3);
    const input = { product_id: "entropy-box", request_id: crypto.randomUUID(), init_data: "" };
    expect((await send(demo, "/api/miniapp/orders", input)).data.payment.status).toBe("not_implemented");
    expect((await send(demo, "/api/miniapp/orders", input)).data.replayed).toBe(true);
    expect((await send(demo, "/api/miniapp/orders", { ...input, product_id: "career-module-candidate" })).status).toBe(409);
    const snapshot = (await send(demo, "/api/observability/events")).data;
    expect(snapshot.summary.orders_today).toBe(1);
    expect(latestOrderEventGroup(snapshot.events)?.events[0].detail).toContain("Entropy Box");
  });
  it("rejects malformed and oversized payloads and respects cancellation", async () => {
    const demo = make();
    expect((await demo.fetch("/api/chat", { method: "POST", body: "{" })).status).toBe(400);
    expect((await demo.fetch("/api/chat", { method: "POST", body: "x".repeat(512001) })).status).toBe(413);
    const controller = new AbortController();
    controller.abort();
    await expect(demo.fetch("/api/state", { signal: controller.signal })).rejects.toMatchObject({ name: "AbortError" });
  });
  it("intercepts auth transport in demo and keeps real fetcher behavior in working mode", async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ real: true }), { headers: { [API_CONTRACT_HEADER]: String(API_CONTRACT_VERSION) } }));
    vi.stubGlobal("window", { location: { pathname: "/demo/" } });
    expect((await (await fetchWithTimeout(fetcher, "/api/auth/session")).json()).user.id).toBe("public-demo");
    expect(fetcher).not.toHaveBeenCalled();
    vi.stubGlobal("window", { location: { pathname: "/" } });
    expect(await (await fetchWithTimeout(fetcher, "/api/auth/session")).json()).toEqual({ real: true });
    expect(fetcher).toHaveBeenCalledOnce();
  });
  it("keeps a scenario across page loads without reading or modifying working keys", async () => {
    const values = new Map([["entropy.auth.userId", "working-admin"]]);
    const storage = {
      getItem: vi.fn((key: string) => values.get(key) ?? null),
      setItem: (key: string, value: string) => { values.set(key, value); },
      removeItem: (key: string) => { values.delete(key); },
    };
    const first = createDemoApi(clock, storage);
    await send(first, "/api/career/applications", { company: "Browser Demo", job_title: "Preview" });
    await send(first, "/api/miniapp/orders", { product_id: "entropy-box", request_id: crypto.randomUUID() });
    const restored = createDemoApi(clock, storage);
    expect((await send(restored, "/api/career/applications")).data.applications).toHaveLength(4);
    expect((await send(restored, "/api/observability/events")).data.summary.orders_today).toBe(1);
    expect(storage.getItem.mock.calls.every(([key]) => key === DEMO_SCENARIO_STORAGE_KEY)).toBe(true);
    expect(values.get("entropy.auth.userId")).toBe("working-admin");
    values.delete(DEMO_SCENARIO_STORAGE_KEY);
    expect((await send(createDemoApi(clock, storage), "/api/career/applications")).data.applications).toHaveLength(3);
  });
  it("recovers from malformed scenario storage and continues when browser storage is denied", async () => {
    const removeItem = vi.fn();
    const broken = createDemoApi(clock, { getItem: () => '{"version":1}', setItem: vi.fn(), removeItem });
    expect((await send(broken, "/api/career/applications")).data.applications).toHaveLength(3);
    expect(removeItem).toHaveBeenCalledWith(DEMO_SCENARIO_STORAGE_KEY);
    const denied = createDemoApi(clock, {
      getItem: () => { throw new Error("Denied"); }, setItem: () => { throw new Error("Denied"); }, removeItem: vi.fn(),
    });
    expect((await send(denied, "/api/state")).status).toBe(200);
  });
  it("routes the working API client to browser data on a demo page", async () => {
    vi.stubGlobal("window", { location: { pathname: "/demo/" } });
    const network = vi.fn(() => { throw new Error("Unexpected real request"); });
    vi.stubGlobal("fetch", network);
    expect((await api.state()).mode).toBe("local-demo");
    expect(network).not.toHaveBeenCalled();
  });
});
