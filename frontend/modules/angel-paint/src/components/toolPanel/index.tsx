import { useState, FC } from 'react'
import { useTranslation } from 'react-i18next'
import useBoardStore from '@/store/board'
import { ActionMode } from '@/constants'
import { modeSwitch } from './constant'

import { X, Menu } from 'lucide-react'
import DrawConfig from './drawConfig'
import EraserConfig from './eraserConfig'
import SelectConfig from './selectConfig'
import BoardConfig from './boardConfig'

const ToolPanel: FC = () => {
  const { t } = useTranslation()
  const { mode, updateMode } = useBoardStore()
  const [showPanel, setShowPanel] = useState(() => !window.matchMedia('(max-width: 720px)').matches)

  return (
    <div
      className={`fixed angel-tool-panel flex flex-col card shadow-xl overflow-visible z-[3] max-h-[80%] max-w-[85%] ${
        showPanel ? 'p-4' : 'angel-tool-panel-collapsed'
      }`}
    >
      {/* toggle main panel display button */}
      <button
        type="button"
        className="btn btn-neutral btn-circle absolute -top-3 -left-3 h-7 w-7 min-h-0"
        aria-label={showPanel ? 'Свернуть панель инструментов' : 'Развернуть панель инструментов'}
        aria-expanded={showPanel}
        onClick={() => setShowPanel((v) => !v)}
      >
        {showPanel
          ? <X aria-hidden="true" strokeWidth={2.5} color="#fff" size={20} />
          : <Menu aria-hidden="true" strokeWidth={2.5} color="#fff" size={20} />}
      </button>
      {showPanel && (
        <div className="max-h-[100%] overflow-y-auto noScrollbar p-1">
          {/* switch mode tabs */}
          <div className="tabs tabs-sm tabs-boxed bg-[#333C4D]" role="group" aria-label="Режимы холста">
            {modeSwitch.map(({ type, text, keyboard }) => (
              <button
                type="button"
                key={type}
                className={`tab flex-grow font-fredokaOne text-white font-medium ${
                  mode === type ? 'tab-active' : 'hover:text-base-300'
                }`}
                aria-pressed={mode === type}
                onClick={() => {
                  updateMode(type)
                }}
              >
                {t(text)}
                <span className="ml-1 text-xs leading-none font-normal opacity-70 pt-1 font-sans xs:hidden">
                  {keyboard}
                </span>
              </button>
            ))}
          </div>
          {mode === ActionMode.DRAW && <DrawConfig />}
          {mode === ActionMode.ERASE && <EraserConfig />}
          {mode === ActionMode.SELECT && <SelectConfig />}
          {mode === ActionMode.Board && <BoardConfig />}
        </div>
      )}
    </div>
  )
}

export default ToolPanel
