type JsonRecord = Record<string, unknown>

export interface LegacyEraserMigration {
  boardData: JsonRecord
  changed: boolean
}

const isRecord = (value: unknown): value is JsonRecord =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

/**
 * Fabric 5 stored eraser paths in an object's `eraser` group. The current
 * eraser stores the same mask as a clipping group under `clipPath`.
 * Convert only the legacy shape and preserve all unrelated JSON by reference.
 */
export const migrateLegacyErasers = (
  boardData: JsonRecord
): LegacyEraserMigration => {
  let changed = false

  const visit = (value: unknown): unknown => {
    if (Array.isArray(value)) {
      let next: unknown[] | undefined
      value.forEach((child, index) => {
        const migrated = visit(child)
        if (migrated !== child) {
          next ??= value.slice()
          next[index] = migrated
        }
      })
      return next ?? value
    }
    if (!isRecord(value)) return value

    let next: JsonRecord | undefined
    Object.entries(value).forEach(([key, child]) => {
      const migrated = visit(child)
      if (migrated !== child) {
        next ??= { ...value }
        next[key] = migrated
      }
    })

    const source = next ?? value
    if (source.type === 'eraser' && Array.isArray(source.objects)) {
      next ??= { ...source }
      next.type = 'clipping'
      changed = true
    }

    const legacyEraser = source.eraser
    if (
      isRecord(legacyEraser)
      && legacyEraser.type === 'clipping'
      && Array.isArray(legacyEraser.objects)
    ) {
      const existingClipPath = source.clipPath
      const clippingGroup = { ...legacyEraser }
      if (existingClipPath !== undefined && existingClipPath !== null) {
        clippingGroup.objects = [existingClipPath, ...legacyEraser.objects]
      }
      next ??= { ...source }
      next.clipPath = clippingGroup
      delete next.eraser
      changed = true
    }

    return next ?? value
  }

  const migrated = visit(boardData)
  return {
    boardData: isRecord(migrated) ? migrated : boardData,
    changed
  }
}
