import { afterEach, describe, expect, it, vi } from 'vitest'
import { readFileAsDataUrl } from './readFileAsDataUrl'

class MockFileReader {
  static result: string | null = 'data:image/png;base64,AQ=='
  static failure: 'error' | 'abort' | null = null

  result: string | null = null
  error: DOMException | null = null
  onload: ((this: FileReader, event: ProgressEvent<FileReader>) => unknown) | null = null
  onerror: ((this: FileReader, event: ProgressEvent<FileReader>) => unknown) | null = null
  onabort: ((this: FileReader, event: ProgressEvent<FileReader>) => unknown) | null = null

  readAsDataURL() {
    this.result = MockFileReader.result
    if (MockFileReader.failure === 'error') {
      this.error = new DOMException('read failed')
      this.onerror?.call(this as unknown as FileReader, {} as ProgressEvent<FileReader>)
      return
    }
    if (MockFileReader.failure === 'abort') {
      this.error = new DOMException('read aborted', 'AbortError')
      this.onabort?.call(this as unknown as FileReader, {} as ProgressEvent<FileReader>)
      return
    }
    this.onload?.call(this as unknown as FileReader, {} as ProgressEvent<FileReader>)
  }
}

describe('readFileAsDataUrl', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    MockFileReader.result = 'data:image/png;base64,AQ=='
    MockFileReader.failure = null
  })

  it('resolves with a non-empty data URL', async () => {
    vi.stubGlobal('FileReader', MockFileReader)
    await expect(readFileAsDataUrl(new Blob(['image']))).resolves.toBe(
      'data:image/png;base64,AQ=='
    )
  })

  it('rejects empty results and read failures', async () => {
    vi.stubGlobal('FileReader', MockFileReader)
    MockFileReader.result = ''
    await expect(readFileAsDataUrl(new Blob(['image']))).rejects.toThrow('empty file data')

    MockFileReader.failure = 'error'
    await expect(readFileAsDataUrl(new Blob(['image']))).rejects.toThrow('read failed')

    MockFileReader.failure = 'abort'
    await expect(readFileAsDataUrl(new Blob(['image']))).rejects.toThrow('read aborted')
  })
})
