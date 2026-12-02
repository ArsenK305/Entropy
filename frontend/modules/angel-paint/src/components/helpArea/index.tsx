import React from 'react'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'

import { Info } from 'lucide-react'
import ZoomInfo from '../zoomInfo'
import CameraConfig from '../cameraConfig'
import HelpModal from './helpModal'

const HelpArea: React.FC = () => {
  const { t } = useTranslation()
  const helpTriggerRef = useRef<HTMLButtonElement>(null)

  return (
    <>
      <div className="z-[4] fixed angel-help-panel flex flex-row justify-center items-center px-2.5 py-1.5 rounded-full">
        <button
          ref={helpTriggerRef}
          type="button"
          className="angel-help-trigger"
          aria-label={t('helpInfo.open')}
          onClick={() => {
            ;(
              document.getElementById('help-modal') as HTMLDialogElement
            ).showModal()
          }}
        >
          <Info aria-hidden="true" size={16} />
        </button>
        <ZoomInfo />
        <CameraConfig />
      </div>

      <HelpModal returnFocusRef={helpTriggerRef} />
    </>
  )
}

export default HelpArea
