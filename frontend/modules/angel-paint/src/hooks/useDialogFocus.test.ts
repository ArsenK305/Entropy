import { describe, expect, it, vi } from 'vitest'
import { getVisibleFocusableElements } from './useDialogFocus'

describe('dialog focus targets', () => {
  it('skips hidden controls and controls inside hidden or inert regions', () => {
    const visible = { closest: vi.fn(() => null) } as unknown as HTMLElement
    const hiddenInput = { closest: vi.fn(() => null) } as unknown as HTMLElement
    const hiddenRegionButton = { closest: vi.fn(() => ({})) } as unknown as HTMLElement
    const candidates = [visible, hiddenInput, hiddenRegionButton]
    const dialog = {
      querySelectorAll: vi.fn(() => candidates)
    } as unknown as ParentNode
    const readStyle = vi.fn((element: HTMLElement) => ({
      display: element === hiddenInput ? 'none' : 'inline-block',
      visibility: 'visible'
    }))

    expect(getVisibleFocusableElements<HTMLElement>(dialog, readStyle)).toEqual([visible])
    expect(readStyle).toHaveBeenCalledTimes(2)
    expect(dialog.querySelectorAll).toHaveBeenCalledWith(
      'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
    )
  })

  it.each(['hidden', 'collapse'] as const)('skips elements with visibility %s', (visibility) => {
    const obscured = { closest: vi.fn(() => null) } as unknown as HTMLElement
    const dialog = { querySelectorAll: () => [obscured] } as unknown as ParentNode

    expect(getVisibleFocusableElements<HTMLElement>(dialog, () => ({
      display: 'inline-block',
      visibility
    }))).toEqual([])
  })
})
