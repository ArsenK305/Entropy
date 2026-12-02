import { ChangeEvent, useRef, useState } from 'react'
import useFileStore, { useCurrentFile } from '@/store/files'
import { useTranslation } from 'react-i18next'
import { paintBoard } from '@/core/paintBoard'
import { isImageFileTooLarge, limitImageDataUrl } from '@/core/utils/imageLimit'
import { notifyImageDrop } from '@/core/event/imageDrop'
import { readFileAsDataUrl } from '@/core/utils/readFileAsDataUrl'
import {
  canWriteFile,
  shouldCommitDeferredCanvasWrite
} from '@/core/session/canvasWrite'

import { ImageUp, GripVertical, Trash2 } from 'lucide-react'
import UploadSuccessIcon from '@/components/icons/uploadSuccess.svg?react'
import UploadImage from '@/components/uploadImage/lazy'

const BackgroundConfig = () => {
  const { t } = useTranslation()
  const { updateBackgroundImage, updateBackgroundImageOpacity } = useFileStore()
  const currentFile = useCurrentFile()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [uploadImageURL, setUploadImageURL] = useState('')
  const [showUploadModal, setShowUploadModal] = useState(false)

  if (!currentFile) {
    return null
  }

  // upload background image file
  const uploadImageFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    const input = e.currentTarget
    if (!file) {
      return
    }
    if (isImageFileTooLarge(file.size)) {
      notifyImageDrop('tip.uploadImageTooLarge')
      input.value = ''
      return
    }

    try {
      setUploadImageURL(await readFileAsDataUrl(file))
      setShowUploadModal(true)
    } catch {
      notifyImageDrop('tip.dropImageReadFail')
    } finally {
      input.value = ''
    }
  }

  const handleUploadImage = async (imageUrl: string): Promise<boolean> => {
    if (!imageUrl) {
      return false
    }
    const canvas = paintBoard.canvas
    const fileId = paintBoard.canvasFileId
    const generation = paintBoard.getLoadGeneration()
    if (
      !shouldCommitDeferredCanvasWrite({
        canvasMatches: !!canvas,
        generationMatches: true,
        canWrite: canWriteFile(fileId, fileId),
        historyApplying: false
      })
    ) {
      return false
    }
    const limited = await limitImageDataUrl(imageUrl)
    if (
      !canWriteFile(paintBoard.canvasFileId, fileId) ||
      !shouldCommitDeferredCanvasWrite({
        canvasMatches: !!canvas && paintBoard.canvas === canvas,
        generationMatches: paintBoard.getLoadGeneration() === generation,
        canWrite: true,
        historyApplying: false
      }) ||
      !useFileStore.getState().files.some((file) => file.id === fileId)
    ) {
      return false
    }
    updateBackgroundImage(limited, fileId)
    return true
  }

  return (
    <div className="flex items-center w-full group">
      <div className="flex items-center gap-1 shrink-0">
        <button
          type="button"
          aria-label={t('uploadImage.uploadBackground')}
          title={t('uploadImage.uploadBackground')}
          className="rounded hover:bg-base-200"
          onClick={() => fileInputRef.current?.click()}
        >
          {currentFile.backgroundImage ? (
            <UploadSuccessIcon className="w-5 h-5 object-contain" />
          ) : (
            <ImageUp aria-hidden="true" className="text-primary" size={20} />
          )}
        </button>
        {currentFile.backgroundImage && (
          <button
            type="button"
            aria-label={t('uploadImage.clearBackground')}
            title={t('uploadImage.clearBackground')}
            className="rounded p-0.5 text-error hover:bg-base-200"
            onClick={() => updateBackgroundImage('')}
          >
            <Trash2 aria-hidden="true" size={15} />
          </button>
        )}
      </div>
      <input
        type="file"
        id="background-image-upload"
        ref={fileInputRef}
        accept=".jpeg, .jpg, .png"
        className="hidden"
        aria-label={t('uploadImage.uploadBackground')}
        onChange={uploadImageFile}
      />
      <div className="divider divider-horizontal mx-1"></div>
      <input
        className="range range-primary range-xs w-32"
        type="range"
        min="0"
        max="1"
        step="0.01"
        value={String(currentFile.backgroundImageOpacity)}
        aria-label={t('uploadImage.backgroundOpacity')}
        onChange={(e) => {
          updateBackgroundImageOpacity(Number(e.target.value))
        }}
      />
      <GripVertical
        size={20}
        color="#66CC8A"
        className="drag-background-config-handle cursor-pointer ml-auto hidden xs:inline-block group-hover:inline-block"
      />

      <UploadImage
        url={uploadImageURL}
        showModal={showUploadModal}
        setShowModal={setShowUploadModal}
        handleUploadImage={handleUploadImage}
      />
    </div>
  )
}

export default BackgroundConfig
