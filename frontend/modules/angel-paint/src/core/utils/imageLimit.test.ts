import { describe, expect, it, vi, afterEach } from 'vitest'
import {
  fittedImageSize,
  isImageFileTooLarge,
  limitImageDataUrl,
  MAX_IMAGE_FILE_BYTES
} from './imageLimit'

describe('isImageFileTooLarge', () => {
  it('accepts images up to 25 MiB and rejects larger or invalid sizes', () => {
    expect(isImageFileTooLarge(0)).toBe(false)
    expect(isImageFileTooLarge(MAX_IMAGE_FILE_BYTES)).toBe(false)
    expect(isImageFileTooLarge(MAX_IMAGE_FILE_BYTES + 1)).toBe(true)
    expect(isImageFileTooLarge(-1)).toBe(true)
    expect(isImageFileTooLarge(Number.NaN)).toBe(true)
  })
})

describe('fittedImageSize', () => {
  it('leaves an image that already fits', () => {
    expect(fittedImageSize(800, 600, 2048)).toEqual({
      width: 800,
      height: 600,
      scale: 1
    })
  })

  it('shrinks the long edge to the limit', () => {
    expect(fittedImageSize(4000, 2000, 2048)).toEqual({
      width: 2048,
      height: 1024,
      scale: 2048 / 4000
    })
  })

  it('does not divide by an empty image', () => {
    expect(fittedImageSize(0, 0, 2048).scale).toBe(1)
  })
})

describe('limitImageDataUrl', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('rejects corrupt image data instead of keeping it as a background or canvas image', async () => {
    class BrokenImage {
      naturalWidth = 0
      naturalHeight = 0
      onload: (() => void) | null = null
      onerror: (() => void) | null = null

      set src(_value: string) {
        this.onerror?.()
      }
    }

    vi.stubGlobal('document', {})
    vi.stubGlobal('Image', BrokenImage)

    await expect(
      limitImageDataUrl('data:image/png;base64,broken')
    ).rejects.toThrow('Image data could not be decoded.')
  })

  it('rejects an image that decodes without usable dimensions', async () => {
    class EmptyImage {
      naturalWidth = 0
      naturalHeight = 0
      onload: (() => void) | null = null
      onerror: (() => void) | null = null

      set src(_value: string) {
        this.onload?.()
      }
    }

    vi.stubGlobal('document', {})
    vi.stubGlobal('Image', EmptyImage)

    await expect(
      limitImageDataUrl('data:image/png;base64,empty')
    ).rejects.toThrow('Image dimensions are invalid.')
  })
})
