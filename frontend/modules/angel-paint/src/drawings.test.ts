import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { inflateSync } from 'node:zlib'
import { describe, expect, it } from 'vitest'
import { DRAWINGS } from './drawings'

const drawingsDir = resolve(fileURLToPath(new URL('.', import.meta.url)), '../../../public/angel-paint/drawings')
const pngSignature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])

const hasTransparentPixels = (png: Buffer) => {
  let offset = pngSignature.length
  let width = 0
  let height = 0
  let bitDepth = 0
  let colorType = 0
  let interlace = 0
  const imageData: Buffer[] = []

  while (offset < png.length) {
    const length = png.readUInt32BE(offset)
    const type = png.toString('ascii', offset + 4, offset + 8)
    const data = png.subarray(offset + 8, offset + 8 + length)
    offset += length + 12

    if (type === 'IHDR') {
      width = data.readUInt32BE(0)
      height = data.readUInt32BE(4)
      bitDepth = data[8]
      colorType = data[9]
      interlace = data[12]
    } else if (type === 'IDAT') {
      imageData.push(data)
    } else if (type === 'IEND') {
      break
    }
  }

  if (bitDepth !== 8 || colorType !== 6 || interlace !== 0) return false

  const rowLength = width * 4
  const decoded = inflateSync(Buffer.concat(imageData))
  let previousRow = Buffer.alloc(rowLength)
  let containsTransparency = false

  for (let y = 0; y < height; y += 1) {
    const rowOffset = y * (rowLength + 1)
    const filter = decoded[rowOffset]
    const row = Buffer.from(decoded.subarray(rowOffset + 1, rowOffset + rowLength + 1))

    for (let index = 0; index < rowLength; index += 1) {
      const left = index >= 4 ? row[index - 4] : 0
      const above = previousRow[index]
      const upperLeft = index >= 4 ? previousRow[index - 4] : 0

      if (filter === 1) row[index] = (row[index] + left) & 0xff
      else if (filter === 2) row[index] = (row[index] + above) & 0xff
      else if (filter === 3) row[index] = (row[index] + Math.floor((left + above) / 2)) & 0xff
      else if (filter === 4) {
        const estimate = left + above - upperLeft
        const leftDistance = Math.abs(estimate - left)
        const aboveDistance = Math.abs(estimate - above)
        const upperLeftDistance = Math.abs(estimate - upperLeft)
        const predictor = leftDistance <= aboveDistance && leftDistance <= upperLeftDistance
          ? left
          : aboveDistance <= upperLeftDistance ? above : upperLeft
        row[index] = (row[index] + predictor) & 0xff
      } else if (filter !== 0) {
        throw new Error(`Unsupported PNG row filter: ${filter}`)
      }

      if (index % 4 === 3 && row[index] < 255) containsTransparency = true
    }

    if (containsTransparency) return true
    previousRow = row
  }

  return false
}

describe('Angel Paint drawing templates', () => {
  it('includes the portrait and its matching outline in the picker and intro rotation', () => {
    expect(DRAWINGS).toContainEqual({
      id: 'her',
      title: 'Портрет',
      color: 'her-transparent.png',
      outline: 'her-outline-transparent.png',
      accent: '#d99578'
    })
  })

  it('keeps template IDs and visible titles unique', () => {
    expect(new Set(DRAWINGS.map((drawing) => drawing.id)).size).toBe(DRAWINGS.length)
    expect(new Set(DRAWINGS.map((drawing) => drawing.title)).size).toBe(DRAWINGS.length)
  })

  it('points to valid bundled PNG files for every template', () => {
    for (const drawing of DRAWINGS) {
      for (const file of [drawing.color, drawing.outline]) {
        const image = readFileSync(resolve(drawingsDir, file))
        expect(image.subarray(0, pngSignature.length)).toEqual(pngSignature)
      }
    }
  })

  it('keeps the portrait and outline transparent over the drawing sheet', () => {
    for (const file of ['her-transparent.png', 'her-outline-transparent.png']) {
      expect(hasTransparentPixels(readFileSync(resolve(drawingsDir, file)))).toBe(true)
    }
  })
})
