import { describe, expect, it } from 'vitest'
import { createDefaultFile } from './fileModel'

describe('createDefaultFile', () => {
  it('starts with a blank white sheet and no selected template or backdrop', () => {
    const file = createDefaultFile('new-board', 'Новый рисунок')

    expect(file.boardData).toEqual({})
    expect(file.currentBackgroundColor).toBe(-1)
    expect(file.backgroundImage).toBe('')
  })
})
