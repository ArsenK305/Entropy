import {
  API_CONTRACT_HEADER,
  API_CONTRACT_MISMATCH_MESSAGE,
  API_CONTRACT_VERSION,
} from "../api-contract";

import { isDemoPage } from "../demo-mode";

const REQUEST_TIMEOUT_MS = 12_000;

export async function fetchWithTimeout(
  fetcher: typeof fetch,
  input: RequestInfo | URL,
  init: RequestInit = {},
  timeoutMs = REQUEST_TIMEOUT_MS,
): Promise<Response> {
  const controller = new AbortController();
  const externalSignal = init.signal;
  let timedOut = false;
  const timeoutLabel = timeoutMs % 1_000 === 0 ? `${timeoutMs / 1_000} с` : `${timeoutMs} мс`;
  const timeout = globalThis.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const abortFromCaller = () => controller.abort();

  if (externalSignal?.aborted) controller.abort();
  else externalSignal?.addEventListener("abort", abortFromCaller, { once: true });

  try {
    const response = isDemoPage()
      ? await (await import("../demo/demo-api")).demoFetch(input, { ...init, signal: controller.signal })
      : await fetcher(input, { ...init, signal: controller.signal });
    if (response.headers.get(API_CONTRACT_HEADER) !== String(API_CONTRACT_VERSION)) {
      await response.body?.cancel().catch(() => undefined);
      throw new Error(API_CONTRACT_MISMATCH_MESSAGE);
    }
    const body = response.body === null ? null : await response.arrayBuffer();
    return new Response(body, {
      status: response.status,
      statusText: response.statusText,
      headers: response.headers,
    });
  } catch (error) {
    if (timedOut) throw new Error(`Entropy не ответил за ${timeoutLabel}. Проверь подключение и попробуй снова.`);
    if (externalSignal?.aborted) throw new Error("Запрос отменён.");
    throw error;
  } finally {
    globalThis.clearTimeout(timeout);
    externalSignal?.removeEventListener("abort", abortFromCaller);
  }
}
