import { describe, expect, it } from 'vitest'
import { clearFabricCanvasBackground } from './canvasBackground'

describe('clearFabricCanvasBackground', () => {
  it('removes an opaque fill that would hide DOM background layers', () => {
    const canvas = { backgroundColor: '#ffffff' }

    expect(clearFabricCanvasBackground(canvas)).toBe(true)
    expect(canvas.backgroundColor).toBe('')
  })

  it('leaves an already transparent canvas unchanged', () => {
    const canvas = { backgroundColor: '' }

    expect(clearFabricCanvasBackground(canvas)).toBe(false)
    expect(canvas.backgroundColor).toBe('')
  })
})
