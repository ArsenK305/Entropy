import { describe, expect, it } from 'vitest'
import {
  canPlaceSegmentationPoint,
  isSegmentationBusy,
  SEGMENTATION_STATUS
} from './segmentationState'

describe('image segmentation state', () => {
  it('shows a loader only while work is pending', () => {
    expect(isSegmentationBusy(undefined)).toBe(true)
    expect(isSegmentationBusy(SEGMENTATION_STATUS.LOADING)).toBe(true)
    expect(isSegmentationBusy(SEGMENTATION_STATUS.PROCESSING)).toBe(true)
    expect(isSegmentationBusy(SEGMENTATION_STATUS.NO_SUPPORT_WEBGPU)).toBe(false)
    expect(isSegmentationBusy(SEGMENTATION_STATUS.LOAD_ERROR)).toBe(false)
    expect(isSegmentationBusy(SEGMENTATION_STATUS.PROCESSING_SUCCESS)).toBe(false)
    expect(isSegmentationBusy(SEGMENTATION_STATUS.PROCESSING_ERROR)).toBe(false)
  })

  it('allows retrying a failed decode but blocks input during processing', () => {
    expect(canPlaceSegmentationPoint(SEGMENTATION_STATUS.PROCESSING_SUCCESS)).toBe(true)
    expect(canPlaceSegmentationPoint(SEGMENTATION_STATUS.PROCESSING_ERROR)).toBe(true)
    expect(canPlaceSegmentationPoint(SEGMENTATION_STATUS.PROCESSING)).toBe(false)
    expect(canPlaceSegmentationPoint(SEGMENTATION_STATUS.LOAD_ERROR)).toBe(false)
  })
})
