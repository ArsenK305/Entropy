import { useTranslation } from 'react-i18next'
import { useRef } from 'react'
import { useDialogFocus } from '@/hooks/useDialogFocus'

interface IProps {
  count: number
  keepCurrent: boolean
  onConfirm: () => void
  onClose: () => void
}

const DeleteFileModal: React.FC<IProps> = ({
  count,
  keepCurrent,
  onConfirm,
  onClose
}) => {
  const { t } = useTranslation()
  const blocked = count <= 0
  const returnFocusRef = useRef<HTMLElement | null>(null)
  const dialogRef = useDialogFocus<HTMLDivElement>(true, onClose, returnFocusRef)

  return (
      <div className="modal modal-open z-[80]">
      <div ref={dialogRef} tabIndex={-1} className="modal-box relative flex flex-col items-center justify-center" role="dialog" aria-modal="true" aria-labelledby="delete-files-title">
        <h3 id="delete-files-title" className="text-center text-lg font-bold">
          {blocked
            ? t('deleteFileModal.keepOne')
            : t('deleteFileModal.title', { count })}
        </h3>
        {!blocked && keepCurrent && (
          <p className="mt-3 text-center text-sm text-slate-500">
            {t('deleteFileModal.keepCurrent')}
          </p>
        )}
        <div className="mt-10 flex w-64 justify-between">
          {!blocked && (
            <button
              type="button"
              className="btn btn-active btn-primary btn-sm w-2/5"
              aria-label={t('confirm') || undefined}
              onClick={onConfirm}
            >
              {t('confirm')}
            </button>
          )}
          <button
            type="button"
            className={`btn btn-active btn-ghost btn-sm ${
              blocked ? 'w-full' : 'w-2/5'
            }`}
            aria-label={blocked ? t('confirm') || undefined : t('cancel') || undefined}
            onClick={onClose}
          >
            {blocked ? t('confirm') : t('cancel')}
          </button>
        </div>
      </div>
      <form method="dialog" className="modal-backdrop">
        <button type="button" onClick={onClose}>
          close
        </button>
      </form>
    </div>
  )
}

export default DeleteFileModal
