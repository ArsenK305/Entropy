import { paintBoard } from '@/core/paintBoard'
import { CSSProperties, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

const ZoomInfo = () => {
  const { t } = useTranslation()
  const [zoomValue, setZoomValue] = useState(
    paintBoard.evnet?.zoomEvent.handleZoomPercentage(false)
  )
  useEffect(() => {
    paintBoard.evnet?.zoomEvent.setZoomHook((num: number) => {
      setZoomValue(num)
    })
  }, [setZoomValue])

  return (
    <button
      type="button"
      className="radial-progress angel-zoom-reset ml-2"
      aria-label={t('helpInfo.boardOperations.resetZoom')}
      title={t('helpInfo.boardOperations.resetZoom')}
      style={
        {
          '--value': zoomValue,
          '--size': '1.1rem',
          '--thickness': '0.2rem'
        } as CSSProperties
      }
      onClick={() => paintBoard.evnet?.zoomEvent.resetZoom()}
    >
      <span className="sr-only">{zoomValue}%</span>
    </button>
  )
}

export default ZoomInfo
