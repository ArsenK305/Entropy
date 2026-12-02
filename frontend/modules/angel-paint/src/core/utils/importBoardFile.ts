import { v4 as uuidv4 } from 'uuid'
import {
  BOARD_VERSION,
  DEFAULT_BACKGROUND_COLOR_LIST,
  DEFAULT_BACKGROUND_SORT,
  createDefaultFile
} from '@/store/fileModel'

export const MAX_IMPORT_FILE_BYTES = 25 * 1024 * 1024
export const MAX_IMPORTED_OBJECTS = 5000
export const MAX_IMPORTED_OBJECT_DEPTH = 100
const MAX_IMPORTED_JSON_VALUES = 500_000
// A nested Fabric group adds an object and its `objects` array at each level.
const MAX_IMPORTED_JSON_DEPTH = MAX_IMPORTED_OBJECT_DEPTH * 2 + 20

const MIN_CANVAS_SIZE = 0.1
const MAX_CANVAS_SIZE = 1
const MIN_ZOOM = 0.3
const MAX_ZOOM = 5
const MAX_VIEWPORT_OFFSET = 100_000
const MAX_BACKGROUND_COLORS = 64
const MAX_COLOR_LENGTH = 512
const IMAGE_SOURCE_KEYS = new Set(['src', 'source', 'backgroundImage'])
// Paint exports raster images inline; imports do not need network fetches.
const EMBEDDED_RASTER_IMAGE =
  /^data:image\/(?:png|jpe?g|webp|gif|avif);base64,[A-Za-z0-9+/]+={0,2}$/i

export const isImportFileTooLarge = (size: number) =>
  !Number.isFinite(size) || size < 0 || size > MAX_IMPORT_FILE_BYTES

export interface ImportedBoardFile {
  id: string
  title: string
  boardVersion: string
  boardData: Record<string, unknown>
  zoom: number
  canvasWidth: number
  canvasHeight: number
  backgroundColorList: string[]
  currentBackgroundColor: number
  backgroundImage: string
  backgroundImageOpacity: number
  backgroundSort: string[]
  viewportTransform?: number[]
  contentRevision: number
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const finiteNumber = (value: unknown) =>
  typeof value === 'number' && Number.isFinite(value) ? value : undefined

const boundedNumber = (
  value: unknown,
  fallback: number,
  min: number,
  max: number
) => {
  const number = finiteNumber(value)
  return number === undefined ? fallback : Math.min(max, Math.max(min, number))
}

const hasSafeObjectCount = (boardData: Record<string, unknown>) => {
  const boardObjects = boardData.objects
  if (boardObjects !== undefined && !Array.isArray(boardObjects)) {
    return false
  }

  const pending = Array.isArray(boardObjects)
    ? boardObjects.map((value) => ({ value, depth: 1 }))
    : []
  let objectCount = pending.length
  if (objectCount > MAX_IMPORTED_OBJECTS) {
    return false
  }

  while (pending.length > 0) {
    const next = pending.pop()
    if (!next || next.depth > MAX_IMPORTED_OBJECT_DEPTH) {
      return false
    }
    const object = next.value
    if (!isRecord(object)) {
      return false
    }

    if (Object.prototype.hasOwnProperty.call(object, 'objects')) {
      if (!Array.isArray(object.objects)) {
        return false
      }
      objectCount += object.objects.length
      if (objectCount > MAX_IMPORTED_OBJECTS) {
        return false
      }
      pending.push(
        ...object.objects.map((value) => ({
          value,
          depth: next.depth + 1
        }))
      )
    }

    if (object.clipPath !== undefined && object.clipPath !== null) {
      if (!isRecord(object.clipPath)) {
        return false
      }
      objectCount += 1
      if (objectCount > MAX_IMPORTED_OBJECTS) {
        return false
      }
      pending.push({ value: object.clipPath, depth: next.depth + 1 })
    }
  }

  return true
}

const hasOnlyEmbeddedRasterImageSources = (value: unknown) => {
  const pending: Array<{ value: unknown; depth: number }> = [
    { value, depth: 0 }
  ]
  let inspectedValues = 1

  while (pending.length > 0) {
    const next = pending.pop()
    if (!next || next.depth > MAX_IMPORTED_JSON_DEPTH) {
      return false
    }

    if (Array.isArray(next.value)) {
      inspectedValues += next.value.length
      if (inspectedValues > MAX_IMPORTED_JSON_VALUES) {
        return false
      }
      for (const item of next.value) {
        if (item !== null && typeof item === 'object') {
          pending.push({ value: item, depth: next.depth + 1 })
        }
      }
      continue
    }
    if (!isRecord(next.value)) {
      continue
    }

    for (const key in next.value) {
      if (!Object.prototype.hasOwnProperty.call(next.value, key)) {
        continue
      }
      inspectedValues += 1
      if (inspectedValues > MAX_IMPORTED_JSON_VALUES) {
        return false
      }
      const item = next.value[key]
      if (key === 'src') {
        // Fabric's image deserializer expects a non-empty URL string here.
        if (
          typeof item !== 'string' ||
          !EMBEDDED_RASTER_IMAGE.test(item)
        ) {
          return false
        }
      } else if (key === 'source') {
        if (item !== null && typeof item !== 'string') {
          return false
        }
        if (typeof item === 'string' && item !== '') {
          if (!EMBEDDED_RASTER_IMAGE.test(item)) {
            return false
          }
        }
      } else if (key === 'backgroundImage') {
        if (typeof item === 'string') {
          if (item !== '' && !EMBEDDED_RASTER_IMAGE.test(item)) {
            return false
          }
        } else if (item !== null && !isRecord(item)) {
          return false
        }
      }
      if (item !== null && typeof item === 'object') {
        pending.push({ value: item, depth: next.depth + 1 })
      }
    }
  }

  return true
}

/**
 * Fabric stores pan and zoom together in a 6-number viewport matrix.
 * Only the editor's supported uniform zoom and pan are restored. Unsupported
 * transforms are ignored so an imported file cannot hide or distort the canvas.
 */
const viewportOf = (value: unknown) => {
  if (!Array.isArray(value) || value.length !== 6) {
    return undefined
  }
  if (
    !value.every((item) => typeof item === 'number' && Number.isFinite(item))
  ) {
    return undefined
  }

  const [scaleX, skewY, skewX, scaleY, offsetX, offsetY] = value as number[]
  if (
    scaleX < MIN_ZOOM ||
    scaleX > MAX_ZOOM ||
    Math.abs(scaleX - scaleY) > 0.001 ||
    Math.abs(skewY) > 0.001 ||
    Math.abs(skewX) > 0.001 ||
    Math.abs(offsetX) > MAX_VIEWPORT_OFFSET ||
    Math.abs(offsetY) > MAX_VIEWPORT_OFFSET
  ) {
    return undefined
  }
  return [...value]
}

export const parseImportedBoardFile = (
  raw: string
): ImportedBoardFile | null => {
  let json: unknown
  try {
    json = JSON.parse(raw)
  } catch {
    return null
  }
  if (!isRecord(json) || !isRecord(json.boardData)) {
    return null
  }
  if (
    typeof json.title !== 'string' ||
    json.title.trim().length === 0
  ) {
    return null
  }
  if (
    !hasSafeObjectCount(json.boardData) ||
    !hasOnlyEmbeddedRasterImageSources(json)
  ) {
    return null
  }

  const { background, backgroundImage, ...otherBoardData } = json.boardData
  const backgroundImageRecord = isRecord(backgroundImage)
    ? backgroundImage
    : null

  let backgroundColorList = [...DEFAULT_BACKGROUND_COLOR_LIST]
  let currentBackgroundColor = -1
  if (typeof background === 'string' && background) {
    backgroundColorList = [background]
    currentBackgroundColor = 0
  } else if (Array.isArray(json.backgroundColorList)) {
    const importedColors = json.backgroundColorList
      .slice(0, MAX_BACKGROUND_COLORS)
      .filter(
        (color): color is string =>
          typeof color === 'string' && color.length <= MAX_COLOR_LENGTH
      )
    const hasImportedColors = importedColors.length > 0
    backgroundColorList = hasImportedColors
      ? importedColors
      : [...DEFAULT_BACKGROUND_COLOR_LIST]
    currentBackgroundColor =
      hasImportedColors &&
      Number.isInteger(json.currentBackgroundColor) &&
      typeof json.currentBackgroundColor === 'number' &&
      json.currentBackgroundColor >= 0 &&
      json.currentBackgroundColor < backgroundColorList.length
        ? json.currentBackgroundColor
        : -1
  }

  const backgroundImageSrc =
    typeof json.backgroundImage === 'string'
      ? json.backgroundImage
      : typeof backgroundImageRecord?.src === 'string'
      ? backgroundImageRecord.src
      : ''

  const viewportTransform = viewportOf(json.viewportTransform)
  const requestedZoom = finiteNumber(viewportTransform?.[0] ?? json.zoom)
  const zoom =
    requestedZoom !== undefined && requestedZoom > 0
      ? boundedNumber(requestedZoom, 1, MIN_ZOOM, MAX_ZOOM)
      : 1
  const backgroundSort = Array.isArray(json.backgroundSort)
    ? [
        ...new Set(
          json.backgroundSort.slice(0, DEFAULT_BACKGROUND_SORT.length)
        )
      ].filter(
        (item): item is string =>
          typeof item === 'string' && DEFAULT_BACKGROUND_SORT.includes(item)
      )
    : [...DEFAULT_BACKGROUND_SORT]
  if (backgroundSort.length === 0) {
    backgroundSort.push(...DEFAULT_BACKGROUND_SORT)
  }

  return {
    ...createDefaultFile(uuidv4(), json.title.slice(0, 120)),
    boardVersion:
      typeof json.boardVersion === 'string' ? json.boardVersion : BOARD_VERSION,
    boardData: otherBoardData,
    zoom,
    ...(viewportTransform ? { viewportTransform } : {}),
    canvasWidth: boundedNumber(
      json.canvasWidth,
      1,
      MIN_CANVAS_SIZE,
      MAX_CANVAS_SIZE
    ),
    canvasHeight: boundedNumber(
      json.canvasHeight,
      1,
      MIN_CANVAS_SIZE,
      MAX_CANVAS_SIZE
    ),
    backgroundColorList,
    currentBackgroundColor,
    backgroundImage: backgroundImageSrc,
    backgroundImageOpacity: boundedNumber(
      json.backgroundImageOpacity,
      1,
      0,
      1
    ),
    backgroundSort,
    contentRevision: 0
  }
}
