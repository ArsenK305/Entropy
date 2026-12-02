const INVALID_FILENAME_CHARACTERS = /[<>:"/\\|?*\u0000-\u001f]/gu
const WINDOWS_RESERVED_BASENAME = /^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/iu

export function jpegExportFileName(title: string): string {
  let baseName = title
    .normalize('NFKC')
    .trim()
    .replace(INVALID_FILENAME_CHARACTERS, '-')
    .replace(/\s+/gu, ' ')
    .replace(/[. ]+$/gu, '')
    .slice(0, 80)
    .replace(/[. ]+$/gu, '')

  if (!baseName || baseName === '.' || baseName === '..') {
    baseName = 'angel-paint'
  }
  if (WINDOWS_RESERVED_BASENAME.test(baseName.split('.')[0])) {
    baseName = `_${baseName}`
  }

  return `${baseName}.jpg`
}
