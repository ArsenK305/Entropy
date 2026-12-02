import { useEffect, useRef } from 'react'
import type { RefObject } from 'react'

export function getVisibleFocusableElements<T extends HTMLElement>(
  dialog: ParentNode,
  readStyle: (element: T) => Pick<CSSStyleDeclaration, 'display' | 'visibility'>
): T[] {
  const candidates = Array.from(dialog.querySelectorAll<T>(
    'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
  ))

  return candidates.filter((element) => {
    if (element.closest('[hidden], [inert], [aria-hidden="true"]')) return false
    const style = readStyle(element)
    return style.display !== 'none'
      && style.visibility !== 'hidden'
      && style.visibility !== 'collapse'
  })
}

export function useDialogFocus<T extends HTMLElement>(
  open: boolean,
  onClose: () => void,
  returnFocusRef: RefObject<HTMLElement | null>
) {
  const dialogRef = useRef<T>(null)
  const closeRef = useRef(onClose)

  useEffect(() => { closeRef.current = onClose }, [onClose])
  useEffect(() => {
    if (!open) return
    const dialog = dialogRef.current
    if (!dialog) return

    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const focusables = () => getVisibleFocusableElements<HTMLElement>(
      dialog,
      (element) => window.getComputedStyle(element)
    )
    ;(dialog.querySelector<HTMLElement>('[autofocus]') || focusables()[0] || dialog).focus()
    const isTopmost = () => {
      const dialogs = document.querySelectorAll('[role="dialog"][aria-modal="true"]')
      return dialogs[dialogs.length - 1] === dialog
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (!isTopmost()) return
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        closeRef.current()
        return
      }
      if (event.key !== 'Tab') return
      const items = focusables()
      if (!items.length) {
        event.preventDefault()
        dialog.focus()
        return
      }
      const first = items[0]
      const last = items[items.length - 1]
      if (event.shiftKey && (document.activeElement === first || !dialog.contains(document.activeElement))) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && (document.activeElement === last || !dialog.contains(document.activeElement))) {
        event.preventDefault()
        first.focus()
      }
    }

    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      const target = returnFocusRef.current || previousFocus
      target?.focus()
    }
  }, [open, returnFocusRef])

  return dialogRef
}
