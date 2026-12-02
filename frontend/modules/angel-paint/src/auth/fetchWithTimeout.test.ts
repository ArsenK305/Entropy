import { afterEach, describe, expect, it, vi } from 'vitest'
import { API_CONTRACT_HEADER, API_CONTRACT_MISMATCH_MESSAGE, API_CONTRACT_VERSION } from '../../../../src/api-contract'
import {
  AUTH_FETCH_TIMEOUT_MS,
  FETCH_TIMEOUT_MESSAGE,
  fetchWithTimeout
} from './fetchWithTimeout'

const contractHeaders = { [API_CONTRACT_HEADER]: String(API_CONTRACT_VERSION) }

describe('fetchWithTimeout', () => {
  afterEach(() => vi.useRealTimers())

  it('passes request options and clears its timer after success', async () => {
    vi.useFakeTimers()
    const response = new Response('ok', { headers: contractHeaders })
    const fetcher = vi.fn(async () => response)

    const result = await fetchWithTimeout(fetcher, '/api/auth/session', {
      credentials: 'same-origin',
      cache: 'no-store'
    })

    expect(result).not.toBe(response)
    expect(result.status).toBe(200)
    await expect(result.text()).resolves.toBe('ok')
    expect(fetcher).toHaveBeenCalledWith('/api/auth/session', {
      credentials: 'same-origin',
      cache: 'no-store',
      signal: expect.any(AbortSignal)
    })
    expect(vi.getTimerCount()).toBe(0)
  })

  it('aborts a stalled request with a user-facing timeout error', async () => {
    vi.useFakeTimers()
    const fetcher: typeof fetch = vi.fn((_input, init) => new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => {
        reject(new DOMException('Aborted', 'AbortError'))
      })
    }))

    const request = fetchWithTimeout(fetcher, '/api/auth/users')
    const rejection = expect(request).rejects.toThrow(FETCH_TIMEOUT_MESSAGE)
    await vi.advanceTimersByTimeAsync(AUTH_FETCH_TIMEOUT_MS)

    await rejection
    expect(vi.getTimerCount()).toBe(0)
  })

  it('keeps the deadline active while reading the response body', async () => {
    vi.useFakeTimers()
    const fetcher: typeof fetch = vi.fn((_input, init) => Promise.resolve(new Response(
      new ReadableStream<Uint8Array>({
        start(stream) {
          init?.signal?.addEventListener('abort', () => {
            stream.error(new DOMException('Aborted', 'AbortError'))
          }, { once: true })
        }
      }),
      { headers: contractHeaders }
    )))

    const request = fetchWithTimeout(fetcher, '/api/auth/session')
    const rejection = expect(request).rejects.toThrow(FETCH_TIMEOUT_MESSAGE)
    await vi.advanceTimersByTimeAsync(AUTH_FETCH_TIMEOUT_MS)

    await rejection
    expect(vi.getTimerCount()).toBe(0)
  })

  it('preserves caller cancellation and removes its listener', async () => {
    const fetcher: typeof fetch = vi.fn((_input, init) => new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true })
    }))
    const external = new AbortController()
    const request = fetchWithTimeout(fetcher, '/api/auth/session', { signal: external.signal })
    external.abort()

    await expect(request).rejects.toThrow('Запрос отменён.')
  })

  it('rejects missing and outdated API contracts before reading the body', async () => {
    const headerSets: HeadersInit[] = [
      new Headers(),
      new Headers({ [API_CONTRACT_HEADER]: String(API_CONTRACT_VERSION - 1) })
    ]

    for (const headers of headerSets) {
      const cancel = vi.fn()
      const fetcher: typeof fetch = vi.fn(async () => new Response(
        new ReadableStream<Uint8Array>({ cancel }),
        { headers }
      ))

      await expect(fetchWithTimeout(fetcher, '/api/auth/session')).rejects.toThrow(API_CONTRACT_MISMATCH_MESSAGE)
      expect(cancel).toHaveBeenCalledOnce()
    }
  })
})
