import { describe, expect, it } from 'vitest'
import { isModalDialogOpen } from './modalGuard'

describe('modal shortcut guard', () => {
  it('blocks canvas shortcuts only while a dialog is open', () => {
    expect(isModalDialogOpen(null)).toBe(false)
    expect(
      isModalDialogOpen({
        querySelector: () => null
      })
    ).toBe(false)
    expect(
      isModalDialogOpen({
        querySelector: (selector) => (selector.includes('[role="dialog"]') ? {} : null)
      })
    ).toBe(true)
  })

  it('recognizes accessible modal overlays as well as native dialogs', () => {
    expect(
      isModalDialogOpen({ querySelector: (selector) => selector.includes('[role="dialog"]') ? {} : null })
    ).toBe(true)
  })

  it('recognizes open DaisyUI modal wrappers used by editor dialogs', () => {
    expect(
      isModalDialogOpen({ querySelector: (selector) => selector.includes('.modal.modal-open') ? {} : null })
    ).toBe(true)
  })
})
