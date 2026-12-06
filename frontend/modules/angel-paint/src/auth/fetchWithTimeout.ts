import {
  API_CONTRACT_HEADER,
  API_CONTRACT_MISMATCH_MESSAGE,
  API_CONTRACT_VERSION
} from '../../../../src/api-contract'

import { isDemoPage } from '../../../../src/demo-mode'

export const AUTH_FETCH_TIMEOUT_MS = 12_000
export const FETCH_TIMEOUT_MESSAGE = 'Сервер не ответил вовремя. Попробуй ещё раз.'

export async function fetchWithTimeout(
  fetcher: typeof fetch,
  input: RequestInfo | URL,
  init: RequestInit = {}
): Promise<Response> {
  const controller = new AbortController()
  const externalSignal = init.signal
  let timedOut = false
  const timeout = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, AUTH_FETCH_TIMEOUT_MS)
  const abortFromCaller = () => controller.abort()

  if (externalSignal?.aborted) controller.abort()
  else externalSignal?.addEventListener('abort', abortFromCaller, { once: true })

  try {
    const response = isDemoPage()
      ? await (await import('../../../../src/demo/demo-api')).demoFetch(input, { ...init, signal: controller.signal })
      : await fetcher(input, { ...init, signal: controller.signal })
    if (response.headers.get(API_CONTRACT_HEADER) !== String(API_CONTRACT_VERSION)) {
      await response.body?.cancel().catch(() => undefined)
      throw new Error(API_CONTRACT_MISMATCH_MESSAGE)
    }

    const body = response.body === null ? null : await response.arrayBuffer()
    return new Response(body, {
      status: response.status,
      statusText: response.statusText,
      headers: response.headers
    })
  } catch (error) {
    if (timedOut) {
      throw new Error(FETCH_TIMEOUT_MESSAGE)
    }
    if (externalSignal?.aborted) throw new Error('Запрос отменён.')
    throw error
  } finally {
    clearTimeout(timeout)
    externalSignal?.removeEventListener('abort', abortFromCaller)
  }
}
