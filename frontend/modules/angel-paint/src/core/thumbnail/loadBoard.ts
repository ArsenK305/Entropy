import type * as fabric from 'fabric'

type BoardLoader = Pick<fabric.StaticCanvas, 'loadFromJSON'>

/** Load a thumbnail board using Fabric 7's Promise-based API. */
export const loadThumbnailBoard = async (
  canvas: BoardLoader,
  boardData: object,
  timeoutMs = 15_000
): Promise<void> => {
  const controller = new AbortController()
  const timeoutError = new Error('Timed out while loading the board thumbnail')
  let timeoutId: ReturnType<typeof setTimeout> | undefined
  let timedOut = false

  const timeout = new Promise<never>((_, reject) => {
    timeoutId = setTimeout(() => {
      timedOut = true
      controller.abort()
      reject(timeoutError)
    }, timeoutMs)
  })

  try {
    await Promise.race([
      canvas
        .loadFromJSON(boardData, undefined, { signal: controller.signal })
        .then(() => undefined),
      timeout
    ])
  } catch (error) {
    if (timedOut) {
      throw timeoutError
    }
    throw error
  } finally {
    if (timeoutId !== undefined) {
      clearTimeout(timeoutId)
    }
  }
}
