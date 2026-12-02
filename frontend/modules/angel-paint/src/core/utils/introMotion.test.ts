import { describe, expect, it } from 'vitest'
import {
  getIntroCompletionHold,
  getIntroProgressDuration,
  INTRO_COMPLETION_HOLD_MS,
  INTRO_PROGRESS_DURATION_MS
} from './introMotion'

describe('intro motion preferences', () => {
  it('keeps the designed reveal duration when motion is allowed', () => {
    expect(getIntroProgressDuration(false)).toBe(INTRO_PROGRESS_DURATION_MS)
  })

  it('skips the animated reveal when reduced motion is requested', () => {
    expect(getIntroProgressDuration(true)).toBe(0)
  })

  it('keeps the completion pause only when motion is allowed', () => {
    expect(getIntroCompletionHold(false)).toBe(INTRO_COMPLETION_HOLD_MS)
    expect(getIntroCompletionHold(true)).toBe(0)
  })
})
