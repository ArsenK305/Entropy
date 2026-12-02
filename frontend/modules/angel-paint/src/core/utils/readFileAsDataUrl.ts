/** Read a local image blob as an inline data URL and surface browser failures. */
export const readFileAsDataUrl = (blob: Blob): Promise<string> =>
  new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string' && reader.result.length > 0) {
        resolve(reader.result)
      } else {
        reject(new Error('empty file data'))
      }
    }
    reader.onerror = () => reject(reader.error ?? new Error('file read failed'))
    reader.onabort = () => reject(reader.error ?? new Error('file read aborted'))
    reader.readAsDataURL(blob)
  })
