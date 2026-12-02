export type SegmentationPoint = readonly [number, number]

export type SegmentationKeyboardAction =
  | { type: 'move'; point: [number, number] }
  | { type: 'add'; point: [number, number] }

const clamp = (value: number) => Math.max(0, Math.min(1, value))

export function moveSegmentationPoint(
  point: SegmentationPoint,
  key: string,
  fineStep = false
): [number, number] | null {
  const step = fineStep ? 0.01 : 0.05
  const [x, y] = point

  switch (key) {
    case 'ArrowLeft':
      return [clamp(x - step), y]
    case 'ArrowRight':
      return [clamp(x + step), y]
    case 'ArrowUp':
      return [x, clamp(y - step)]
    case 'ArrowDown':
      return [x, clamp(y + step)]
    default:
      return null
  }
}

export function getSegmentationKeyboardAction(
  point: SegmentationPoint,
  key: string,
  fineStep = false
): SegmentationKeyboardAction | null {
  const nextPoint = moveSegmentationPoint(point, key, fineStep)
  if (nextPoint) return { type: 'move', point: nextPoint }
  if (key === 'Enter' || key === ' ') return { type: 'add', point: [point[0], point[1]] }
  return null
}
