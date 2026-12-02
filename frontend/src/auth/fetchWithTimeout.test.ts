import { afterEach, describe, expect, it, vi } from "vitest";
import { API_CONTRACT_HEADER, API_CONTRACT_VERSION } from "../api-contract";
import { fetchWithTimeout } from "./fetchWithTimeout";

afterEach(() => vi.useRealTimers());

describe("fetchWithTimeout", () => {
  it("forwards request options and clears its timeout after success", async () => {
    vi.useFakeTimers();
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", {
      status: 200,
      headers: { [API_CONTRACT_HEADER]: String(API_CONTRACT_VERSION) },
    }));
    const external = new AbortController();

    const response = await fetchWithTimeout(fetcher, "/api/auth/users", {
      credentials: "same-origin",
      signal: external.signal,
    });

    expect(fetcher).toHaveBeenCalledWith("/api/auth/users", expect.objectContaining({
      credentials: "same-origin",
      signal: expect.any(AbortSignal),
    }));
    await expect(response.json()).resolves.toEqual({});
    await vi.advanceTimersByTimeAsync(12_000);
    expect(external.signal.aborted).toBe(false);
  });

  it("turns its deadline into a clear timeout error", async () => {
    vi.useFakeTimers();
    const fetcher = vi.fn((_input: RequestInfo | URL, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true });
    }));

    const request = fetchWithTimeout(fetcher, "/api/auth/users", {}, 50);
    const outcome = expect(request).rejects.toThrow("Entropy не ответил за 50 мс");
    await vi.advanceTimersByTimeAsync(50);

    await outcome;
  });

  it("keeps the deadline active while reading a response body", async () => {
    vi.useFakeTimers();
    const fetcher = vi.fn((_input: RequestInfo | URL, init?: RequestInit) => Promise.resolve(new Response(
      new ReadableStream<Uint8Array>({
        start(stream) {
          init?.signal?.addEventListener("abort", () => {
            stream.error(new DOMException("Aborted", "AbortError"));
          }, { once: true });
        },
      }),
      { status: 200, headers: { [API_CONTRACT_HEADER]: String(API_CONTRACT_VERSION) } },
    )));

    const request = fetchWithTimeout(fetcher, "/api/auth/users", {}, 50);
    const outcome = expect(request).rejects.toThrow("Entropy не ответил за 50 мс");
    await vi.advanceTimersByTimeAsync(50);

    await outcome;
  });

  it("preserves caller cancellation, such as closing the dialog", async () => {
    const fetcher = vi.fn((_input: RequestInfo | URL, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true });
    }));
    const external = new AbortController();

    const request = fetchWithTimeout(fetcher, "/api/auth/users", { signal: external.signal });
    external.abort();

    await expect(request).rejects.toThrow("Запрос отменён");
  });

  it("rejects responses from a stale backend before reading their payload", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));

    await expect(fetchWithTimeout(fetcher, "/api/auth/session"))
      .rejects.toThrow("несовместимую версию API");
  });
});
