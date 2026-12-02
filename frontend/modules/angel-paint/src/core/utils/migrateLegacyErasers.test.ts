import { describe, expect, it } from 'vitest'
import { migrateLegacyErasers } from './migrateLegacyErasers'

describe('migrateLegacyErasers', () => {
  it('converts nested Fabric 5 eraser groups into clipping paths without mutating saved data', () => {
    const boardData = {
      version: '5.5.2',
      objects: [
        {
          type: 'rect',
          fill: '#f0a',
          eraser: {
            type: 'eraser',
            objects: [{ type: 'path', path: [['M', 1, 2], ['L', 3, 4]] }]
          }
        }
      ]
    }
    const original = structuredClone(boardData)

    const result = migrateLegacyErasers(boardData)
    const objects = result.boardData.objects as Array<Record<string, unknown>>

    expect(result.changed).toBe(true)
    expect(objects[0]).toEqual({
      type: 'rect',
      fill: '#f0a',
      clipPath: {
        type: 'clipping',
        objects: [{ type: 'path', path: [['M', 1, 2], ['L', 3, 4]] }]
      }
    })
    expect(boardData).toEqual(original)
  })

  it('preserves an existing clip path when adding a legacy eraser mask', () => {
    const boardData = {
      objects: [
        {
          type: 'image',
          clipPath: { type: 'circle', radius: 12 },
          eraser: { type: 'clipping', objects: [{ type: 'path', path: [] }] }
        }
      ]
    }

    const result = migrateLegacyErasers(boardData)
    const objects = result.boardData.objects as Array<Record<string, unknown>>

    expect(result.changed).toBe(true)
    expect(objects[0]).toMatchObject({
      clipPath: {
        type: 'clipping',
        objects: [
          { type: 'circle', radius: 12 },
          { type: 'path', path: [] }
        ]
      }
    })
    expect(objects[0]).not.toHaveProperty('eraser')
  })

  it('returns the original board unchanged when no legacy erasers are present', () => {
    const boardData = { objects: [{ type: 'path', path: [] }] }

    const result = migrateLegacyErasers(boardData)

    expect(result.changed).toBe(false)
    expect(result.boardData).toBe(boardData)
  })
})
