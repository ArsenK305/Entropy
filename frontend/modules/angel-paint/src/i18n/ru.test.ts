import { describe, expect, it } from 'vitest'
import en from './en.json'
import ru from './ru.json'
import { languageList } from '@/components/helpArea/helpModal/constants'

function flattenKeys(value: unknown, prefix = ''): string[] {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return [prefix]
  return Object.entries(value).flatMap(([key, nested]) =>
    flattenKeys(nested, prefix ? `${prefix}.${key}` : key)
  )
}

function flattenStrings(value: unknown): string[] {
  if (typeof value === 'string') return [value]
  if (!value || typeof value !== 'object' || Array.isArray(value)) return []
  return Object.values(value).flatMap(flattenStrings)
}

describe('Russian editor translations', () => {
  it('keeps the complete Russian catalog in sync with English', () => {
    expect(flattenKeys(ru).sort()).toEqual(flattenKeys(en).sort())
  })

  it.each([
    'templatePrompt',
    'downloadFiles',
    'request',
    'exportImage',
    'downloadImage',
    'handConfig'
  ] as const)('keeps %s interface text in Russian', (section) => {
    const entries = flattenStrings(ru[section])
    expect(entries.length).toBeGreaterThan(0)
    expect(entries.every((entry) => /[А-Яа-яЁё]/u.test(entry))).toBe(true)
  })

  it.each(['features', 'helpInfo'] as const)('covers every %s help entry in English', (section) => {
    expect(flattenKeys(ru[section])).toEqual(flattenKeys(en[section]))
  })

  it.each(['features', 'helpInfo'] as const)('keeps %s in Russian', (section) => {
    const entries = flattenStrings(ru[section])
    expect(entries.length).toBeGreaterThan(0)
    expect(entries.every((entry) => /[А-Яа-яЁё]/u.test(entry))).toBe(true)
  })

  it.each([
    'camera',
    'filters',
    'imageFilter',
    'fontConfig',
    'uploadImage',
    'eraserConfig',
    'lockConfig',
    'graphInput',
    'layerActions'
  ] as const)('covers every %s UI label in English', (section) => {
    expect(flattenKeys(ru[section])).toEqual(flattenKeys(en[section]))
  })

  it('localizes the brush shadow hint', () => {
    expect(ru.shadow.configTip).toBe('цвет, размытие, смещение по X и Y')
  })

  it('offers Russian in the language selector', () => {
    expect(languageList).toContainEqual({ value: 'ru', name: 'Русский' })
  })

  it('labels camera controls in Russian', () => {
    expect(ru.camera.options).toBe('Настройки камеры')
    expect(ru.camera.statusOff).toBe('Камера выключена')
  })
})
