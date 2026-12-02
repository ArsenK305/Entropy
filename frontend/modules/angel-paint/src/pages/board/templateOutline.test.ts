import { describe, expect, it } from 'vitest'
import { isBuiltInTemplateOutline, shouldClearTemplateBackground } from './templateOutline'

describe('isBuiltInTemplateOutline', () => {
  it('recognizes same-origin and absolute template outline URLs', () => {
    expect(isBuiltInTemplateOutline('/angel-paint/drawings/tabby-cat-outline.png', 'https://entropy.example')).toBe(true)
    expect(isBuiltInTemplateOutline('https://entropy.example/angel-paint/drawings/happy-daisy-outline.png', 'https://entropy.example')).toBe(true)
    expect(isBuiltInTemplateOutline('/angel-paint/drawings/her-outline-transparent.png', 'https://entropy.example')).toBe(true)
    expect(isBuiltInTemplateOutline('/angel-paint/drawings/her-outline.png', 'https://entropy.example')).toBe(true)
  })

  it('keeps ordinary images and unrelated files as saved backgrounds', () => {
    expect(isBuiltInTemplateOutline('/angel-paint/drawings/tabby-cat.png', 'https://entropy.example')).toBe(false)
    expect(isBuiltInTemplateOutline('/angel-paint/drawings/unlisted-outline.png', 'https://entropy.example')).toBe(false)
    expect(isBuiltInTemplateOutline('/uploads/user-outline.png', 'https://entropy.example')).toBe(false)
    expect(isBuiltInTemplateOutline('https://other.example/angel-paint/drawings/tabby-cat-outline.png', 'https://entropy.example')).toBe(false)
    expect(isBuiltInTemplateOutline(undefined)).toBe(false)
  })
})

describe('shouldClearTemplateBackground', () => {
  const origin = 'https://entropy.example'

  it('clears the active contour by object identity', () => {
    const activeOutline = { getSrc: () => 'data:image/png;base64,outline' }
    expect(shouldClearTemplateBackground(activeOutline, activeOutline, origin)).toBe(true)
  })

  it('clears a built-in contour restored from a saved board', () => {
    const restoredOutline = { getSrc: () => '/angel-paint/drawings/tabby-cat-outline.png' }
    expect(shouldClearTemplateBackground(null, restoredOutline, origin)).toBe(true)
  })

  it('preserves user images and unrelated saved backgrounds', () => {
    const uploadedImage = { getSrc: () => 'blob:https://entropy.example/user-image' }
    expect(shouldClearTemplateBackground(null, uploadedImage, origin)).toBe(false)
    expect(shouldClearTemplateBackground(null, '/uploads/my-background.png', origin)).toBe(false)
    expect(shouldClearTemplateBackground(null, undefined, origin)).toBe(false)
  })

  it('does not clear a similarly named contour from another origin', () => {
    expect(shouldClearTemplateBackground(
      null,
      'https://other.example/angel-paint/drawings/tabby-cat-outline.png',
      origin
    )).toBe(false)
  })
})
