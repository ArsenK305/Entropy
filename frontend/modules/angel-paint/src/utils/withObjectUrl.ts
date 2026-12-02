export const withObjectUrl = async <T>(
  blob: Blob,
  useObjectUrl: (url: string) => Promise<T>
): Promise<T> => {
  const url = URL.createObjectURL(blob)
  try {
    return await useObjectUrl(url)
  } finally {
    URL.revokeObjectURL(url)
  }
}
