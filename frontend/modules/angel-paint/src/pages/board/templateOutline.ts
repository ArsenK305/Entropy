import { DRAWINGS } from '../../drawings'

const DRAWING_PATH_PREFIX = '/angel-paint/drawings/'
const BUILT_IN_OUTLINES = new Set([
  ...DRAWINGS.map(({ outline }) => outline),
  // The earlier catalog referenced this source before transparent variants existed.
  'her-outline.png'
])

export function isBuiltInTemplateOutline(source?: string, origin = 'https://entropy.local'): boolean {
  if (!source) return false

  try {
    const url = new URL(source, origin)
    if (url.origin !== origin || !url.pathname.startsWith(DRAWING_PATH_PREFIX)) return false
    return BUILT_IN_OUTLINES.has(url.pathname.slice(DRAWING_PATH_PREFIX.length))
  } catch {
    return false
  }
}

export function shouldClearTemplateBackground(
  previousOutline: object | null,
  savedBackground: unknown,
  origin = 'https://entropy.local'
): boolean {
  const source = getBackgroundSource(savedBackground)
  return (previousOutline !== null && savedBackground === previousOutline)
    || isBuiltInTemplateOutline(source, origin)
}

function getBackgroundSource(background: unknown): string | undefined {
  if (typeof background === 'string') return background
  if (
    typeof background === 'object'
    && background !== null
    && 'getSrc' in background
    && typeof background.getSrc === 'function'
  ) {
    return background.getSrc()
  }
  return undefined
}
