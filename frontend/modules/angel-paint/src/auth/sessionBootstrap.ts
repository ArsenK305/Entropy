import { setPaintUserScope } from '@/store/userScope'
import { API_CONTRACT_MISMATCH_MESSAGE } from '../../../../src/api-contract'
import { persistAuthenticatedUserId } from '../../../../src/auth/sessionStorage'
import { fetchWithTimeout } from './fetchWithTimeout'

export { AUTH_USER_ID_STORAGE_KEY } from '../../../../src/auth/sessionStorage'
export { requestAuthSessionRecheckForResponse } from '../../../../src/auth/sessionStorage'
export const SESSION_CONNECTION_ERROR = 'Не удалось связаться с Entropy. Проверь, что сервер запущен, и попробуй снова.'

export type Skill = 'chat' | 'career' | 'applications' | 'tasks' | 'memory' | 'argus' | 'miniapp' | 'angel_paint'

export interface UserInfo {
  id: string
  username: string
  is_admin: boolean
  skills: Skill[]
}

export interface SessionResponse {
  auth_enabled: boolean
  authenticated: boolean
  user: UserInfo | null
}

export interface SessionStorage {
  setItem(key: string, value: string): void
  removeItem(key: string): void
}

export interface SessionBootstrap {
  session: SessionResponse | null
  error: string
}

const knownSkills = new Set<Skill>([
  'chat', 'career', 'applications', 'tasks', 'memory', 'argus', 'miniapp', 'angel_paint'
])

const isSessionResponse = (value: unknown): value is SessionResponse => {
  if (!value || typeof value !== 'object') return false
  const session = value as Record<string, unknown>
  if (typeof session.auth_enabled !== 'boolean' || typeof session.authenticated !== 'boolean') return false
  if (session.authenticated !== (session.user !== null)) return false
  if (!session.auth_enabled && !session.authenticated) return false
  if (session.user === null) return !session.authenticated
  if (!session.user || typeof session.user !== 'object') return false

  const user = session.user as Record<string, unknown>
  return typeof user.id === 'string'
    && user.id.length > 0
    && typeof user.username === 'string'
    && typeof user.is_admin === 'boolean'
    && Array.isArray(user.skills)
    && user.skills.every((skill) => typeof skill === 'string' && knownSkills.has(skill as Skill))
}

export async function loadSessionBootstrap(
  fetcher: typeof fetch,
  storage: SessionStorage | null
): Promise<SessionBootstrap> {
  try {
    const response = await fetchWithTimeout(fetcher, '/api/auth/session', {
      credentials: 'same-origin',
      cache: 'no-store'
    })
    if (!response.ok) throw new Error('session request failed')
    const payload: unknown = await response.json()
    if (!isSessionResponse(payload)) throw new Error('invalid session response')

    const userId = payload.user?.id ?? null
    setPaintUserScope(userId)
    persistAuthenticatedUserId(storage, userId)
    return { session: payload, error: '' }
  } catch (error) {
    setPaintUserScope(null)
    return {
      session: null,
      error: error instanceof Error && error.message === API_CONTRACT_MISMATCH_MESSAGE
        ? API_CONTRACT_MISMATCH_MESSAGE
        : SESSION_CONNECTION_ERROR
    }
  }
}
