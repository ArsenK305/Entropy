import React, { FC, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useDialogFocus } from '@/hooks/useDialogFocus'

interface IProps {
  show: boolean
  clickMask: () => void
  ariaLabel: string
  children?: React.ReactNode
}

const Mask: FC<IProps> = ({ show, clickMask, ariaLabel, children }) => {
  const { t } = useTranslation()
  const returnFocusRef = useRef<HTMLElement | null>(null)
  const dialogRef = useDialogFocus<HTMLElement>(show, clickMask, returnFocusRef)
  return (
    <div
      className={`fixed top-0 left-0 right-0 bottom-0 bg-black z-50 bg-opacity-75 ${
        show ? 'block' : 'hidden'
      }`}
    >
      <button
        type="button"
        aria-label={t('cancel') as string}
        className="absolute inset-0 border-0 bg-transparent"
        onClick={clickMask}
      />
      <section
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={ariaLabel}
        className="absolute top-1/2 left-1/2 -translate-x-2/4 -translate-y-2/4"
      >
        {children}
      </section>
    </div>
  )
}

export default Mask
