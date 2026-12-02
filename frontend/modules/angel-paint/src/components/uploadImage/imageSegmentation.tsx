import { useState, useRef, useEffect, useMemo, MouseEvent, KeyboardEvent, FC } from 'react'
import { useTranslation } from 'react-i18next'
import type {
  PreTrainedModel,
  Processor,
  RawImage,
  SamImageProcessorResult,
  Tensor
} from '@huggingface/transformers'
import { ImageElement } from '@/core/element/image'
import { cropTransparent } from '@/utils/cropTransparent'
import { withObjectUrl } from '@/utils/withObjectUrl'
import { releaseModel, whenModelReleased } from './releaseModel'
import { configureLocalOnnxRuntime } from './configureOnnxRuntime'
import {
  canPlaceSegmentationPoint,
  isSegmentationBusy,
  SEGMENTATION_STATUS,
  type SegmentationStatusType
} from './segmentationState'
import { getSegmentationKeyboardAction } from './segmentationKeyboard'

import { Info, LoaderCircle } from 'lucide-react'
import Mask from '@/components/mask'
import PositiveIcon from '@/components/icons/boardOperation/image-segmentation-positive.svg?react'
import NegativeIcon from '@/components/icons/boardOperation/image-segmentation-negative.svg?react'

interface MarkPoint {
  position: number[]
  label: number
}

interface IProps {
  url: string
  showModal: boolean
  setShowModal: (show: boolean) => void
  cancelUploadImageModal: () => void
}

// Survives closing the dialog so a new open waits for the cancelled load to release.
let segmentationLoadTask: Promise<void> = Promise.resolve()

const ImageSegmentation: FC<IProps> = ({
  url,
  showModal,
  setShowModal,
  cancelUploadImageModal
}) => {
  const { t } = useTranslation()

  const [markPoints, setMarkPoints] = useState<MarkPoint[]>([])
  const [keyboardPoint, setKeyboardPoint] = useState<[number, number]>([0.5, 0.5])
  const [keyboardFocus, setKeyboardFocus] = useState(false)
  const [segmentationStatus, setSegmentationStatus] =
    useState<SegmentationStatusType | undefined>(undefined)
  const [pointStatus, setPointStatus] = useState<boolean>(true)
  const [isUploading, setIsUploading] = useState(false)

  const maskCanvasRef = useRef<HTMLCanvasElement>(null)
  const modelRef = useRef<PreTrainedModel | undefined>(undefined)
  const processorRef = useRef<Processor | undefined>(undefined)
  const transformersRef = useRef<
    typeof import('@huggingface/transformers') | undefined
  >(undefined)
  const imageInputRef = useRef<RawImage | undefined>(undefined)
  const imageProcessed = useRef<SamImageProcessorResult | undefined>(undefined)
  const imageEmbeddings = useRef<Tensor | undefined>(undefined)
  const decodeRequestRef = useRef(0)

  const segmentationTip = useMemo(() => {
    switch (segmentationStatus) {
      case SEGMENTATION_STATUS.LOADING:
        return 'uploadImage.imageSegmentationLoading'
      case SEGMENTATION_STATUS.NO_SUPPORT_WEBGPU:
        return 'uploadImage.imageSegmentationGpuTip'
      case SEGMENTATION_STATUS.LOAD_ERROR:
        return 'uploadImage.imageSegmentationFailed'
      case SEGMENTATION_STATUS.LOAD_SUCCESS:
        return 'uploadImage.imageSegmentationSuccess'
      case SEGMENTATION_STATUS.PROCESSING:
        return 'uploadImage.imageSegmentationProcessing'
      case SEGMENTATION_STATUS.PROCESSING_SUCCESS:
        return 'uploadImage.imageSegmentationProcessed'
      case SEGMENTATION_STATUS.PROCESSING_ERROR:
        return 'uploadImage.imageSegmentationProcessingFailed'
      default:
        return ''
    }
  }, [segmentationStatus])

  useEffect(() => {
    if (!showModal) {
      return
    }
    let cancelled = false
    setSegmentationStatus(SEGMENTATION_STATUS.LOADING)
    const previousLoad = segmentationLoadTask
    const load = (async () => {
      let model: PreTrainedModel | undefined
      try {
        await previousLoad
        await whenModelReleased()
        if (cancelled || modelRef.current || processorRef.current) {
          return
        }
        const gpu = (navigator as Navigator & { gpu?: unknown }).gpu
        if (!gpu) {
          setSegmentationStatus(SEGMENTATION_STATUS.NO_SUPPORT_WEBGPU)
          return
        }
        const transformers = await import('@huggingface/transformers')
        if (cancelled) {
          return
        }
        const { SamModel, AutoProcessor } = transformers
        const model_id = 'Xenova/slimsam-77-uniform'
        configureLocalOnnxRuntime(transformers.env)
        model = await SamModel.from_pretrained(model_id, {
          dtype: 'fp16', // or "fp32"
          device: 'webgpu'
        })
        const processor = await AutoProcessor.from_pretrained(model_id)
        if (cancelled) {
          await releaseModel(model)
          model = undefined
          return
        }
        modelRef.current = model
        processorRef.current = processor
        transformersRef.current = transformers
        model = undefined

        setSegmentationStatus(SEGMENTATION_STATUS.LOAD_SUCCESS)
      } catch {
        await releaseModel(model)
        if (!cancelled) {
          setSegmentationStatus(SEGMENTATION_STATUS.LOAD_ERROR)
        }
      }
    })()
    segmentationLoadTask = load.then(
      () => undefined,
      () => undefined
    )
    return () => {
      cancelled = true
      decodeRequestRef.current += 1
      const currentModel = modelRef.current
      modelRef.current = undefined
      processorRef.current = undefined
      transformersRef.current = undefined
      imageInputRef.current = undefined
      imageProcessed.current = undefined
      imageEmbeddings.current = undefined
      void releaseModel(currentModel)
      setSegmentationStatus(undefined)
    }
  }, [showModal])

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      const model = modelRef.current
      const processor = processorRef.current
      const transformers = transformersRef.current
      try {
        if (
          cancelled ||
          !showModal ||
          !model ||
          !processor ||
          !transformers ||
          !url ||
          segmentationStatus === SEGMENTATION_STATUS.PROCESSING
        ) {
          return
        }
        setSegmentationStatus(SEGMENTATION_STATUS.PROCESSING)
        clearPoints()

        imageInputRef.current = await transformers.RawImage.fromURL(url)
        if (cancelled) {
          return
        }
        imageProcessed.current = await processor(imageInputRef.current)
        if (cancelled) {
          return
        }
        imageEmbeddings.current = await (model as any).get_image_embeddings(
          imageProcessed.current
        )
        if (cancelled) {
          return
        }

        setSegmentationStatus(SEGMENTATION_STATUS.PROCESSING_SUCCESS)
      } catch {
        if (!cancelled) {
          setSegmentationStatus(SEGMENTATION_STATUS.LOAD_ERROR)
        }
      }
    })()
    return () => {
      cancelled = true
      decodeRequestRef.current += 1
    }
  }, [url, modelRef.current, processorRef.current, showModal])

  function updateMaskOverlay(mask: RawImage, scores: Float32Array) {
    const maskCanvas = maskCanvasRef.current
    if (!maskCanvas) {
      return
    }
    const maskContext = maskCanvas.getContext('2d') as CanvasRenderingContext2D

    // Update canvas dimensions (if different)
    if (maskCanvas.width !== mask.width || maskCanvas.height !== mask.height) {
      maskCanvas.width = mask.width
      maskCanvas.height = mask.height
    }

    // Allocate buffer for pixel data
    const imageData = maskContext.createImageData(
      maskCanvas.width,
      maskCanvas.height
    )

    // Select best mask
    const numMasks = scores.length // 3
    let bestIndex = 0
    for (let i = 1; i < numMasks; ++i) {
      if (scores[i] > scores[bestIndex]) {
        bestIndex = i
      }
    }

    // Fill mask with colour
    const pixelData = imageData.data
    for (let i = 0; i < pixelData.length; ++i) {
      if (mask.data[numMasks * i + bestIndex] === 1) {
        const offset = 4 * i
        pixelData[offset] = 101 // r
        pixelData[offset + 1] = 204 // g
        pixelData[offset + 2] = 138 // b
        pixelData[offset + 3] = 255 // a
      }
    }

    // Draw image data to context
    maskContext.putImageData(imageData, 0, 0)
  }

  const decode = async (markPoints: MarkPoint[]) => {
    const requestId = ++decodeRequestRef.current
    const model = modelRef.current
    const transformers = transformersRef.current
    const processor = processorRef.current
    const embeddings = imageEmbeddings.current
    const processed = imageProcessed.current
    const stillCurrent = () =>
      modelRef.current === model && requestId === decodeRequestRef.current

    if (!markPoints.length && maskCanvasRef.current) {
      const maskContext = maskCanvasRef.current.getContext(
        '2d'
      ) as CanvasRenderingContext2D
      maskContext.clearRect(
        0,
        0,
        maskCanvasRef.current.width,
        maskCanvasRef.current.height
      )
      if (model && embeddings && processor && processed && transformers && stillCurrent()) {
        setSegmentationStatus(SEGMENTATION_STATUS.PROCESSING_SUCCESS)
      }
      return
    }

    if (!model || !embeddings || !processor || !processed || !transformers) return
    setSegmentationStatus(SEGMENTATION_STATUS.PROCESSING)

    try {
      // Prepare inputs for decoding
      const reshaped = processed.reshaped_input_sizes[0]
      const points = markPoints
        .map((x) => [x.position[0] * reshaped[1], x.position[1] * reshaped[0]])
        .flat(Infinity)
      const labels = markPoints.map((x) => BigInt(x.label)).flat(Infinity)

      const num_points = markPoints.length
      const input_points = new transformers.Tensor('float32', points, [1, 1, num_points, 2])
      const input_labels = new transformers.Tensor('int64', labels, [1, 1, num_points])

      // Generate the mask
      const { pred_masks, iou_scores } = await model({
        ...embeddings,
        input_points,
        input_labels
      })
      if (!stillCurrent()) {
        return
      }

      // Post-process the mask
      const masks = await (processor as any).post_process_masks(
        pred_masks,
        processed.original_sizes,
        processed.reshaped_input_sizes
      )
      if (!stillCurrent()) {
        return
      }

      updateMaskOverlay(transformers.RawImage.fromTensor(masks[0][0]), iou_scores.data)
      setSegmentationStatus(SEGMENTATION_STATUS.PROCESSING_SUCCESS)
    } catch {
      if (!stillCurrent()) {
        return
      }
      if (maskCanvasRef.current) {
        const maskContext = maskCanvasRef.current.getContext(
          '2d'
        ) as CanvasRenderingContext2D
        maskContext.clearRect(
          0,
          0,
          maskCanvasRef.current.width,
          maskCanvasRef.current.height
        )
      }
      setSegmentationStatus(SEGMENTATION_STATUS.PROCESSING_ERROR)
    }
  }

  const clamp = (x: number, min = 0, max = 1) => {
    return Math.max(Math.min(x, max), min)
  }

  const addPointAt = (x: number, y: number) => {
    if (!canPlaceSegmentationPoint(segmentationStatus)) return

    const existingPointIndex = markPoints.findIndex(
      (point) =>
        Math.abs(point.position[0] - x) < 0.01 &&
        Math.abs(point.position[1] - y) < 0.01 &&
        point.label === (pointStatus ? 1 : 0)
    )

    const newPoints = [...markPoints]
    if (existingPointIndex !== -1) {
      newPoints.splice(existingPointIndex, 1)
    } else {
      newPoints.push({
        position: [x, y],
        label: pointStatus ? 1 : 0
      })
    }

    setMarkPoints(newPoints)
    decode(newPoints)
  }

  const clickImage = (e: MouseEvent<HTMLDivElement>) => {
    setKeyboardFocus(false)
    const { clientX, clientY, currentTarget } = e
    const { left, top } = currentTarget.getBoundingClientRect()
    const x = clamp(
      (clientX - left + currentTarget.scrollLeft) / currentTarget.scrollWidth
    )
    const y = clamp(
      (clientY - top + currentTarget.scrollTop) / currentTarget.scrollHeight
    )
    addPointAt(x, y)
  }

  const handleCanvasKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!canPlaceSegmentationPoint(segmentationStatus)) return

    const action = getSegmentationKeyboardAction(
      keyboardPoint,
      event.key,
      event.shiftKey
    )
    if (!action) return

    event.preventDefault()
    setKeyboardFocus(true)
    if (action.type === 'move') {
      setKeyboardPoint(action.point)
      return
    }

    addPointAt(action.point[0], action.point[1])
  }

  const clearPoints = () => {
    setMarkPoints([])
    decode([])
  }

  const handleCancel = () => {
    if (isUploading) {
      return
    }
    setShowModal(false)
    clearPoints()
  }

  const uploadImage = async () => {
    const maskCanvas = maskCanvasRef.current
    if (!maskCanvas || !imageInputRef.current) {
      return
    }

    const image = new ImageElement()

    setSegmentationStatus(SEGMENTATION_STATUS.PROCESSING)
    setIsUploading(true)
    let uploadSucceeded = false
    try {
      if (!markPoints.length) {
        const addedCount = await image.addImage(url)
        if (!addedCount) {
          throw new Error('The image could not be added to the canvas.')
        }
      } else {
        const maskContext = maskCanvas.getContext(
          '2d'
        ) as CanvasRenderingContext2D

        const [w, h] = [maskCanvas.width, maskCanvas.height]

        // Get the mask pixel data (and use this as a buffer)
        const maskImageData = maskContext.getImageData(0, 0, w, h)

        // Create a new canvas to hold the cut-out
        const cutCanvas = new OffscreenCanvas(w, h)
        const cutContext = cutCanvas.getContext(
          '2d'
        ) as OffscreenCanvasRenderingContext2D

        // Copy the image pixel data to the cut canvas
        const maskPixelData = maskImageData.data
        const imagePixelData = imageInputRef.current.data

        for (let i = 0; i < w * h; ++i) {
          const sourceOffset = 3 * i // RGB
          const targetOffset = 4 * i // RGBA

          if (maskPixelData[targetOffset + 3] > 0) {
            // Only copy opaque pixels
            for (let j = 0; j < 3; ++j) {
              maskPixelData[targetOffset + j] = imagePixelData[sourceOffset + j]
            }
          }
        }
        cutContext.putImageData(maskImageData, 0, 0)

        const blob = await cutCanvas.convertToBlob()
        const croppedImage = await withObjectUrl(blob, cropTransparent)
        const addedCount = await image.addImage(croppedImage)
        if (!addedCount) {
          throw new Error('The segmented image could not be added to the canvas.')
        }
      }
      uploadSucceeded = true
    } catch (error) {
      console.error('Failed to add the segmented image.', error)
      setSegmentationStatus(SEGMENTATION_STATUS.PROCESSING_ERROR)
    } finally {
      setIsUploading(false)
    }

    if (uploadSucceeded) {
      setShowModal(false)
      clearPoints()
      cancelUploadImageModal()
    }
  }

  const cancelSegmentation = () => {
    if (!isUploading) {
      handleCancel()
    }
  }

  return (
    <Mask
      show={showModal}
      ariaLabel={t('operate.image')}
      clickMask={cancelSegmentation}
    >
      <div className="p-6 bg-base-100 text-base-content card shadow-xl overflow-auto">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 max-w-[60vw]">
          <button
            type="button"
            aria-label={t('cancel') as string}
            className="btn btn-ghost btn-outline btn-sm"
            disabled={isUploading}
            onClick={cancelSegmentation}
          >
            {t('cancel')}
          </button>
          <button
            type="button"
            aria-label={t('uploadImage.upload') as string}
            className="btn btn-primary btn-sm"
            disabled={isUploading || segmentationStatus !== SEGMENTATION_STATUS.PROCESSING_SUCCESS}
            onClick={uploadImage}
          >
            {t('uploadImage.upload')}
          </button>
          <button type="button" aria-label={t('uploadImage.clearPoints') as string} className="btn btn-primary btn-sm" disabled={isUploading} onClick={clearPoints}>
            {t('uploadImage.clearPoints')}
          </button>

          <div
            className={`flex items-center text-sm h-8 px-3 text-primary-content gap-x-2 rounded-lg transition-all font-semibold bg-[#65CC8A]`}
          >
            <button
              type="button"
              aria-label={t('uploadImage.positivePoint') as string}
              aria-pressed={pointStatus}
              disabled={isUploading}
              className={`btn btn-xs border-0 bg-transparent ${
                pointStatus ? 'text-primary-content' : 'text-[#00000020]'
              }`}
              onClick={() => setPointStatus(true)}
            >
              {t('uploadImage.positivePoint')}
            </button>

            <span className="swap swap-rotate pointer-events-none" aria-hidden="true">
              <input readOnly type="checkbox" aria-label={t('uploadImage.positivePoint') as string} checked={pointStatus} tabIndex={-1} />
              <PositiveIcon className="swap-on w-6 h-6 fill-[#FFD401]" />
              <NegativeIcon className="swap-off fill-[#F44237] w-6 h-6" />
            </span>

            <button
              type="button"
              aria-label={t('uploadImage.negativePoint') as string}
              aria-pressed={!pointStatus}
              disabled={isUploading}
              className={`btn btn-xs border-0 bg-transparent ${
                pointStatus ? 'text-[#00000020]' : 'text-primary-content'
              }`}
              onClick={() => setPointStatus(false)}
            >
              {t('uploadImage.negativePoint')}
            </button>
          </div>
        </div>
        <div className="text-xs text-base-content mt-2 max-w-[60vw] flex" role="status" aria-live="polite" aria-atomic="true">
          <Info size={14} className="shrink-0" />
          <span className="ml-1">{t(segmentationTip)}</span>
        </div>
        <div
          id="test-image-container"
          className={`relative mt-4 border border-base-content border-dashed rounded-lg h-[60vh] max-h-[500px] w-fit max-w-[60vw] overflow-y-hidden ${
            segmentationStatus === SEGMENTATION_STATUS.PROCESSING_SUCCESS
              ? 'overflow-x-auto'
              : 'overflow-x-hidden'
          }`}
          role="button"
          tabIndex={0}
          aria-label={t('uploadImage.segmentationCanvas') as string}
          aria-describedby="segmentation-keyboard-help"
          aria-disabled={!canPlaceSegmentationPoint(segmentationStatus)}
          onClick={clickImage}
          onFocus={() => setKeyboardFocus(true)}
          onBlur={() => setKeyboardFocus(false)}
          onKeyDown={handleCanvasKeyDown}
        >
          {isSegmentationBusy(segmentationStatus) && (
            <div className="absolute z-[3] top-0 left-0 w-full h-full bg-slate-400 bg-opacity-70 flex justify-center items-center" aria-hidden="true">
              <LoaderCircle size={32} className="animate-spin" aria-hidden="true" />
            </div>
          )}
          <div className="h-full w-max relative overflow-hidden">
            <img className="h-full max-w-none" src={url} alt={t('operate.image') as string} />

            <canvas
              ref={maskCanvasRef}
              className="absolute top-0 left-0 h-full w-full z-[1] opacity-60"
              aria-hidden="true"
            ></canvas>

            {markPoints.map((point, index) => {
              switch (point.label) {
                case 1:
                  return (
                    <PositiveIcon
                      key={index}
                      className="w-[24px] h-[24px] absolute z-[2] -ml-[13px] -mt-[14px] fill-[#FFD401]"
                      style={{
                        top: `${point.position[1] * 100}%`,
                        left: `${point.position[0] * 100}%`
                      }}
                    />
                  )
                case 0:
                  return (
                    <NegativeIcon
                      key={index}
                      className="w-[24px] h-[24px] absolute z-[2] -ml-[13px] -mt-[14px] fill-[#F44237]"
                      style={{
                        top: `${point.position[1] * 100}%`,
                        left: `${point.position[0] * 100}%`
                      }}
                    />
                  )
                default:
                  return null
              }
            })}
            {keyboardFocus && canPlaceSegmentationPoint(segmentationStatus) && (
              <span
                aria-hidden="true"
                className="pointer-events-none absolute z-[3] h-6 w-6 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-primary/50 shadow-lg ring-1 ring-black"
                style={{ left: `${keyboardPoint[0] * 100}%`, top: `${keyboardPoint[1] * 100}%` }}
              />
            )}
          </div>
        </div>
        <span id="segmentation-keyboard-help" className="sr-only">
          {t('uploadImage.segmentationKeyboardHelp') as string}
        </span>
      </div>
    </Mask>
  )
}

export default ImageSegmentation
