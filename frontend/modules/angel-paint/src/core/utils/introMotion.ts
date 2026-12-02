export const INTRO_PROGRESS_DURATION_MS = 2100
export const INTRO_COMPLETION_HOLD_MS = 1100

export function getIntroProgressDuration(prefersReducedMotion: boolean): number {
  return prefersReducedMotion ? 0 : INTRO_PROGRESS_DURATION_MS
}

export function getIntroCompletionHold(prefersReducedMotion: boolean): number {
  return prefersReducedMotion ? 0 : INTRO_COMPLETION_HOLD_MS
}
