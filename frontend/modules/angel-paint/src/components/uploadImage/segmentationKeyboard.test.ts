import { describe, expect, it } from 'vitest'
import {
  getSegmentationKeyboardAction,
  moveSegmentationPoint
} from './segmentationKeyboard'

describe('segmentation keyboard cursor', () => {
  it('moves in the requested direction by five percent', () => {
    expect(moveSegmentationPoint([0.5, 0.5], 'ArrowLeft')).toEqual([0.45, 0.5])
    expect(moveSegmentationPoint([0.5, 0.5], 'ArrowRight')).toEqual([0.55, 0.5])
    expect(moveSegmentationPoint([0.5, 0.5], 'ArrowUp')).toEqual([0.5, 0.45])
    expect(moveSegmentationPoint([0.5, 0.5], 'ArrowDown')).toEqual([0.5, 0.55])
  })

  it('uses a smaller step when Shift is held', () => {
    expect(moveSegmentationPoint([0.5, 0.5], 'ArrowRight', true)).toEqual([0.51, 0.5])
  })

  it('clamps movement to the image bounds', () => {
    expect(moveSegmentationPoint([0, 1], 'ArrowLeft')).toEqual([0, 1])
    expect(moveSegmentationPoint([0, 1], 'ArrowDown')).toEqual([0, 1])
  })

  it('ignores unrelated keys', () => {
    expect(moveSegmentationPoint([0.5, 0.5], 'Escape')).toBeNull()
  })

  it.each(['Enter', ' '])('adds a point at the current position with %s', (key) => {
    expect(getSegmentationKeyboardAction([0.37, 0.62], key)).toEqual({
      type: 'add',
      point: [0.37, 0.62]
    })
  })

  it('returns the moved position as an action', () => {
    expect(getSegmentationKeyboardAction([0.5, 0.5], 'ArrowRight')).toEqual({
      type: 'move',
      point: [0.55, 0.5]
    })
  })
})
