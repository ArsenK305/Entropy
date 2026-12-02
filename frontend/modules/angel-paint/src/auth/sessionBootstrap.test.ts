import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  AUTH_USER_ID_STORAGE_KEY,
  loadSessionBootstrap,
  SESSION_CONNECTION_ERROR,
  type SessionStorage
} from './sessionBootstrap'
import { getPaintUserScope, setPaintUserScope } from '@/store/userScope'
import { AUTH_FETCH_TIMEOUT_MS } from './fetchWithTimeout'
import { API_CONTRACT_HEADER, API_CONTRACT_MISMATCH_MESSAGE, API_CONTRACT_VERSION } from '../../../../src/api-contract'

const authenticatedSession = {
  auth_enabled: true,
  authenticated: true,
  user: { id: 'account-a', username: 'kars', is_admin: true, skills: ['angel_paint'] }
}

function sessionResponse(payload: unknown, headers: HeadersInit = {}) {
  return new Response(JSON.stringify(payload), {
    headers: { [API_CONTRACT_HEADER]: String(API_CONTRACT_VERSION), ...Object.fromEntries(new Headers(headers)) }
  })
}

function createStorage(initialUserId?: string) {
  const values = new Map<string, string>()
  if (initialUserId) values.set(AUTH_USER_ID_STORAGE_KEY, initialUserId)
  return {
    values,
    setItem: vi.fn((key: string, value: string) => values.set(key, value)),
    removeItem: vi.fn((key: string) => values.delete(key))
  } satisfies SessionStorage & { values: Map<string, string> }
}

describe('Angel Paint session bootstrap', () => {
  afterEach(() => {
    vi.useRealTimers()
    setPaintUserScope(null)
  })

  it('sets the account namespace before returning the authenticated session', async () => {
    const storage = createStorage()
    const fetcher = vi.fn(async () => sessionResponse(authenticatedSession))

    const result = await loadSessionBootstrap(fetcher, storage)

    expect(result).toEqual({ session: authenticatedSession, error: '' })
    expect(getPaintUserScope()).toBe('account-a')
    expect(storage.values.get(AUTH_USER_ID_STORAGE_KEY)).toBe('account-a')
    expect(fetcher).toHaveBeenCalledOnce()
    expect(fetcher).toHaveBeenCalledOnce()
  })

  it('returns the local scope for an unauthenticated session and clears a stale user id', async () => {
    const storage = createStorage('previous-account')
    const fetcher = async () => sessionResponse({
      auth_enabled: true,
      authenticated: false,
      user: null
    })

    const result = await loadSessionBootstrap(fetcher, storage)

    expect(result.session?.authenticated).toBe(false)
    expect(getPaintUserScope()).toBe('local')
    expect(storage.values.has(AUTH_USER_ID_STORAGE_KEY)).toBe(false)
  })

  it('fails closed on a request error without treating it as a logout', async () => {
    const storage = createStorage('previous-account')
    const fetcher = vi.fn(async () => new Response('unavailable', {
      status: 503,
      headers: { [API_CONTRACT_HEADER]: String(API_CONTRACT_VERSION) }
    }))

    const result = await loadSessionBootstrap(fetcher, storage)

    expect(result).toEqual({ session: null, error: SESSION_CONNECTION_ERROR })
    expect(getPaintUserScope()).toBe('local')
    expect(storage.values.get(AUTH_USER_ID_STORAGE_KEY)).toBe('previous-account')
  })

  it('rejects a stale backend contract before parsing the session payload', async () => {
    const storage = createStorage('previous-account')
    const cancel = vi.fn()
    const body = new ReadableStream<Uint8Array>({ cancel })
    const fetcher = vi.fn(async () => new Response(body, {
      headers: { [API_CONTRACT_HEADER]: String(API_CONTRACT_VERSION - 1) }
    }))

    const result = await loadSessionBootstrap(fetcher, storage)

    expect(result).toEqual({ session: null, error: API_CONTRACT_MISMATCH_MESSAGE })
    expect(cancel).toHaveBeenCalledOnce()
    expect(getPaintUserScope()).toBe('local')
    expect(storage.values.get(AUTH_USER_ID_STORAGE_KEY)).toBe('previous-account')
  })

  it('times out a stalled session request without clearing the last account hint', async () => {
    vi.useFakeTimers()
    const storage = createStorage('previous-account')
    const fetcher = (_input: RequestInfo | URL, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true })
    })

    const pending = loadSessionBootstrap(fetcher, storage)
    await vi.advanceTimersByTimeAsync(AUTH_FETCH_TIMEOUT_MS)

    await expect(pending).resolves.toEqual({ session: null, error: SESSION_CONNECTION_ERROR })
    expect(getPaintUserScope()).toBe('local')
    expect(storage.values.get(AUTH_USER_ID_STORAGE_KEY)).toBe('previous-account')
  })

  it('keeps the in-memory account namespace if localStorage writes are blocked', async () => {
    const storage: SessionStorage = {
      setItem: () => { throw new Error('storage blocked') },
      removeItem: () => { throw new Error('storage blocked') }
    }

    const result = await loadSessionBootstrap(
      async () => sessionResponse(authenticatedSession),
      storage
    )

    expect(result.session?.user?.id).toBe('account-a')
    expect(getPaintUserScope()).toBe('account-a')
  })

  it('rejects malformed session data instead of opening a shared local store', async () => {
    const storage = createStorage('previous-account')
    const result = await loadSessionBootstrap(
      async () => sessionResponse({ authenticated: true, user: { id: 'account-b' } }),
      storage
    )

    expect(result.session).toBeNull()
    expect(getPaintUserScope()).toBe('local')
    expect(storage.values.get(AUTH_USER_ID_STORAGE_KEY)).toBe('previous-account')
  })
})
