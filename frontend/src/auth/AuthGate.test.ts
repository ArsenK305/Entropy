import { describe, expect, it } from 'vitest'
import { canAccessModule, isAuthSession } from './AuthGate'

describe('Entropy authentication session', () => {
  it('allows admins all modules and regular users only assigned modules', () => {
    expect(canAccessModule({ id: 'admin', username: 'admin', is_admin: true, skills: [] }, 'career')).toBe(true)
    expect(canAccessModule({ id: 'paint-user', username: 'paint-user', is_admin: false, skills: ['angel_paint'] }, 'angel_paint')).toBe(true)
    expect(canAccessModule({ id: 'paint-user', username: 'paint-user', is_admin: false, skills: ['angel_paint'] }, 'career')).toBe(false)
  })

  it('accepts the local trusted session when login is disabled', () => {
    expect(isAuthSession({
      auth_enabled: false,
      authenticated: true,
      user: { id: 'local', username: 'local', is_admin: true, skills: ['chat'] }
    })).toBe(true)
  })

  it('accepts an unauthenticated login session when login is enabled', () => {
    expect(isAuthSession({ auth_enabled: true, authenticated: false, user: null })).toBe(true)
  })

  it('rejects inconsistent session data', () => {
    expect(isAuthSession({ auth_enabled: false, authenticated: false, user: null })).toBe(false)
    expect(isAuthSession({ auth_enabled: true, authenticated: true, user: null })).toBe(false)
  })
})
