import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import useCameraStore from '@/store/camera'

import { Camera, Settings2 } from 'lucide-react'
import DisplayConfig from './displayConfig'
import Toast from '../toast'
import CountDown from './countDown'

const CameraConfig = () => {
  const { t } = useTranslation()
  const { openCamera, updateOpenCamera, pauseCamera, updatePauseCamera } =
    useCameraStore()
  const [showCameraTip, updateShowCameraTip] = useState(false)
  const [openCameraCountdown, setOpenCameraCountdown] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!menuOpen) return

    const handlePointerDown = (event: PointerEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) setMenuOpen(false)
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      setMenuOpen(false)
      triggerRef.current?.focus()
    }

    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [menuOpen])

  const handleOpenCamera = async () => {
    const status = await navigator?.permissions?.query({
      name: 'camera'
    })

    if (status?.state === 'denied') {
      updateShowCameraTip(true)
      setTimeout(() => {
        updateShowCameraTip(false)
      }, 2000)
      return
    }

    updateOpenCamera(!openCamera)
  }

  const handleCountDown = () => {
    if (pauseCamera) {
      updatePauseCamera(false)
    } else {
      setOpenCameraCountdown(true)
    }
  }

  const handleCountDownDone = () => {
    updatePauseCamera(true)
    setOpenCameraCountdown(false)
  }

  return (
    <div
      ref={menuRef}
      className={`dropdown dropdown-top w-7 h-7 ml-2 ${menuOpen ? 'dropdown-open' : ''}`}
    >
      <button
        ref={triggerRef}
        type="button"
        className="angel-camera-trigger"
        aria-label={`${t('camera.options')}. ${t(openCamera ? 'camera.statusOn' : 'camera.statusOff')}`}
        aria-haspopup="true"
        aria-expanded={menuOpen}
        aria-controls="camera-settings-menu"
        title={`${t('camera.options')}. ${t(openCamera ? 'camera.statusOn' : 'camera.statusOff')}`}
        onClick={() => setMenuOpen((open) => !open)}
      >
        <Camera aria-hidden="true" size={16} />
        <span className={`angel-camera-status ${openCamera ? 'is-on' : ''}`} aria-hidden="true" />
      </button>
      <ul
        id="camera-settings-menu"
        aria-hidden={!menuOpen}
        inert={!menuOpen}
        className="dropdown-content menu rounded-box z-[11] shadow"
      >
        <li>
          <label className="label cursor-pointer flex items-center justify-start gap-x-2 w-36">
            <span className="shrink-0">{t('camera.openCamera')}</span>
            <input
              type="checkbox"
              aria-label={t('camera.openCamera')}
              className="toggle toggle-sm toggle-primary angel-camera-toggle"
              checked={openCamera}
              onChange={handleOpenCamera}
            />
          </label>
        </li>
        {openCamera && (
          <li>
            <label className="label cursor-pointer flex items-center justify-start gap-x-2 w-36">
              <span className="shrink-0">{t('camera.freezeFrame')}</span>
              <input
                type="checkbox"
                aria-label={t('camera.freezeFrame')}
                className="toggle toggle-sm toggle-primary angel-camera-toggle"
                checked={pauseCamera}
                onChange={() => handleCountDown()}
              />
            </label>
          </li>
        )}
        <li>
          <button
            type="button"
            aria-label={t('camera.displayConfig.title')}
            className="p-1 gap-x-1"
            onClick={() => {
              setMenuOpen(false)
              ;(
                document.getElementById(
                  'display-config-modal'
                ) as HTMLDialogElement
              )?.showModal()
            }}
          >
            <span className="text-nowrap">
              {t('camera.displayConfig.title')}
            </span>
            <Settings2 size={20} />
          </button>
        </li>
      </ul>
      <DisplayConfig />

      {showCameraTip && (
        <Toast message="tip.cameraPermissionDenied" type="error" />
      )}

      {/* countdown animation */}
      {openCameraCountdown && (
        <CountDown onDone={() => handleCountDownDone()} />
      )}
    </div>
  )
}

export default CameraConfig
