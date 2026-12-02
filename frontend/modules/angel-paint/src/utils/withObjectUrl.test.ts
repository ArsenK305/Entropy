import { afterEach, describe, expect, it, vi } from 'vitest'
import { withObjectUrl } from './withObjectUrl'

describe('withObjectUrl', () => {
  afterEach(() => vi.unstubAllGlobals())

  const stubObjectUrls = () => {
    const createObjectURL = vi.fn(() => 'blob:temporary-image')
    const revokeObjectURL = vi.fn()
    vi.stubGlobal('URL', { createObjectURL, revokeObjectURL })
    return { createObjectURL, revokeObjectURL }
  }

  it('releases the temporary URL after a successful operation', async () => {
    const { createObjectURL, revokeObjectURL } = stubObjectUrls()
    const operation = vi.fn(async (url: string) => `cropped:${url}`)

    await expect(withObjectUrl(new Blob(), operation)).resolves.toBe(
      'cropped:blob:temporary-image'
    )
    expect(createObjectURL).toHaveBeenCalledOnce()
    expect(operation).toHaveBeenCalledWith('blob:temporary-image')
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:temporary-image')
  })

  it('releases the temporary URL when the operation rejects', async () => {
    const { revokeObjectURL } = stubObjectUrls()
    const failure = new Error('crop failed')

    await expect(
      withObjectUrl(new Blob(), async () => { throw failure })
    ).rejects.toBe(failure)
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:temporary-image')
  })
})
