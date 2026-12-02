import { useState } from 'react'
import type { KeyboardEvent, RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import useBoardStore from '@/store/board'
import { languageList } from './constants'

import { Github, BookOpen, BookText, Keyboard, Languages, X } from 'lucide-react'
import Shortcut from '../shortcut'
import Features from '../features'

const HelpModal = ({ returnFocusRef }: { returnFocusRef: RefObject<HTMLButtonElement | null> }) => {
  const { t, i18n } = useTranslation()
  const { language, updateLanguage } = useBoardStore()
  const [activeTab, setActiveTab] = useState<'shortcut' | 'featureIntro'>(
    'shortcut'
  )
  const [languageMenuOpen, setLanguageMenuOpen] = useState(false)

  const handleChangLang = (newLanguage: string) => {
    i18n.changeLanguage(newLanguage)
    updateLanguage(newLanguage)
  }

  const restoreFocus = () => {
    window.requestAnimationFrame(() => returnFocusRef.current?.focus())
  }

  const closeHelpDialog = () => {
    ;(document.getElementById('help-modal') as HTMLDialogElement | null)?.close()
    restoreFocus()
  }

  const handleTabChange = (tab: 'shortcut' | 'featureIntro') => {
    setActiveTab(tab)
  }

  const selectTabFromKeyboard = (
    event: KeyboardEvent<HTMLButtonElement>,
    current: 'shortcut' | 'featureIntro'
  ) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
    event.preventDefault()
    const next = event.key === 'Home'
      ? 'shortcut'
      : event.key === 'End'
        ? 'featureIntro'
        : current === 'shortcut'
          ? 'featureIntro'
          : 'shortcut'
    setActiveTab(next)
    window.requestAnimationFrame(() => document.getElementById(`help-tab-${next}`)?.focus())
  }

  return (
    <dialog
      id="help-modal"
      className="modal angel-help-modal"
      aria-labelledby="help-modal-title"
      onClose={restoreFocus}
    >
      <form method="dialog" className="modal-backdrop">
        <button
          type="button"
          aria-label={t('helpInfo.close')}
          onClick={closeHelpDialog}
        >
          <span aria-hidden="true">×</span>
        </button>
      </form>
      <div className="modal-box angel-help-modal-box w-[90vw] max-w-[800px] h-[90vh] max-h-[800px] overflow-auto">
        <div className="angel-help-modal-heading">
          <h2 id="help-modal-title">{t('helpInfo.dialogTitle')}</h2>
          <button type="button" className="angel-help-close" aria-label={t('helpInfo.close')} onClick={closeHelpDialog}>
            <X aria-hidden="true" size={18} />
          </button>
        </div>
        <div className="mb-8 flex items-start gap-3">
          <div className="grid min-w-0 flex-1 grid-cols-1 gap-3 sm:grid-cols-2">
            <a
              href="https://github.com/LHRUN/paint-board"
              target="_blank"
              rel="noopener noreferrer"
              aria-label={t('helpInfo.openSourceRepo')}
              className="angel-help-link flex items-start gap-3 rounded-xl px-4 py-3 transition-colors"
            >
              <span className="angel-help-link-icon flex h-9 w-9 shrink-0 items-center justify-center rounded-lg">
                <Github size={18} aria-hidden="true" />
              </span>
              <span className="min-w-0">
                <span className="block font-medium leading-5">
                  {t('helpInfo.openSourceRepo')}
                </span>
                <span className="angel-help-link-copy mt-1 block text-sm leading-5">
                  {t('helpInfo.openSourceRepoDesc')}
                </span>
              </span>
            </a>
            <a
              href="https://songlh.top/paint-board-docs"
              target="_blank"
              rel="noopener noreferrer"
              aria-label={t('helpInfo.docs')}
              className="angel-help-link flex items-start gap-3 rounded-xl px-4 py-3 transition-colors"
            >
              <span className="angel-help-link-icon flex h-9 w-9 shrink-0 items-center justify-center rounded-lg">
                <BookOpen size={18} aria-hidden="true" />
              </span>
              <span className="min-w-0">
                <span className="block font-medium leading-5">
                  {t('helpInfo.docs')}
                </span>
                <span className="angel-help-link-copy mt-1 block text-sm leading-5">
                  {t('helpInfo.docsDesc')}
                </span>
              </span>
            </a>
          </div>

          <div
            className="dropdown dropdown-bottom dropdown-end shrink-0"
            onBlur={(event) => {
              const next = event.relatedTarget
              if (!(next instanceof Node) || !event.currentTarget.contains(next)) {
                setLanguageMenuOpen(false)
              }
            }}
            onKeyDown={(event) => {
              if (event.key === 'Escape') setLanguageMenuOpen(false)
            }}
          >
            <button
              type="button"
              className="btn btn-ghost btn-circle h-8 w-8 min-h-0 p-1"
              aria-label={t('helpInfo.changeLanguage')}
              aria-expanded={languageMenuOpen}
              aria-controls="help-language-menu"
              onClick={() => setLanguageMenuOpen((open) => !open)}
            >
              <Languages aria-hidden="true" size={18} />
            </button>
            <ul
              id="help-language-menu"
              aria-hidden={!languageMenuOpen}
              style={{ display: languageMenuOpen ? 'block' : 'none' }}
              className="dropdown-content menu menu-compact shadow rounded-box w-40 z-[11]"
            >
              {languageList.map((item) => (
                <li key={item.value}>
                  <button
                    type="button"
                    aria-current={item.value === language ? 'true' : undefined}
                    className={`${item.value === language ? 'active' : ''}`}
                    onClick={() => {
                      handleChangLang(item.value)
                      setLanguageMenuOpen(false)
                    }}
                  >
                    {item.name}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div
          role="tablist"
          className="tabs tabs-bordered tabs-lg sticky -top-6 angel-help-tabs z-10"
        >
          <button
            type="button"
            role="tab"
            id="help-tab-shortcut"
            aria-selected={activeTab === 'shortcut'}
            aria-controls="help-panel-shortcut"
            tabIndex={activeTab === 'shortcut' ? 0 : -1}
            aria-label={t('helpInfo.shortcuts')}
            className={`tab ${activeTab === 'shortcut' ? 'tab-active' : ''}`}
            onClick={() => handleTabChange('shortcut')}
            onKeyDown={(event) => selectTabFromKeyboard(event, 'shortcut')}
          >
            <Keyboard size={20} className="mr-2" aria-hidden="true" />
            {t('helpInfo.shortcuts')}
          </button>
          <button
            type="button"
            role="tab"
            id="help-tab-featureIntro"
            aria-selected={activeTab === 'featureIntro'}
            aria-controls="help-panel-featureIntro"
            tabIndex={activeTab === 'featureIntro' ? 0 : -1}
            aria-label={t('helpInfo.featureIntro')}
            className={`tab ${
              activeTab === 'featureIntro' ? 'tab-active' : ''
            }`}
            onClick={() => handleTabChange('featureIntro')}
            onKeyDown={(event) => selectTabFromKeyboard(event, 'featureIntro')}
          >
            <BookText size={20} className="mr-2" aria-hidden="true" />
            {t('helpInfo.featureIntro')}
          </button>
        </div>

        <div id="help-panel-shortcut" role="tabpanel" aria-labelledby="help-tab-shortcut" tabIndex={0} hidden={activeTab !== 'shortcut'}>
          <Shortcut />
        </div>
        <div id="help-panel-featureIntro" role="tabpanel" aria-labelledby="help-tab-featureIntro" tabIndex={0} hidden={activeTab !== 'featureIntro'}>
          <Features />
        </div>
      </div>
    </dialog>
  )
}

export default HelpModal
