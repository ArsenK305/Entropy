import useDrawStore from '@/store/draw'
import { shapeSwitch } from './constant'
import { useTranslation } from 'react-i18next'
import { createElement } from 'react'

const shapeTypeConfig = () => {
  const { drawShape, updateDrawShape } = useDrawStore()
  const { t } = useTranslation()

  return (
    <div className="mt-3">
      <div className="font-bold text-sm font-fredokaOne">
        {t('title.shapeType')}
      </div>
      {Object.keys(shapeSwitch).map((lineKey) => (
        <div key={lineKey} className="join mt-1 flex">
          {shapeSwitch[lineKey].map(({ type, icon }) => (
            <button
              key={type}
              type="button"
              aria-label={`${t('title.shapeType')}: ${type}`}
              aria-pressed={drawShape === type}
              className={`join-item btn btn-xs flex-grow text-white ${
                drawShape === type ? 'btn-primary' : 'btn-neutral'
              }`}
              onClick={() => {
                updateDrawShape(type)
              }}
            >
              {createElement(icon)}
            </button>
          ))}
        </div>
      ))}
    </div>
  )
}

export default shapeTypeConfig
