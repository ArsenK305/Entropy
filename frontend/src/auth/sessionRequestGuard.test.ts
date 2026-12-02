import { describe, expect, it } from 'vitest'
import { SessionRequestGuard } from './sessionRequestGuard'

describe('SessionRequestGuard', () => {
  it('coalesces concurrent rechecks and ignores a stale request finishing late', () => {
    const guard = new SessionRequestGuard()
    const originalRequest = guard.begin()

    expect(guard.requestRecheck()).toBe(true)
    const recheckRequest = guard.begin()
    expect(guard.requestRecheck()).toBe(false)

    guard.finish(originalRequest)
    expect(guard.requestRecheck()).toBe(false)

    guard.finish(recheckRequest)
    expect(guard.requestRecheck()).toBe(true)
  })

  it('invalidates pending checks after an explicit login, logout, or password change', () => {
    const guard = new SessionRequestGuard()
    guard.requestRecheck()
    const staleRequest = guard.begin()

    guard.invalidate()

    expect(guard.isCurrent(staleRequest)).toBe(false)
    expect(guard.requestRecheck()).toBe(true)
  })
})
