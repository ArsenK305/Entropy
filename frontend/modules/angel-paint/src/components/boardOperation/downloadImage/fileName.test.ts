import { describe, expect, it } from 'vitest'
import { jpegExportFileName } from './fileName'

describe('jpegExportFileName', () => {
  it('uses the drawing title and replaces characters Windows disallows', () => {
    expect(jpegExportFileName('  My: sketch / today?  ')).toBe('My- sketch - today-.jpg')
  })

  it('falls back when the title has no usable filename characters', () => {
    expect(jpegExportFileName('...   ')).toBe('angel-paint.jpg')
  })

  it('avoids reserved Windows device names', () => {
    expect(jpegExportFileName('CON')).toBe('_CON.jpg')
    expect(jpegExportFileName('LPT1.notes')).toBe('_LPT1.notes.jpg')
  })

  it('limits long titles while keeping the JPEG extension', () => {
    expect(jpegExportFileName('a'.repeat(200))).toBe(`${'a'.repeat(80)}.jpg`)
  })
})
