import { useState, FC, useRef, useEffect, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { PreTrainedModel, Processor } from '@huggingface/transformers'
import { cropTransparent } from '@/utils/cropTransparent'
import { releaseModel, whenModelReleased } from './releaseModel'
import { configureLocalOnnxRuntime } from './configureOnnxRuntime'

import { Info } from 'lucide-react'
import Mask from '@/components/mask'
import ImageSegmentation from './imageSegmentation'

interface IProps {
  url: string
  showModal: boolean
  setShowModal: (show: boolean) => void
  handleUploadImage: (image: string) => Promise<boolean>
}

const REMOVE_BACKGROUND_STATUS = {
  LOADING: 0,
  NO_SUPPORT_WEBGPU: 1,
  LOAD_ERROR: 2,
  LOAD_SUCCESS: 3,
  PROCESSING: 4,
  PROCESSING_SUCCESS: 5,
  PROCESSING_ERROR: 6
}

type RemoveBackgroundStatusType =
  (typeof REMOVE_BACKGROUND_STATUS)[keyof typeof REMOVE_BACKGROUND_STATUS]

// Survives closing the dialog so a new open waits for the cancelled load to release.
let backgroundLoadTask: Promise<void> = Promise.resolve()

interface BackgroundLoad {
  session: number
  promise: Promise<boolean>
}

const UploadImage: FC<IProps> = ({
  url,
  showModal,
  setShowModal,
  handleUploadImage
}) => {
  const { t } = useTranslation()
  const [showImageSegmentationModal, setShowImageSegmentationModal] =
    useState(false)

  const [removeBackgroundStatus, setRemoveBackgroundStatus] =
    useState<RemoveBackgroundStatusType | undefined>(undefined)
  const [processedImage, setProcessedImage] = useState('')
  const [showOriginImage, setShowOriginImage] = useState(true)
  const [isUploading, setIsUploading] = useState(false)
  const [uploadError, setUploadError] = useState(false)

  const modelRef = useRef<PreTrainedModel | undefined>(undefined)
  const processorRef = useRef<Processor | undefined>(undefined)
  const transformersRef = useRef<
    typeof import('@huggingface/transformers') | undefined
  >(undefined)
  const sessionRef = useRef(0)
  const backgroundLoadPromiseRef = useRef<BackgroundLoad | undefined>(undefined)

  const removeBackgroundBtnTip = useMemo(() => {
    switch (removeBackgroundStatus) {
      case REMOVE_BACKGROUND_STATUS.LOADING:
        return 'uploadImage.removeBackgroundLoading'
      case REMOVE_BACKGROUND_STATUS.NO_SUPPORT_WEBGPU:
        return 'uploadImage.removeBackgroundGpuTip'
      case REMOVE_BACKGROUND_STATUS.LOAD_ERROR:
        return 'uploadImage.removeBackgroundFailed'
      case REMOVE_BACKGROUND_STATUS.LOAD_SUCCESS:
        return 'uploadImage.removeBackgroundSuccess'
      case REMOVE_BACKGROUND_STATUS.PROCESSING:
        return 'uploadImage.removeBackgroundProcessing'
      case REMOVE_BACKGROUND_STATUS.PROCESSING_SUCCESS:
        return 'uploadImage.removeBackgroundProcessingSuccess'
      case REMOVE_BACKGROUND_STATUS.PROCESSING_ERROR:
        return 'uploadImage.removeBackgroundProcessingFailed'
      default:
        return ''
    }
  }, [removeBackgroundStatus])

  useEffect(() => {
    if (!showModal) {
      return
    }
    setUploadError(false)
    return () => {
      sessionRef.current += 1
      const currentModel = modelRef.current
      modelRef.current = undefined
      processorRef.current = undefined
      transformersRef.current = undefined
      void releaseModel(currentModel)
      setRemoveBackgroundStatus(undefined)
    }
  }, [showModal])

  const ensureBackgroundModel = async (session: number): Promise<boolean> => {
    if (modelRef.current && processorRef.current && transformersRef.current) {
      return true
    }

    const pendingLoad = backgroundLoadPromiseRef.current
    if (pendingLoad) {
      const loaded = await pendingLoad.promise
      if (session !== sessionRef.current) {
        return false
      }
      if (loaded && modelRef.current && processorRef.current && transformersRef.current) {
        return true
      }
      // A load from this dialog already failed. Let the user retry explicitly.
      if (pendingLoad.session === session) {
        return false
      }
    }

    const gpu =
      typeof navigator === 'undefined'
        ? undefined
        : (navigator as Navigator & { gpu?: unknown }).gpu
    if (!gpu) {
      setRemoveBackgroundStatus(REMOVE_BACKGROUND_STATUS.NO_SUPPORT_WEBGPU)
      return false
    }

    setRemoveBackgroundStatus(REMOVE_BACKGROUND_STATUS.LOADING)
    const previousLoad = backgroundLoadTask
    const loadPromise = (async (): Promise<boolean> => {
      let model: PreTrainedModel | undefined
      try {
        await previousLoad
        await whenModelReleased()
        if (session !== sessionRef.current) {
          return false
        }
        if (modelRef.current && processorRef.current && transformersRef.current) {
          return true
        }

        const transformers = await import('@huggingface/transformers')
        if (session !== sessionRef.current) {
          return false
        }
        const { env, AutoModel, AutoProcessor } = transformers
        const modelId = 'Xenova/modnet'
        configureLocalOnnxRuntime(env)
        model = await AutoModel.from_pretrained(modelId, { device: 'webgpu' })
        const processor = await AutoProcessor.from_pretrained(modelId)
        if (session !== sessionRef.current) {
          await releaseModel(model)
          model = undefined
          return false
        }

        modelRef.current = model
        processorRef.current = processor
        transformersRef.current = transformers
        model = undefined
        setRemoveBackgroundStatus(REMOVE_BACKGROUND_STATUS.LOAD_SUCCESS)
        return true
      } catch {
        await releaseModel(model)
        if (session === sessionRef.current) {
          setRemoveBackgroundStatus(REMOVE_BACKGROUND_STATUS.LOAD_ERROR)
        }
        return false
      }
    })()
    const load: BackgroundLoad = { session, promise: loadPromise }
    backgroundLoadPromiseRef.current = load
    backgroundLoadTask = loadPromise.then(
      () => undefined,
      () => undefined
    )

    try {
      return await loadPromise
    } finally {
      if (backgroundLoadPromiseRef.current?.promise === loadPromise) {
        backgroundLoadPromiseRef.current = undefined
      }
    }
  }

  const handleCancel = () => {
    setShowModal(false)
    setShowImageSegmentationModal(false)
    setShowOriginImage(true)
    setProcessedImage('')
    setUploadError(false)
  }

  const processImages = async () => {
    setUploadError(false)
    if (processedImage) {
      setShowOriginImage(!showOriginImage)
      return
    }

    const session = sessionRef.current
    const modelLoaded = await ensureBackgroundModel(session)
    if (!modelLoaded || session !== sessionRef.current) {
      return
    }

    const model = modelRef.current
    const processor = processorRef.current
    const transformers = transformersRef.current

    if (!model || !processor || !transformers) {
      return
    }

    setRemoveBackgroundStatus(REMOVE_BACKGROUND_STATUS.PROCESSING)

    try {
      const stillCurrent = () => session === sessionRef.current
      // Load image
      const img = await transformers.RawImage.fromURL(url)
      if (!stillCurrent()) {
        return
      }

      // Pre-process image
      const { pixel_values } = await processor(img)
      if (!stillCurrent()) {
        return
      }

      // Predict alpha matte
      const { output } = await model({ input: pixel_values })
      if (!stillCurrent()) {
        return
      }

      const maskData = (
        await transformers.RawImage.fromTensor(output[0].mul(255).to('uint8')).resize(
          img.width,
          img.height
        )
      ).data
      if (!stillCurrent()) {
        return
      }

      // Create new canvas
      const canvas = document.createElement('canvas')
      canvas.width = img.width
      canvas.height = img.height
      const ctx = canvas.getContext('2d') as CanvasRenderingContext2D

      // Draw original image output to canvas
      ctx.drawImage(img.toCanvas(), 0, 0)

      // Update alpha channel
      const pixelData = ctx.getImageData(0, 0, img.width, img.height)
      for (let i = 0; i < maskData.length; ++i) {
        pixelData.data[4 * i + 3] = maskData[i]
      }
      ctx.putImageData(pixelData, 0, 0)

      setProcessedImage(canvas.toDataURL('image/png'))
      setRemoveBackgroundStatus(REMOVE_BACKGROUND_STATUS.PROCESSING_SUCCESS)
      setShowOriginImage(false)
    } catch {
      if (session !== sessionRef.current) {
        return
      }
      setRemoveBackgroundStatus(REMOVE_BACKGROUND_STATUS.PROCESSING_ERROR)
    }
  }

  const clickUploadImage = async () => {
    if (isUploading || (!showOriginImage && !processedImage)) {
      return
    }

    setIsUploading(true)
    setUploadError(false)
    try {
      const imageToAdd = showOriginImage ? url : await cropTransparent(processedImage)
      const wasAdded = await handleUploadImage(imageToAdd)
      if (!wasAdded) {
        throw new Error('The image could not be added to the canvas.')
      }
      handleCancel()
    } catch (error) {
      console.error('Failed to prepare the image for upload.', error)
      setUploadError(true)
    } finally {
      setIsUploading(false)
    }
  }

  const cancelUploadImage = () => {
    if (!isUploading) {
      handleCancel()
    }
  }

  return (
    <Mask
      show={showModal}
      ariaLabel={t('operate.image')}
      clickMask={cancelUploadImage}
    >
      <div className="p-6 bg-base-100 text-base-content card shadow-xl overflow-auto">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 w-[50vw] max-w-[400px]">
          <button
            type="button"
            aria-label={t('cancel') as string}
            className="btn btn-ghost btn-outline btn-sm"
            disabled={isUploading}
            onClick={cancelUploadImage}
          >
            {t('cancel')}
          </button>
          <button type="button" aria-label={t(isUploading ? 'uploadImage.uploadProcessing' : 'uploadImage.upload') as string} className="btn btn-primary btn-sm" disabled={isUploading} onClick={clickUploadImage}>
            {t(isUploading ? 'uploadImage.uploadProcessing' : 'uploadImage.upload')}
          </button>
          <button
            type="button"
            aria-label={(showOriginImage ? t('uploadImage.removeBackground') : t('uploadImage.restore')) as string}
            disabled={isUploading || ![
              REMOVE_BACKGROUND_STATUS.LOAD_SUCCESS,
              REMOVE_BACKGROUND_STATUS.PROCESSING_SUCCESS,
              REMOVE_BACKGROUND_STATUS.PROCESSING_ERROR,
              REMOVE_BACKGROUND_STATUS.LOAD_ERROR,
              undefined
            ].includes(removeBackgroundStatus)}
            className={`btn btn-primary btn-sm ${
              ![
                REMOVE_BACKGROUND_STATUS.LOAD_SUCCESS,
                REMOVE_BACKGROUND_STATUS.PROCESSING_SUCCESS,
                REMOVE_BACKGROUND_STATUS.PROCESSING_ERROR,
                REMOVE_BACKGROUND_STATUS.LOAD_ERROR,
                undefined
              ].includes(removeBackgroundStatus)
                ? 'btn-disabled'
                : ''
            }`}
            onClick={processImages}
          >
            {showOriginImage
              ? t('uploadImage.removeBackground')
              : t('uploadImage.restore')}
          </button>
          <button
            type="button"
            aria-label={t('uploadImage.imageSegmentation') as string}
            className="btn btn-sm btn-primary"
            disabled={isUploading}
            onClick={() => setShowImageSegmentationModal(true)}
          >
            {t('uploadImage.imageSegmentation')}
          </button>
        </div>
        <div className={`text-xs mt-2 w-[50vw] max-w-[400px] flex ${removeBackgroundStatus === REMOVE_BACKGROUND_STATUS.PROCESSING_ERROR ? 'text-error' : 'text-base-content'}`} role="status" aria-live="polite" aria-atomic="true" aria-busy={isUploading}>
          <Info size={14} className="shrink-0" />
          <span className="ml-1">{t(isUploading ? 'uploadImage.uploadProcessing' : removeBackgroundBtnTip)}</span>
        </div>
        {uploadError && (
          <p className="mt-2 text-sm text-error" role="alert">
            {t('uploadImage.uploadFailed')}
          </p>
        )}
        <div className="relative mt-4 border border-base-content border-dashed rounded-lg overflow-hidden">
          <img
            className={`w-[50vw] max-w-[400px] h-[50vh] max-h-[400px] transition-opacity duration-300 object-contain ${
              showOriginImage ? 'opacity-100' : 'opacity-0'
            }`}
            src={url}
            alt={showOriginImage ? t('uploadImage.originalPreview') as string : ''}
            aria-hidden={!showOriginImage}
          />
          {processedImage && (
            <img
              className={`w-full h-full absolute top-0 left-0 z-[2] transition-opacity duration-300 object-contain ${
                showOriginImage ? 'opacity-0' : 'opacity-100'
              }`}
              src={processedImage}
              alt={!showOriginImage ? t('uploadImage.processedPreview') as string : ''}
              aria-hidden={showOriginImage}
            />
          )}
        </div>

        <ImageSegmentation
          url={url}
          showModal={showImageSegmentationModal}
          setShowModal={setShowImageSegmentationModal}
          cancelUploadImageModal={handleCancel}
        />
      </div>
    </Mask>
  )
}

export default UploadImage
