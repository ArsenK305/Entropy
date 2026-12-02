export const SEGMENTATION_STATUS = {
  LOADING: 0,
  NO_SUPPORT_WEBGPU: 1,
  LOAD_ERROR: 2,
  LOAD_SUCCESS: 3,
  PROCESSING: 4,
  PROCESSING_SUCCESS: 5,
  PROCESSING_ERROR: 6
} as const

export type SegmentationStatusType =
  (typeof SEGMENTATION_STATUS)[keyof typeof SEGMENTATION_STATUS]

export function isSegmentationBusy(
  status: SegmentationStatusType | undefined
): boolean {
  return (
    status === undefined ||
    status === SEGMENTATION_STATUS.LOADING ||
    status === SEGMENTATION_STATUS.PROCESSING
  )
}

export function canPlaceSegmentationPoint(
  status: SegmentationStatusType | undefined
): boolean {
  return (
    status === SEGMENTATION_STATUS.PROCESSING_SUCCESS ||
    status === SEGMENTATION_STATUS.PROCESSING_ERROR
  )
}
