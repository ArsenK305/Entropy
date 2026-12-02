import { describe, expect, it } from 'vitest'
import {
  isImportFileTooLarge,
  MAX_IMPORTED_OBJECTS,
  MAX_IMPORTED_OBJECT_DEPTH,
  MAX_IMPORT_FILE_BYTES,
  parseImportedBoardFile
} from './importBoardFile'
import {
  DEFAULT_BACKGROUND_COLOR_LIST,
  DEFAULT_BACKGROUND_SORT
} from '@/store/fileModel'

describe('parseImportedBoardFile', () => {
  it('accepts import files up to 25 MiB and rejects larger or invalid sizes', () => {
    expect(isImportFileTooLarge(0)).toBe(false)
    expect(isImportFileTooLarge(MAX_IMPORT_FILE_BYTES)).toBe(false)
    expect(isImportFileTooLarge(MAX_IMPORT_FILE_BYTES + 1)).toBe(true)
    expect(isImportFileTooLarge(-1)).toBe(true)
    expect(isImportFileTooLarge(Number.NaN)).toBe(true)
  })

  it('rejects invalid json and incomplete documents', () => {
    expect(parseImportedBoardFile('{')).toBeNull()
    expect(parseImportedBoardFile('null')).toBeNull()
    expect(
      parseImportedBoardFile(JSON.stringify({ title: 'only title' }))
    ).toBeNull()
    expect(
      parseImportedBoardFile(JSON.stringify({ boardData: { objects: [] } }))
    ).toBeNull()
  })

  it('builds a file and strips a legacy fabric background', () => {
    const parsed = parseImportedBoardFile(
      JSON.stringify({
        title: 'sketch',
        boardVersion: '1.0.0',
        canvasWidth: 0.5,
        boardData: {
          objects: [{ type: 'rect' }],
          background: '#fff',
          backgroundImage: { src: 'data:image/png;base64,AQ==' }
        }
      })
    )

    expect(parsed?.title).toBe('sketch')
    expect(parsed?.boardVersion).toBe('1.0.0')
    expect(parsed?.canvasWidth).toBe(0.5)
    expect(parsed?.backgroundColorList).toEqual(['#fff'])
    expect(parsed?.currentBackgroundColor).toBe(0)
    expect(parsed?.backgroundImage).toBe('data:image/png;base64,AQ==')
    expect(parsed?.boardData).toEqual({ objects: [{ type: 'rect' }] })
    expect(parsed?.boardData).not.toHaveProperty('background')
  })

  it('keeps embedded raster images and rejects external or active image sources', () => {
    const embedded = parseImportedBoardFile(
      JSON.stringify({
        title: 'embedded images',
        backgroundImage: 'data:image/jpeg;base64,AQ==',
        boardData: {
          objects: [
            { type: 'image', src: 'data:image/png;base64,AQ==' },
            {
              type: 'rect',
              fill: { type: 'pattern', source: 'data:image/webp;base64,AQ==' }
            }
          ]
        }
      })
    )
    expect(embedded).not.toBeNull()

    const unsafeSources = [
      { boardData: { objects: [{ type: 'image', src: 'https://tracker.invalid/pixel.png' }] } },
      { boardData: { objects: [{ type: 'rect', fill: { type: 'pattern', source: '//tracker.invalid/pixel.png' } }] } },
      { backgroundImage: 'file:///private/image.png', boardData: { objects: [] } },
      { boardData: { objects: [{ type: 'image', src: 'data:image/svg+xml;base64,PHN2Zz4=' }] } },
      { boardData: { objects: [{ type: 'image', src: { value: 'not a URL string' } }] } },
      { boardData: { objects: [{ type: 'image', src: 7 }] } },
      { boardData: { objects: [{ type: 'image', src: null }] } },
      { boardData: { objects: [{ type: 'image', src: '' }] } },
      { boardData: { objects: [{ type: 'rect', fill: { type: 'pattern', source: { value: 'not a URL string' } } }] } },
      { backgroundImage: { src: 7 }, boardData: { objects: [] } },
      { backgroundImage: [], boardData: { objects: [] } }
    ]
    for (const unsafe of unsafeSources) {
      expect(
        parseImportedBoardFile(JSON.stringify({ title: 'unsafe image source', ...unsafe }))
      ).toBeNull()
    }
  })

  it('rejects oversized JSON value trees within the file-size limit', () => {
    const raw = JSON.stringify({
      title: 'oversized value tree',
      boardData: { objects: [], metadata: Array(500_001).fill(null) }
    })

    expect(isImportFileTooLarge(raw.length)).toBe(false)
    expect(parseImportedBoardFile(raw)).toBeNull()
  })

  it('starts a new revision and ignores a revision stored in the file', () => {
    const parsed = parseImportedBoardFile(
      JSON.stringify({
        title: 'sketch',
        contentRevision: 9,
        boardData: { objects: [] }
      })
    )

    expect(parsed?.contentRevision).toBe(0)
    expect(parsed?.zoom).toBe(1)
    expect(parsed?.viewportTransform).toBeUndefined()
  })

  it('restores a finite zoom and a 6-number viewport', () => {
    const viewport = [1.5, 0, 0, 1.5, -20, 40]
    const parsed = parseImportedBoardFile(
      JSON.stringify({
        title: 'sketch',
        zoom: 1.5,
        viewportTransform: viewport,
        boardData: { objects: [{ type: 'rect' }] }
      })
    )

    expect(parsed?.zoom).toBe(1.5)
    expect(parsed?.viewportTransform).toEqual(viewport)
  })

  it('ignores a non-positive zoom and a malformed viewport', () => {
    const parsed = parseImportedBoardFile(
      JSON.stringify({
        title: 'sketch',
        zoom: 0,
        viewportTransform: [1, 0, 0, 1, 'pan'],
        boardData: { objects: [] }
      })
    )

    expect(parsed?.zoom).toBe(1)
    expect(parsed?.viewportTransform).toBeUndefined()
  })

  it('bounds imported canvas settings and validates the selected background', () => {
    const parsed = parseImportedBoardFile(
      JSON.stringify({
        title: 'sketch',
        zoom: -10,
        canvasWidth: 0,
        canvasHeight: 10,
        backgroundColorList: ['#fff'],
        currentBackgroundColor: 3,
        backgroundImageOpacity: 4,
        boardData: { objects: [] }
      })
    )

    expect(parsed?.zoom).toBe(1)
    expect(parsed?.canvasWidth).toBe(0.1)
    expect(parsed?.canvasHeight).toBe(1)
    expect(parsed?.currentBackgroundColor).toBe(-1)
    expect(parsed?.backgroundImageOpacity).toBe(1)
  })

  it('restores usable background controls when imported metadata is invalid', () => {
    const parsed = parseImportedBoardFile(
      JSON.stringify({
        title: 'sketch',
        backgroundColorList: [null],
        currentBackgroundColor: 0,
        backgroundSort: ['unknown'],
        boardData: { objects: [] }
      })
    )

    expect(parsed?.backgroundColorList).toEqual(DEFAULT_BACKGROUND_COLOR_LIST)
    expect(parsed?.currentBackgroundColor).toBe(-1)
    expect(parsed?.backgroundSort).toEqual(DEFAULT_BACKGROUND_SORT)
  })

  it('ignores unsupported viewport matrices and derives zoom from a valid one', () => {
    const unsupported = parseImportedBoardFile(
      JSON.stringify({
        title: 'unsupported',
        viewportTransform: [12, 0, 0, 12, 0, 0],
        boardData: { objects: [] }
      })
    )
    const supported = parseImportedBoardFile(
      JSON.stringify({
        title: 'supported',
        viewportTransform: [1.5, 0, 0, 1.5, -20, 40],
        boardData: { objects: [] }
      })
    )

    expect(unsupported?.viewportTransform).toBeUndefined()
    expect(unsupported?.zoom).toBe(1)
    expect(supported?.zoom).toBe(1.5)
  })

  it('rejects malformed or oversized drawing object trees', () => {
    expect(
      parseImportedBoardFile(
        JSON.stringify({ title: 'bad objects', boardData: { objects: {} } })
      )
    ).toBeNull()
    expect(
      parseImportedBoardFile(
        JSON.stringify({ title: 'invalid object', boardData: { objects: [null] } })
      )
    ).toBeNull()
    expect(
      parseImportedBoardFile(
        JSON.stringify({
          title: 'too many',
          boardData: { objects: Array(MAX_IMPORTED_OBJECTS + 1).fill({ type: 'rect' }) }
        })
      )
    ).toBeNull()
    expect(
      parseImportedBoardFile(
        JSON.stringify({
          title: 'nested too many',
          boardData: {
            objects: [
              {
                type: 'group',
                objects: Array(MAX_IMPORTED_OBJECTS).fill({ type: 'rect' })
              }
            ]
          }
        })
      )
    ).toBeNull()
  })

  it('bounds nested group and clipPath depth and includes clipPaths in the object limit', () => {
    const nestedObject = (depth: number) => {
      let object: Record<string, unknown> = { type: 'rect' }
      for (let level = 1; level < depth; level += 1) {
        object = { type: 'group', objects: [object] }
      }
      return object
    }

    const atLimit = parseImportedBoardFile(
      JSON.stringify({
        title: 'at depth limit',
        boardData: { objects: [nestedObject(MAX_IMPORTED_OBJECT_DEPTH)] }
      })
    )
    const overLimit = parseImportedBoardFile(
      JSON.stringify({
        title: 'over depth limit',
        boardData: { objects: [nestedObject(MAX_IMPORTED_OBJECT_DEPTH + 1)] }
      })
    )
    const nestedClipPath = (depth: number) => {
      let object: Record<string, unknown> = { type: 'rect' }
      for (let level = 1; level < depth; level += 1) {
        object = { type: 'rect', clipPath: object }
      }
      return object
    }
    const clipPathOverLimit = parseImportedBoardFile(
      JSON.stringify({
        title: 'clipPath over depth limit',
        boardData: {
          objects: [nestedClipPath(MAX_IMPORTED_OBJECT_DEPTH + 1)]
        }
      })
    )

    expect(atLimit).not.toBeNull()
    expect(overLimit).toBeNull()
    expect(clipPathOverLimit).toBeNull()

    const clipPathHeavyObjects = Array.from(
      { length: MAX_IMPORTED_OBJECTS },
      () => ({ type: 'rect', clipPath: { type: 'rect' } })
    )
    expect(
      parseImportedBoardFile(
        JSON.stringify({
          title: 'clipPath object overflow',
          boardData: { objects: clipPathHeavyObjects }
        })
      )
    ).toBeNull()
  })
})
