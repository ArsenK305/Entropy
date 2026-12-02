import { afterEach, describe, expect, it, vi } from 'vitest'
import type * as fabric from 'fabric'
import { loadThumbnailBoard } from './loadBoard'

describe('loadThumbnailBoard', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('awaits Fabric loading without treating the reviver as a completion callback', async () => {
    const boardData = { objects: [] }
    const loadFromJSON = vi.fn().mockResolvedValue({})

    await expect(
      loadThumbnailBoard(
        { loadFromJSON } as unknown as Pick<fabric.StaticCanvas, 'loadFromJSON'>,
        boardData
      )
    ).resolves.toBeUndefined()

    expect(loadFromJSON).toHaveBeenCalledTimes(1)
    expect(loadFromJSON).toHaveBeenCalledWith(
      boardData,
      undefined,
      expect.objectContaining({ signal: expect.any(AbortSignal) })
    )
  })

  it('aborts a board load that exceeds the thumbnail timeout', async () => {
    vi.useFakeTimers()
    let signal: AbortSignal | undefined
    const loadFromJSON = vi.fn(
      (_data: object, _reviver: unknown, options: { signal: AbortSignal }) => {
        signal = options.signal
        return new Promise((_resolve, reject) => {
          options.signal.addEventListener(
            'abort',
            () => reject(new DOMException('Aborted', 'AbortError')),
            { once: true }
          )
        })
      }
    )
    const loading = loadThumbnailBoard(
      { loadFromJSON } as unknown as Pick<fabric.StaticCanvas, 'loadFromJSON'>,
      { objects: [] },
      25
    )

    const rejection = expect(loading).rejects.toThrow(
      'Timed out while loading the board thumbnail'
    )
    await vi.advanceTimersByTimeAsync(25)
    await rejection

    expect(signal?.aborted).toBe(true)
  })
})
