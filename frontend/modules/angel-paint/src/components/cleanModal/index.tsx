import { paintBoard } from '@/core/paintBoard'
import { useTranslation } from 'react-i18next'

interface IProps {
  onClose: () => void
}

const CleanModal = ({ onClose }: IProps) => {
  const { t } = useTranslation()

  // clean the current canvas
  const clean = () => {
    paintBoard.history?.clean()
  }

  return (
    <div className="modal modal-open z-[80]">
      <button
        type="button"
        className="modal-backdrop"
        aria-label={t('cancel')}
        onClick={onClose}
      />
      <section
        className="modal-box relative flex flex-col items-center justify-center"
        role="dialog"
        aria-modal="true"
        aria-labelledby="clean-modal-title"
      >
        <h2 id="clean-modal-title" className="text-center text-lg font-bold">
          {t('cleanModal.title')}
        </h2>
        <div className="mt-10 flex w-64 justify-between">
          <button
            type="button"
            className="btn btn-active btn-primary btn-sm w-2/5"
          aria-label={t('confirm') || undefined}
            onClick={() => { clean(); onClose() }}
          >
            {t('confirm')}
          </button>
          <button
            type="button"
            className="btn btn-active btn-ghost btn-sm w-2/5"
          aria-label={t('cancel') || undefined}
            onClick={onClose}
          >
            {t('cancel')}
          </button>
        </div>
      </section>
    </div>
  )
}

export default CleanModal
