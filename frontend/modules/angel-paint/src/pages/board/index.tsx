import React, { useEffect, useMemo, useRef, useState } from 'react'
import * as fabric from 'fabric'
import useFileStore, { DEFAULT_BACKGROUND_SORT, useCurrentFile } from '@/store/files'
import useBoardStore from '@/store/board'
import {
  getFilePersistenceStatus,
  hasFileHydrationFailed,
  hasFilePersistFailed,
  subscribeFilePersistFailed,
  subscribeFilePersistenceStatus,
  type FilePersistenceStatus
} from '@/store/fileHydration'
import { paintBoard } from '@/core/paintBoard'
import Toast from '@/components/toast'

import ToolPanel from '@/components/toolPanel'
import HelpArea from '@/components/helpArea'
import BoardOperation from '@/components/boardOperation'
import BackgroundColor from '@/components/background/backgroundColor'
import BackgroundImage from '@/components/background/backgroundImage'
import BackgroundCamera from '@/components/background/backgroundCamera'
import { getBackgroundLayerOrder } from '@/components/background/layerOrder'
import { isBuiltInTemplateOutline, shouldClearTemplateBackground } from './templateOutline'
import { clearFabricCanvasBackground } from './canvasBackground'

const fitOutline = (image: fabric.Image, canvas: fabric.Canvas) => {
  const width = canvas.getWidth()
  const height = canvas.getHeight()
  const scale = Math.min(width / image.width!, height / image.height!) * 0.58
  image.set({ left: width / 2, top: height / 2, scaleX: scale, scaleY: scale })
  canvas.renderAll()
}

const Board: React.FC<{
  outlineUrl?: string
  onPersistenceStatus?: (status: FilePersistenceStatus) => void
}> = ({ outlineUrl, onPersistenceStatus }) => {
  const canvasEl = useRef<HTMLCanvasElement>(null)
  const [canvasLoaded, setCanvasLoaded] = useState(false)
  const [hydrationFailed, setHydrationFailed] = useState(false)
  const [persistFailed, setPersistFailed] = useState(false)
  const [outlineFailed, setOutlineFailed] = useState(false)
  const appliedOutline = useRef<fabric.Image | null>(null)
  const currentFile = useCurrentFile()
  const backgroundSort = useMemo(() => {
    return getBackgroundLayerOrder(currentFile?.backgroundSort || DEFAULT_BACKGROUND_SORT)
  }, [currentFile?.backgroundSort])

  useEffect(() => subscribeFilePersistFailed(() => setPersistFailed(true)), [])

  useEffect(() => {
    if (!onPersistenceStatus) return
    onPersistenceStatus(getFilePersistenceStatus())
    return subscribeFilePersistenceStatus(onPersistenceStatus)
  }, [onPersistenceStatus])

  useEffect(() => {
    let cancelled = false
    if (canvasEl.current) {
      paintBoard
        .initCanvas(canvasEl.current as HTMLCanvasElement)
        .then((loaded) => {
          if (cancelled) {
            return
          }
          setHydrationFailed(hasFileHydrationFailed())
          setPersistFailed(hasFilePersistFailed())
          if (loaded) {
            setCanvasLoaded(true)
          }
        })
    }
    return () => {
      cancelled = true
      paintBoard.removeCanvas()
    }
  }, [])

  useEffect(() => {
    if (!canvasLoaded) return
    const canvas = paintBoard.canvas
    if (!canvas) return
    if (!outlineUrl) {
      const previousOutline = appliedOutline.current
      appliedOutline.current = null
      setOutlineFailed(false)
      const savedBackground = canvas.backgroundImage
      const shouldClearCanvasOutline = shouldClearTemplateBackground(
        previousOutline,
        savedBackground,
        window.location.origin
      )
      const shouldClearStoredOutline = isBuiltInTemplateOutline(
        currentFile?.backgroundImage,
        window.location.origin
      )
      let canvasChanged = false
      if (shouldClearCanvasOutline || shouldClearStoredOutline) {
        if (shouldClearCanvasOutline) {
          canvas.backgroundImage = undefined
          canvasChanged = true
        }
        if (shouldClearStoredOutline && currentFile) {
          useFileStore.getState().updateBackgroundImage('', currentFile.id)
        }
        canvasChanged = true
      }
      // Background layers are rendered behind Fabric in the DOM. Keep Fabric
      // transparent so users can see the selected color or image underneath.
      canvasChanged = clearFabricCanvasBackground(canvas) || canvasChanged
      if (canvasChanged) {
        canvas.renderAll()
        paintBoard.flushCurrentFile()
      }
      return
    }

    let cancelled = false
    let loaded = false
    let loadedImage: fabric.Image | null = null
    const resizeOutline = () => {
      const activeCanvas = paintBoard.canvas
      if (!cancelled && activeCanvas && loadedImage) fitOutline(loadedImage, activeCanvas)
    }
    window.addEventListener('resize', resizeOutline)
    window.addEventListener('orientationchange', resizeOutline)
    setOutlineFailed(false)
    const controller = new AbortController()
    const timeout = window.setTimeout(() => {
      if (!cancelled && !loaded) setOutlineFailed(true)
    }, 5000)
    void fabric.Image.fromURL(outlineUrl, {
      crossOrigin: 'anonymous',
      signal: controller.signal
    }).then((image) => {
      if (cancelled) return
      if (!paintBoard.canvas || !image?.width || !image.height) {
        loaded = true
        window.clearTimeout(timeout)
        setOutlineFailed(true)
        return
      }
      loaded = true
      window.clearTimeout(timeout)
      const activeCanvas = paintBoard.canvas
      image.set({
        originX: 'center', originY: 'center',
        selectable: false, evented: false,
        objectCaching: false
      })
      loadedImage = image
      appliedOutline.current = image
      fitOutline(image, activeCanvas)
      // The stage itself supplies the white default. Leaving the Fabric
      // canvas transparent keeps the optional DOM background layers visible.
      clearFabricCanvasBackground(activeCanvas)
      activeCanvas.backgroundImage = image
      resizeOutline()
      activeCanvas.renderAll()
      paintBoard.flushCurrentFile()
      setOutlineFailed(false)
    }).catch(() => {
      if (cancelled) return
      loaded = true
      window.clearTimeout(timeout)
      setOutlineFailed(true)
    })
    return () => {
      cancelled = true
      controller.abort()
      window.clearTimeout(timeout)
      window.removeEventListener('resize', resizeOutline)
      window.removeEventListener('orientationchange', resizeOutline)
    }
  }, [canvasLoaded, currentFile?.backgroundImage, currentFile?.id, outlineUrl])

  return (
    <div>
      <div className="angel-canvas-stage flex justify-center items-center relative z-[0]">
        <canvas
          className="w-full h-full block relative z-[3]"
          ref={canvasEl}
        ></canvas>
        {backgroundSort.map((type, stackingOrder) => {
          switch (type) {
            case 'image':
              return <BackgroundImage key={type} stackingOrder={stackingOrder} />
            case 'color':
              return <BackgroundColor key={type} stackingOrder={stackingOrder} />
            case 'camera':
              return <BackgroundCamera key={type} stackingOrder={stackingOrder} />
          }
        })}
      </div>
      {hydrationFailed && (
        <Toast message="tip.fileHydrationFail" type="error" />
      )}
      {persistFailed && <Toast message="tip.filePersistFail" type="error" />}
      {outlineFailed && <Toast message="Не удалось загрузить контур. Проверь соединение и выбери его ещё раз." type="error" />}
      {canvasLoaded && (
        <>
          <ToolPanel />
          <HelpArea />
          <BoardOperation />
        </>
      )}
    </div>
  )
}

export default Board
