import { afterEach, describe, expect, it, vi } from 'vitest'
import { canvasToJpegBlob } from './canvasBlob'

describe('canvasToJpegBlob', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('writes an opaque JPEG with white behind transparent artwork', async () => {
    const calls: string[] = []
    const context = {
      fillStyle: '',
      fillRect() {
        calls.push(`fill:${this.fillStyle}`)
      },
      drawImage() {
        calls.push('draw')
      }
    }

    class MockOffscreenCanvas {
      constructor(public width: number, public height: number) {}

      getContext() {
        return context as unknown as OffscreenCanvasRenderingContext2D
      }

      async convertToBlob(options: ImageEncodeOptions) {
        calls.push(`encode:${options.type}:${options.quality}`)
        return new Blob(['jpeg'], { type: options.type })
      }
    }

    vi.stubGlobal('OffscreenCanvas', MockOffscreenCanvas)
    const blob = await canvasToJpegBlob({} as CanvasImageSource, 20, 10, 40, 20)

    expect(blob.type).toBe('image/jpeg')
    expect(calls).toEqual(['fill:#ffffff', 'draw', 'encode:image/jpeg:0.92'])
  })
})
